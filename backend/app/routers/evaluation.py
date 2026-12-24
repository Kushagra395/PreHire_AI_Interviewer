from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.config import Settings, get_settings
from app.dependencies import get_evaluation_service, get_interview_service, get_rag_service
from app.schemas import (
    AuthenticatedUser,
    EvaluationRequest,
    EvaluationResponse,
    RAGSearchRequest,
    RAGSearchResponse,
)
from app.services.evaluation_service import EvaluationService
from app.services.gemini_service import GeminiServiceError
from app.services.interview_service import InterviewService
from app.services.rag_service import RAGService

router = APIRouter(prefix="/api/evaluation", tags=["evaluation"])


@router.post("/evaluate", response_model=EvaluationResponse)
def evaluate_answer(
    request: EvaluationRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    evaluation_service: EvaluationService = Depends(get_evaluation_service),
    interview_service: InterviewService = Depends(get_interview_service),
) -> EvaluationResponse:
    resume_profile = None
    if request.session_id:
        try:
            session = interview_service.load_session(
                session_id=request.session_id,
                user_id=current_user.user_id,
            )
            resume_profile = session.resume_profile
        except HTTPException as exc:
            if exc.status_code == status.HTTP_403_FORBIDDEN:
                raise
            # Ignore 404 for legacy/cleaned-up sessions during standalone eval calls
            resume_profile = None
    try:
        return evaluation_service.evaluate(request, resume_profile=resume_profile)
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post("/rag-search", response_model=RAGSearchResponse)
def rag_search(
    request: RAGSearchRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    rag_service: RAGService = Depends(get_rag_service),
    settings: Settings = Depends(get_settings),
) -> RAGSearchResponse:
    _ = current_user
    try:
        matches, cache_used = rag_service.retrieve(
            query=request.query,
            top_k=request.top_k,
            topic=request.topic,
        )
        return RAGSearchResponse(
            query=request.query,
            matches=matches,
            embedding_model=settings.gemini_embedding_model,
            cache_used=cache_used,
        )
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
