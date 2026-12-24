import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.auth import get_current_user
from app.config import Settings, get_settings
from app.dependencies import get_rag_service, get_resume_service
from app.schemas import AuthenticatedUser, ResumeProfile, ResumeUploadResponse
from app.services.gemini_service import GeminiServiceError
from app.services.rag_service import RAGService
from app.services.resume_service import ResumeService, build_resume_rag_query

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/resumes", tags=["resumes"])


@router.post("/upload", response_model=ResumeUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(get_current_user),
    resume_service: ResumeService = Depends(get_resume_service),
    rag_service: RAGService = Depends(get_rag_service),
    settings: Settings = Depends(get_settings),
) -> ResumeUploadResponse:
    # Read up to max_size + 1 bytes so oversized payloads are rejected cleanly
    raw_bytes = await file.read(settings.max_resume_size_bytes + 1)
    try:
        profile = resume_service.process_upload(
            raw_bytes=raw_bytes,
            filename=file.filename or "resume.pdf",
            content_type=file.content_type,
            user_id=current_user.user_id,
        )
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    suggested_topics = []
    rag_query = build_resume_rag_query(profile)
    if rag_query:
        try:
            suggested_topics, _ = rag_service.retrieve(rag_query, top_k=settings.rag_top_k)
        except Exception as exc:
            logger.warning("RAG preview retrieval unavailable after resume upload: %s", exc)

    return ResumeUploadResponse(
        resume_id=profile.resume_id,
        profile=profile,
        suggested_rag_topics=suggested_topics,
        message="Resume processed successfully. Structured skills and projects are ready for personalized questions.",
    )


@router.get("/{resume_id}", response_model=ResumeProfile)
def get_resume(
    resume_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    resume_service: ResumeService = Depends(get_resume_service),
) -> ResumeProfile:
    profile = resume_service.load_profile(resume_id, user_id=current_user.user_id)
    assert profile is not None
    return profile


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    resume_service: ResumeService = Depends(get_resume_service),
) -> None:
    resume_service.delete_profile(resume_id, user_id=current_user.user_id)
