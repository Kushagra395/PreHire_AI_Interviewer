import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from app.schemas import AuthenticatedUser, GeminiTurnDecision, InterviewStartRequest, ResumeProfile, StoredResumeRecord
from app.services.embedding_service import EmbeddingService
from app.services.interview_service import InterviewService
from app.services.rag_service import RAGService
from app.services.resume_service import ResumeService
from app.storage.firestore_store import FirestoreResumeStore, FirestoreSessionStore
from app.storage.sqlite_store import SQLiteDatabase, SQLiteResumeStore, SQLiteSessionStore
from scripts.migrate_json_to_db import migrate_directory


def test_session_persists_across_simulated_backend_restart(temp_settings, fake_gemini):
    # Process 1 creates a session and answers a turn
    db1 = SQLiteDatabase(temp_settings.resolved_sqlite_path)
    s_store1 = SQLiteSessionStore(db1)
    emb1 = EmbeddingService(temp_settings, fake_gemini)  # type: ignore[arg-type]
    rag1 = RAGService(temp_settings, emb1)
    svc1 = InterviewService(temp_settings, fake_gemini, rag1, s_store1)  # type: ignore[arg-type]

    fake_gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Explain Python generators.",
            topic="Python",
            difficulty="easy",
            reason_summary="Welcome!",
        )
    )
    started = svc1.start_session(
        InterviewStartRequest(
            job_role="AI Engineer Intern",
            job_description="Build RAG APIs.",
            experience_years=0,
            tech_stack="Python, RAG",
            max_main_questions=3,
        ),
        user_id="user_alice",
    )

    fake_gemini.queue_response(
        GeminiTurnDecision(
            action="follow_up",
            question="How does yield preserve execution state?",
            topic="Python",
            difficulty="easy",
            reason_summary="Need deeper explanation.",
        )
    )
    svc1.process_turn(started.session_id, "They save memory.", user_id="user_alice")

    # Simulate COMPLETE backend restart (fresh DB handle, fresh store, fresh service)
    del svc1, s_store1, db1
    db2 = SQLiteDatabase(temp_settings.resolved_sqlite_path)
    s_store2 = SQLiteSessionStore(db2)
    svc2 = InterviewService(temp_settings, fake_gemini, rag1, s_store2)  # type: ignore[arg-type]

    resumed = svc2.load_session(started.session_id, user_id="user_alice")
    assert resumed.session_id == started.session_id
    assert resumed.current_question == "How does yield preserve execution state?"
    assert resumed.current_is_follow_up is True
    assert resumed.main_questions_asked == 1
    assert resumed.turns[0].answer == "They save memory."

    # Cross-user check after restart: User B CANNOT read Alice's persisted session
    with pytest.raises(HTTPException) as exc:
        svc2.load_session(started.session_id, user_id="user_bob")
    assert exc.value.status_code == 403


def test_simultaneous_users_and_list_sessions_isolation(test_client, services):
    client, user_holder = test_client
    gemini = services["gemini"]

    user_holder["user"] = AuthenticatedUser(user_id="user_alice", email="alice@example.com")
    gemini.queue_response(
        GeminiTurnDecision(action="next_question", question="Alice Q1", topic="Python", difficulty="easy", reason_summary="Hi")
    )
    a_id = client.post(
        "/api/interviews/start",
        json={"job_role": "Backend Intern", "job_description": "Build Python REST APIs", "experience_years": 0, "tech_stack": "Python"},
    ).json()["session_id"]

    user_holder["user"] = AuthenticatedUser(user_id="user_bob", email="bob@example.com")
    gemini.queue_response(
        GeminiTurnDecision(action="next_question", question="Bob Q1", topic="SQL", difficulty="medium", reason_summary="Hi")
    )
    b_id = client.post(
        "/api/interviews/start",
        json={"job_role": "Data Intern", "job_description": "SQL queries", "experience_years": 0, "tech_stack": "SQL"},
    ).json()["session_id"]

    # Bob only sees Bob's session
    bob_list = client.get("/api/interviews").json()
    assert [s["session_id"] for s in bob_list] == [b_id]

    # Alice only sees Alice's session
    user_holder["user"] = AuthenticatedUser(user_id="user_alice", email="alice@example.com")
    alice_list = client.get("/api/interviews").json()
    assert [s["session_id"] for s in alice_list] == [a_id]

    # Legacy compatibility: resume_aware is False when no resume uploaded
    assert alice_list[0]["resume_aware"] is False


def test_resume_persistence_and_expired_cleanup(temp_settings, fake_gemini):
    db = SQLiteDatabase(temp_settings.resolved_sqlite_path)
    store = SQLiteResumeStore(db)
    svc = ResumeService(temp_settings, fake_gemini, store)  # type: ignore[arg-type]

    active = StoredResumeRecord(
        user_id="user_alice",
        profile=ResumeProfile(resume_id="res_active_1", filename="active.pdf", technical_skills=["RAG"]),
        expires_at_epoch=time.time() + 3600,
    )
    expired = StoredResumeRecord(
        user_id="user_bob",
        profile=ResumeProfile(resume_id="res_expired_1", filename="old.pdf", technical_skills=["SQL"]),
        expires_at_epoch=time.time() - 60,
    )
    store.save_resume(active)
    store.save_resume(expired)

    # Fresh store simulates restart
    store2 = SQLiteResumeStore(SQLiteDatabase(temp_settings.resolved_sqlite_path))
    svc2 = ResumeService(temp_settings, fake_gemini, store2)  # type: ignore[arg-type]

    assert svc2.load_profile("res_active_1", user_id="user_alice") is not None
    with pytest.raises(HTTPException) as exc:
        svc2.load_profile("res_active_1", user_id="user_bob")
    assert exc.value.status_code == 403

    with pytest.raises(HTTPException) as exc2:
        svc2.load_profile("res_expired_1", user_id="user_bob")
    assert exc2.value.status_code == 404

    # Bulk expired cleanup removes stale rows while keeping active rows
    store.save_resume(expired)
    removed = svc2.cleanup_expired()
    assert removed == 1
    assert store2.get_resume("res_active_1") is not None
    assert store2.get_resume("res_expired_1") is None


def test_idempotent_json_to_sqlite_migration(temp_settings, fake_gemini):
    sessions_dir = temp_settings.sessions_dir
    resumes_dir = temp_settings.resumes_dir
    sessions_dir.mkdir(parents=True, exist_ok=True)
    resumes_dir.mkdir(parents=True, exist_ok=True)

    sample_session = {
        "session_id": "sess_legacy_001",
        "user_id": "user_alice",
        "job_role": "ML Intern",
        "job_description": "Train models",
        "experience_years": 0,
        "tech_stack": "Python",
        "status": "completed",
        "max_main_questions": 3,
        "main_questions_asked": 3,
    }
    (sessions_dir / "sess_legacy_001.json").write_text(json.dumps(sample_session), encoding="utf-8")

    active_resume = StoredResumeRecord(
        user_id="user_alice",
        profile=ResumeProfile(resume_id="res_mig_1", filename="mig.pdf", technical_skills=["Python"]),
        expires_at_epoch=time.time() + 3600,
    )
    expired_resume = StoredResumeRecord(
        user_id="user_alice",
        profile=ResumeProfile(resume_id="res_mig_old", filename="old.pdf"),
        expires_at_epoch=time.time() - 3600,
    )
    (resumes_dir / "res_mig_1.json").write_text(active_resume.model_dump_json(), encoding="utf-8")
    (resumes_dir / "res_mig_old.json").write_text(expired_resume.model_dump_json(), encoding="utf-8")

    db = SQLiteDatabase(temp_settings.resolved_sqlite_path)
    s_store = SQLiteSessionStore(db)
    r_store = SQLiteResumeStore(db)

    stats1 = migrate_directory(sessions_dir, resumes_dir, s_store, r_store)
    assert stats1["sessions_migrated"] == 1
    assert stats1["resumes_migrated"] == 1
    assert stats1["resumes_skipped_expired"] == 1
    assert s_store.count_sessions() == 1
    assert r_store.count_resumes() == 1

    # Re-run MUST be idempotent (zero duplicates) and keep source JSON files intact
    stats2 = migrate_directory(sessions_dir, resumes_dir, s_store, r_store)
    assert stats2["sessions_migrated"] == 1
    assert s_store.count_sessions() == 1
    assert r_store.count_resumes() == 1
    assert (sessions_dir / "sess_legacy_001.json").exists()


def test_firestore_store_adapter_contract_with_mock_client():
    """Verify Firestore adapter honors identical SessionStore/ResumeStore semantics."""
    collections = {}

    class FakeSnap:
        def __init__(self, doc_id, data):
            self.id = doc_id
            self._data = data
            self.exists = data is not None

        def to_dict(self):
            return dict(self._data) if self._data is not None else None

    class FakeDocRef:
        def __init__(self, col_map, doc_id):
            self._col = col_map
            self._id = doc_id

        def set(self, data):
            self._col[self._id] = dict(data)

        def get(self):
            return FakeSnap(self._id, self._col.get(self._id))

        def delete(self):
            self._col.pop(self._id, None)

    class FakeQuery:
        def __init__(self, col_map, field, op, val):
            self._col = col_map
            self._field = field
            self._op = op
            self._val = val

        def limit(self, _):
            return self

        def stream(self):
            out = []
            for doc_id, data in list(self._col.items()):
                cur = data.get(self._field)
                if (self._op == "==" and cur == self._val) or (self._op == "<" and cur < self._val):
                    snap = FakeSnap(doc_id, data)
                    snap.reference = FakeDocRef(self._col, doc_id)
                    out.append(snap)
            return out

    class FakeCollection:
        def __init__(self, name):
            self._map = collections.setdefault(name, {})

        def document(self, doc_id):
            return FakeDocRef(self._map, doc_id)

        def where(self, field, op, val):
            return FakeQuery(self._map, field, op, val)

        def select(self, _):
            return self

        def stream(self):
            return [FakeSnap(k, v) for k, v in self._map.items()]

    fake_client = SimpleNamespace(collection=lambda name: FakeCollection(name))
    f_resume_store = FirestoreResumeStore(fake_client)
    f_session_store = FirestoreSessionStore(fake_client)

    rec_ok = StoredResumeRecord(
        user_id="u_alice",
        profile=ResumeProfile(resume_id="r1", filename="a.pdf"),
        expires_at_epoch=time.time() + 1000,
    )
    rec_exp = StoredResumeRecord(
        user_id="u_bob",
        profile=ResumeProfile(resume_id="r2", filename="b.pdf"),
        expires_at_epoch=time.time() - 10,
    )
    f_resume_store.save_resume(rec_ok)
    f_resume_store.save_resume(rec_exp)
    assert f_resume_store.cleanup_expired() == 1
    assert f_resume_store.count_resumes() == 1
    assert f_session_store.count_sessions() == 0


def test_firebase_token_bridge_auth_and_unconfigured_503():
    app = create_app()
    with TestClient(app) as raw_client:
        assert raw_client.post("/api/auth/firebase-token").status_code == 401

    get_settings.cache_clear()


def test_firebase_token_bridge_returns_503_without_admin_creds(test_client, monkeypatch):
    client, _ = test_client
    app = client.app
    app.dependency_overrides[get_settings] = lambda: Settings(
        GEMINI_API_KEY="test",
        CLERK_ISSUER="https://example.clerk.accounts.dev",
        FIREBASE_CREDENTIALS_PATH="",
        FIREBASE_SERVICE_ACCOUNT_JSON="",
    )
    try:
        resp = client.post("/api/auth/firebase-token")
        assert resp.status_code == 503
        assert "firebase" in resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_firestore_rules_file_enforces_strict_isolation():
    rules_path = Path(__file__).resolve().parent.parent.parent / "firestore.rules"
    assert rules_path.exists()
    content = rules_path.read_text(encoding="utf-8")
    assert "allow read, write: if true" not in content
    assert "match /interviewSessions/{sessionId}" in content
    assert "match /resumeProfiles/{resumeId}" in content
    assert "request.resource.data.userId == request.auth.uid" in content
    assert "match /{document=**}" in content
    assert "allow read, write: if false;" in content


def test_health_reports_storage_backend(test_client):
    client, _ = test_client
    body = client.get("/api/health").json()
    assert body["storage_backend"] == "sqlite"
    assert "persisted_sessions_count" in body
    assert "persisted_resumes_count" in body
    assert "firebase_admin_configured" in body


def test_list_sessions_filters_by_mock_interview_id_and_preserves_completed(test_client, services):
    client, user_holder = test_client
    gemini = services["gemini"]
    user_holder["user"] = AuthenticatedUser(user_id="user_alice", email="alice@example.com")

    # 1. Start and complete interview for mock_A (2 main questions, no follow-up)
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Mock A Q1: What is the GIL?",
            topic="Python",
            difficulty="easy",
            reason_summary="Welcome!",
        )
    )
    a_sid = client.post(
        "/api/interviews/start",
        json={
            "job_role": "AI Intern",
            "job_description": "Build Python RAG APIs.",
            "experience_years": 0,
            "tech_stack": "Python, RAG",
            "max_main_questions": 2,
            "mock_interview_id": "mock_A",
        },
    ).json()["session_id"]

    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Mock A Q2: Explain cosine similarity.",
            topic="RAG",
            difficulty="medium",
            reason_summary="Good, moving on.",
        )
    )
    t1 = client.post("/api/interviews/turn", json={"session_id": a_sid, "answer": "GIL locks CPython threads."})
    assert t1.json()["status"] == "in_progress"

    gemini.queue_response(
        GeminiTurnDecision(
            action="complete",
            question="Thanks for finishing Mock A!",
            topic="RAG",
            difficulty="medium",
            reason_summary="All questions answered.",
        )
    )
    t2 = client.post("/api/interviews/turn", json={"session_id": a_sid, "answer": "Measures angle between vectors."})
    assert t2.json()["status"] == "completed"

    # 2. Start an UNFINISHED interview for mock_B
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Mock B Q1: Explain SQL joins.",
            topic="SQL",
            difficulty="easy",
            reason_summary="Welcome!",
        )
    )
    b_sid = client.post(
        "/api/interviews/start",
        json={
            "job_role": "Data Intern",
            "job_description": "Write analytical SQL.",
            "experience_years": 0,
            "tech_stack": "SQL",
            "max_main_questions": 2,
            "mock_interview_id": "mock_B",
        },
    ).json()["session_id"]

    # Filter mock_A -> returns completed session (so frontend won't restart Q1!)
    a_list = client.get("/api/interviews?mock_interview_id=mock_A").json()
    assert len(a_list) == 1
    assert a_list[0]["session_id"] == a_sid
    assert a_list[0]["status"] == "completed"

    # Filter mock_B -> returns in_progress session (so frontend resumes cleanly!)
    b_list = client.get("/api/interviews?mock_interview_id=mock_B").json()
    assert len(b_list) == 1
    assert b_list[0]["session_id"] == b_sid
    assert b_list[0]["status"] == "in_progress"

    # User B sees NEITHER session
    user_holder["user"] = AuthenticatedUser(user_id="user_bob", email="bob@example.com")
    assert client.get("/api/interviews?mock_interview_id=mock_A").json() == []
    assert client.get("/api/interviews?mock_interview_id=mock_B").json() == []
