from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.dependencies import (
    get_embedding_service,
    get_gemini_service,
    get_rag_service,
    get_resume_store,
    get_session_store,
    get_storage_backend_name,
)
from app.schemas import HealthResponse
from app.services.embedding_service import EmbeddingService
from app.services.gemini_service import GeminiService
from app.services.rag_service import RAGService
from app.storage.base import ResumeStore, SessionStore

router = APIRouter(tags=["health"])


@router.get("/api/health", response_model=HealthResponse)
def health_check(
    settings: Settings = Depends(get_settings),
    gemini_service: GeminiService = Depends(get_gemini_service),
    embedding_service: EmbeddingService = Depends(get_embedding_service),
    rag_service: RAGService = Depends(get_rag_service),
    session_store: SessionStore = Depends(get_session_store),
    resume_store: ResumeStore = Depends(get_resume_store),
    storage_backend: str = Depends(get_storage_backend_name),
) -> HealthResponse:
    items = rag_service.load_question_bank()
    cache_valid = embedding_service.has_valid_disk_cache(items) if items else False
    return HealthResponse(
        status="ok",
        gemini_configured=gemini_service.is_configured,
        gemini_model=settings.gemini_model,
        embedding_model=settings.gemini_embedding_model,
        clerk_auth_configured=bool(settings.resolved_jwks_url),
        question_bank_count=len(items),
        embeddings_cached=cache_valid or embedding_service.is_cached_in_memory,
        embeddings_cache_count=embedding_service.cache_count,
        rag_ready=rag_service.is_ready,
        storage_backend=storage_backend,
        firebase_admin_configured=settings.firebase_admin_configured,
        persisted_sessions_count=session_store.count_sessions(),
        persisted_resumes_count=resume_store.count_resumes(),
    )
