from functools import lru_cache
from typing import Tuple

from app.config import get_settings
from app.services.embedding_service import EmbeddingService
from app.services.evaluation_service import EvaluationService
from app.services.gemini_service import GeminiService
from app.services.interview_service import InterviewService
from app.services.rag_service import RAGService
from app.services.resume_service import ResumeService
from app.storage.base import ResumeStore, SessionStore
from app.storage.factory import build_stores


@lru_cache
def _singleton_stores() -> Tuple[SessionStore, ResumeStore, str]:
    return build_stores(get_settings())


@lru_cache
def _singleton_gemini_service() -> GeminiService:
    return GeminiService(get_settings())


@lru_cache
def _singleton_embedding_service() -> EmbeddingService:
    return EmbeddingService(get_settings(), _singleton_gemini_service())


@lru_cache
def _singleton_rag_service() -> RAGService:
    return RAGService(get_settings(), _singleton_embedding_service())


@lru_cache
def _singleton_resume_service() -> ResumeService:
    _, resume_store, _ = _singleton_stores()
    return ResumeService(get_settings(), _singleton_gemini_service(), resume_store)


@lru_cache
def _singleton_interview_service() -> InterviewService:
    session_store, _, _ = _singleton_stores()
    return InterviewService(
        get_settings(),
        _singleton_gemini_service(),
        _singleton_rag_service(),
        session_store,
    )


@lru_cache
def _singleton_evaluation_service() -> EvaluationService:
    return EvaluationService(
        get_settings(),
        _singleton_gemini_service(),
        _singleton_rag_service(),
    )


def get_session_store() -> SessionStore:
    session_store, _, _ = _singleton_stores()
    return session_store


def get_resume_store() -> ResumeStore:
    _, resume_store, _ = _singleton_stores()
    return resume_store


def get_storage_backend_name() -> str:
    _, _, name = _singleton_stores()
    return name


def get_gemini_service() -> GeminiService:
    return _singleton_gemini_service()


def get_embedding_service() -> EmbeddingService:
    return _singleton_embedding_service()


def get_rag_service() -> RAGService:
    return _singleton_rag_service()


def get_resume_service() -> ResumeService:
    return _singleton_resume_service()


def get_interview_service() -> InterviewService:
    return _singleton_interview_service()


def get_evaluation_service() -> EvaluationService:
    return _singleton_evaluation_service()
