from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth import get_current_user
from app.dependencies import get_interview_service, get_resume_service
from app.schemas import (
    AuthenticatedUser,
    InterviewCompleteRequest,
    InterviewCompleteResponse,
    InterviewSessionState,
    InterviewStartRequest,
    InterviewStartResponse,
    InterviewTurnRequest,
    InterviewTurnResponse,
    SessionSummaryItem,
)
from app.services.gemini_service import GeminiServiceError
from app.services.interview_service import InterviewService
from app.services.resume_service import ResumeService

router = APIRouter(prefix="/api/interviews", tags=["interviews"])


@router.post("/start", response_model=InterviewStartResponse, status_code=status.HTTP_201_CREATED)
def start_interview(
    request: InterviewStartRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    interview_service: InterviewService = Depends(get_interview_service),
    resume_service: ResumeService = Depends(get_resume_service),
) -> InterviewStartResponse:
    resume_profile = None
    if request.resume_id:
        # Enforces 403 if wrong owner; gracefully falls back if expired/missing
        resume_profile = resume_service.load_profile(
            request.resume_id,
            user_id=current_user.user_id,
            allow_missing=True,
        )
    try:
        return interview_service.start_session(
            request,
            user_id=current_user.user_id,
            resume_profile=resume_profile,
        )
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post("/turn", response_model=InterviewTurnResponse)
def submit_interview_turn(
    request: InterviewTurnRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    interview_service: InterviewService = Depends(get_interview_service),
) -> InterviewTurnResponse:
    try:
        return interview_service.process_turn(
            session_id=request.session_id,
            answer=request.answer,
            user_id=current_user.user_id,
        )
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post("/complete", response_model=InterviewCompleteResponse)
def complete_interview(
    request: InterviewCompleteRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    interview_service: InterviewService = Depends(get_interview_service),
) -> InterviewCompleteResponse:
    return interview_service.complete_session(
        session_id=request.session_id,
        user_id=current_user.user_id,
    )


@router.get("", response_model=List[SessionSummaryItem])
def list_my_interviews(
    limit: int = Query(default=50, ge=1, le=200),
    mock_interview_id: str | None = Query(default=None, max_length=128),
    current_user: AuthenticatedUser = Depends(get_current_user),
    interview_service: InterviewService = Depends(get_interview_service),
) -> List[SessionSummaryItem]:
    """List persisted interview sessions owned strictly by the authenticated Clerk user."""
    return interview_service.list_user_sessions(
        user_id=current_user.user_id,
        limit=limit,
        mock_interview_id=mock_interview_id,
    )


@router.get("/{session_id}", response_model=InterviewSessionState)
def get_interview_session(
    session_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    interview_service: InterviewService = Depends(get_interview_service),
) -> InterviewSessionState:
    return interview_service.load_session(
        session_id=session_id,
        user_id=current_user.user_id,
    )
