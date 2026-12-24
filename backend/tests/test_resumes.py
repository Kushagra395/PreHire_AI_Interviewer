import io
import json

from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas import AuthenticatedUser, GeminiTurnDecision


def _make_minimal_pdf(text: str) -> bytes:
    """Create a real, valid, single-page text PDF in memory (zero external PDF libs)."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 11 Tf 40 720 Td ({escaped}) Tj ET".encode("latin-1")

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"\nendstream endobj\n",
    ]

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.write(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return buf.getvalue()


def _sample_resume_extraction():
    return {
        "technical_skills": ["RAG", "Cosine Similarity", "REST APIs", "RAG"],
        "programming_languages": ["Python", "JavaScript", "python"],
        "frameworks_and_tools": ["FastAPI", "React", "Firebase"],
        "projects": [
            {
                "name": "PreHire AI Interviewer",
                "summary": "Built a multi-turn mock interviewer with RAG retrieval over a question bank.",
                "technologies": ["Python", "FastAPI", "React", "NumPy"],
                "highlights": ["Implemented cached cosine similarity search"],
            }
        ],
        "experience": [
            {
                "role": "Backend Intern",
                "company": "Acme Labs",
                "duration": "Summer 2025",
                "technologies": ["Python", "SQL"],
                "highlights": ["Built REST endpoints and unit tests"],
            }
        ],
        "education_summary": "B.Tech Computer Science",
        "experience_summary": "Final-year CS student focused on Python backends and RAG.",
    }


def test_resume_endpoints_require_authentication():
    app = create_app()
    with TestClient(app) as raw_client:
        pdf_bytes = _make_minimal_pdf("Sample text long enough for validation check in resume endpoint test.")
        assert (
            raw_client.post(
                "/api/resumes/upload",
                files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
            ).status_code
            == 401
        )
        assert raw_client.get("/api/resumes/res_fake1234").status_code == 401
        assert raw_client.delete("/api/resumes/res_fake1234").status_code == 401


def test_invalid_and_scanned_pdf_rejected(test_client):
    client, _ = test_client

    # Wrong extension
    r_ext = client.post(
        "/api/resumes/upload",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert r_ext.status_code == 400

    # Spoofed .pdf without %PDF- header
    r_spoof = client.post(
        "/api/resumes/upload",
        files={"file": ("fake.pdf", b"not actually a pdf file", "application/pdf")},
    )
    assert r_spoof.status_code == 400

    # Empty file
    r_empty = client.post(
        "/api/resumes/upload",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert r_empty.status_code == 400

    # Oversized PDF (> 5 MB)
    huge = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 100))
    r_big = client.post(
        "/api/resumes/upload",
        files={"file": ("big.pdf", huge, "application/pdf")},
    )
    assert r_big.status_code == 413

    # Scanned/blank PDF with almost no selectable text
    blank_pdf = _make_minimal_pdf("Hi")
    r_scanned = client.post(
        "/api/resumes/upload",
        files={"file": ("scanned.pdf", blank_pdf, "application/pdf")},
    )
    assert r_scanned.status_code == 422
    assert "scanned" in r_scanned.json()["detail"].lower()


def test_valid_pdf_extraction_rag_interview_eval_and_ownership(test_client, services):
    client, user_holder = test_client
    gemini = services["gemini"]
    settings = services["settings"]

    pdf_text = (
        "Candidate Name. Skills: Python, JavaScript, FastAPI, React, RAG, Cosine Similarity. "
        "Project: PreHire AI Interviewer using FastAPI, React, NumPy embeddings and Firestore."
    )
    pdf_bytes = _make_minimal_pdf(pdf_text)

    # 1. Upload & extract structured profile
    gemini.queue_response(_sample_resume_extraction())
    up = client.post(
        "/api/resumes/upload",
        files={"file": ("../../Alice_Resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    body = up.json()
    resume_id = body["resume_id"]
    profile = body["profile"]
    assert profile["filename"] == "Alice_Resume.pdf"  # Path traversal sanitized!
    assert profile["programming_languages"] == ["Python", "JavaScript"]  # Deduped!
    assert profile["technical_skills"] == ["RAG", "Cosine Similarity", "REST APIs"]
    assert profile["projects"][0]["name"] == "PreHire AI Interviewer"
    assert len(body["suggested_rag_topics"]) > 0
    assert body["suggested_rag_topics"][0]["topic"] in {"RAG", "Python", "React"}

    # Confirm raw PDF text is NOT persisted verbatim on disk or in SQLite DB
    stored_path = settings.resumes_dir / f"{resume_id}.json"
    assert not stored_path.exists()
    db_record = services["resume_store"].get_resume(resume_id)
    assert db_record is not None
    assert "Candidate Name" not in db_record.model_dump_json()

    # 2. Start a resume-aware interview — verify resume context injected into Gemini prompt
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="In your PreHire AI Interviewer project, why did you choose cosine similarity over Euclidean distance for retrieval?",
            topic="RAG",
            difficulty="medium",
            reason_summary="Welcome! Let's discuss your background and RAG project.",
        )
    )
    start_resp = client.post(
        "/api/interviews/start",
        json={
            "job_role": "AI Engineer Intern",
            "job_description": "Build RAG systems and FastAPI services.",
            "experience_years": 0,
            "tech_stack": "Python, RAG, React",
            "interview_type": "technical",
            "max_main_questions": 3,
            "resume_id": resume_id,
        },
    )
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    sid = start_data["session_id"]
    assert start_data["resume_aware"] is True
    assert "PreHire AI Interviewer" in gemini.generate_calls[-1]["prompt"]
    assert "BALANCED mixture" in gemini.generate_calls[-1]["system_instruction"]

    # 3. Evaluate with session_id — verify server-side resume context injected into eval prompt
    gemini.queue_response(
        {
            "technical_correctness": 8,
            "conceptual_understanding": 8,
            "depth": 7,
            "clarity": 8,
            "communication": 8,
            "strengths": ["Good explanation of angle invariance"],
            "improvements": ["Mention unit normalization"],
            "ideal_answer": "Cosine similarity compares direction regardless of vector length.",
            "reasoning_summary": "Accurate answer aligned with the candidate's RAG project.",
        }
    )
    eval_resp = client.post(
        "/api/evaluation/evaluate",
        json={
            "question": start_data["current_question"],
            "user_answer": "In my project I used cosine similarity because it ignores vector magnitude differences.",
            "job_role": "AI Engineer Intern",
            "tech_stack": "Python, RAG",
            "session_id": sid,
        },
    )
    assert eval_resp.status_code == 200
    assert "PreHire AI Interviewer" in gemini.generate_calls[-1]["prompt"]
    assert "do NOT penalize sparse resume details" in gemini.generate_calls[-1]["prompt"]

    # 4. Cross-user ownership enforcement (Bob CANNOT read, start, eval, or delete Alice's resume!)
    user_holder["user"] = AuthenticatedUser(user_id="user_bob", email="bob@example.com")
    assert client.get(f"/api/resumes/{resume_id}").status_code == 403
    assert client.delete(f"/api/resumes/{resume_id}").status_code == 403
    assert (
        client.post(
            "/api/interviews/start",
            json={
                "job_role": "AI Engineer",
                "job_description": "Testing ownership check.",
                "experience_years": 1,
                "tech_stack": "Python",
                "resume_id": resume_id,
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/evaluation/evaluate",
            json={
                "question": "Explain cosine similarity in your project?",
                "user_answer": "Some long enough answer",
                "session_id": sid,
            },
        ).status_code
        == 403
    )

    # 5. Alice can cleanly delete her own resume profile
    user_holder["user"] = AuthenticatedUser(user_id="user_alice", email="alice@example.com")
    del_resp = client.delete(f"/api/resumes/{resume_id}")
    assert del_resp.status_code == 204
    assert services["resume_store"].get_resume(resume_id) is None
