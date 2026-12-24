import json
from pathlib import Path
from typing import Any, List, Optional, Type

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.config import Settings
from app.dependencies import (
    get_embedding_service,
    get_evaluation_service,
    get_gemini_service,
    get_interview_service,
    get_rag_service,
    get_resume_service,
    get_resume_store,
    get_session_store,
    get_storage_backend_name,
)
from app.main import create_app
from app.schemas import AuthenticatedUser, QuestionBankItem
from app.services.embedding_service import EmbeddingService
from app.services.evaluation_service import EvaluationService
from app.services.interview_service import InterviewService
from app.services.rag_service import RAGService
from app.services.resume_service import ResumeService
from app.storage.sqlite_store import SQLiteDatabase, SQLiteResumeStore, SQLiteSessionStore


class FakeGeminiService:
    """Deterministic test double — avoids real Gemini API calls during unit tests."""

    def __init__(self, json_responses: Optional[List[Any]] = None, embed_fn=None):
        self.is_configured = True
        self._json_responses = list(json_responses or [])
        self._embed_fn = embed_fn or self._default_embed
        self.generate_calls: List[dict] = []
        self.embed_calls: List[List[str]] = []

    @staticmethod
    def _default_embed(texts: List[str]) -> List[List[float]]:
        """Produce deterministic word-boundary topic vectors for offline unit tests."""
        import re

        vocab = [
            "python", "gil", "cpython", "generator", "yield", "decorator",
            "react", "usememo", "usecallback", "hooks", "memoization", "component",
            "sql", "join", "index", "where", "having", "window",
            "rag", "embedding", "embeddings", "cosine", "retrieval", "chunk", "chunking", "vector",
            "tcp", "udp", "http", "tls", "socket", "network", "networks", "handshake",
            "cache", "hash", "lru", "sharding", "distributed", "scale",
            "oop", "algorithms", "dbms", "operating", "machine", "generative", "llm", "llms",
        ]
        out: List[List[float]] = []
        for t in texts:
            tokens = re.findall(r"[a-z0-9]+", t.lower())
            token_counts = {w: float(tokens.count(w)) for w in vocab}
            vec = [token_counts[w] for w in vocab]
            if sum(vec) == 0.0:
                vec = [0.01] * len(vocab)
            out.append(vec)
        return out

    def queue_response(self, obj: Any) -> None:
        self._json_responses.append(obj)

    def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        response_model: Type[Any],
        temperature: float = 0.4,
        max_output_tokens: int = 2048,
    ):
        self.generate_calls.append(
            {
                "system_instruction": system_instruction,
                "prompt": prompt,
                "response_model": response_model.__name__,
            }
        )
        if not self._json_responses:
            raise AssertionError("FakeGeminiService received unexpected generate_json call.")
        payload = self._json_responses.pop(0)
        if isinstance(payload, Exception):
            raise payload
        return response_model.model_validate(payload)

    def embed_texts(self, texts: List[str], *, task_type: str = "RETRIEVAL_DOCUMENT", batch_size: int = 50):
        self.embed_calls.append(list(texts))
        return self._embed_fn(texts)


@pytest.fixture
def temp_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    bank_source = Path(__file__).resolve().parent.parent / "app" / "data" / "question_bank.json"
    (data_dir / "question_bank.json").write_text(
        bank_source.read_text(encoding="utf-8"), encoding="utf-8"
    )
    settings = Settings(
        GEMINI_API_KEY="test-key-not-real",
        CLERK_ISSUER="https://example.clerk.accounts.dev",
        CORS_ORIGINS="http://localhost:5173",
        MAX_FOLLOW_UPS_PER_QUESTION=1,
        MAX_MAIN_QUESTIONS=3,
        RAG_TOP_K=3,
    )
    settings.data_dir = data_dir
    return settings


@pytest.fixture
def fake_gemini() -> FakeGeminiService:
    return FakeGeminiService()


@pytest.fixture
def services(temp_settings: Settings, fake_gemini: FakeGeminiService):
    sqlite_db = SQLiteDatabase(temp_settings.resolved_sqlite_path)
    session_store = SQLiteSessionStore(sqlite_db)
    resume_store = SQLiteResumeStore(sqlite_db)
    emb = EmbeddingService(temp_settings, fake_gemini)  # type: ignore[arg-type]
    rag = RAGService(temp_settings, emb)
    resume = ResumeService(temp_settings, fake_gemini, resume_store)  # type: ignore[arg-type]
    interview = InterviewService(temp_settings, fake_gemini, rag, session_store)  # type: ignore[arg-type]
    evaluation = EvaluationService(temp_settings, fake_gemini, rag)  # type: ignore[arg-type]
    return {
        "settings": temp_settings,
        "gemini": fake_gemini,
        "embedding": emb,
        "rag": rag,
        "resume": resume,
        "interview": interview,
        "evaluation": evaluation,
        "session_store": session_store,
        "resume_store": resume_store,
    }


@pytest.fixture
def test_client(services):
    app = create_app()
    user_holder = {"user": AuthenticatedUser(user_id="user_alice", email="alice@example.com")}

    app.dependency_overrides[get_current_user] = lambda: user_holder["user"]
    app.dependency_overrides[get_gemini_service] = lambda: services["gemini"]
    app.dependency_overrides[get_embedding_service] = lambda: services["embedding"]
    app.dependency_overrides[get_rag_service] = lambda: services["rag"]
    app.dependency_overrides[get_resume_service] = lambda: services["resume"]
    app.dependency_overrides[get_interview_service] = lambda: services["interview"]
    app.dependency_overrides[get_evaluation_service] = lambda: services["evaluation"]
    app.dependency_overrides[get_session_store] = lambda: services["session_store"]
    app.dependency_overrides[get_resume_store] = lambda: services["resume_store"]
    app.dependency_overrides[get_storage_backend_name] = lambda: "sqlite"

    with TestClient(app) as client:
        yield client, user_holder
