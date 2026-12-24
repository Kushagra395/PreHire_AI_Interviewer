from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


DifficultyLevel = Literal["easy", "medium", "hard"]
TurnAction = Literal["follow_up", "next_question", "complete"]
InterviewStatus = Literal["in_progress", "completed"]


class AuthenticatedUser(BaseModel):
    user_id: str
    email: Optional[str] = None
    claims: Dict[str, object] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: str
    gemini_configured: bool
    gemini_model: str
    embedding_model: str
    clerk_auth_configured: bool
    question_bank_count: int
    embeddings_cached: bool
    embeddings_cache_count: int
    rag_ready: bool
    storage_backend: str = "sqlite"
    firebase_admin_configured: bool = False
    persisted_sessions_count: int = 0
    persisted_resumes_count: int = 0
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SessionSummaryItem(BaseModel):
    session_id: str
    mock_interview_id: Optional[str] = None
    job_role: str
    interview_type: str
    status: InterviewStatus
    main_questions_asked: int
    max_main_questions: int
    resume_aware: bool = False
    created_at: str
    updated_at: str


class RetrievedQuestion(BaseModel):
    id: str
    topic: str
    subtopic: str
    difficulty: DifficultyLevel
    question: str
    reference_answer: str
    key_concepts: List[str]
    evaluation_rubric: str
    similarity_score: float = Field(ge=-1.0, le=1.0)


class QuestionBankItem(BaseModel):
    id: str
    topic: str
    subtopic: str
    difficulty: DifficultyLevel
    question: str
    reference_answer: str
    key_concepts: List[str]
    evaluation_rubric: str


class GeminiTurnDecision(BaseModel):
    """Structured decision schema returned by Gemini on each interview turn."""

    model_config = ConfigDict(extra="ignore")

    action: TurnAction
    question: str = Field(default="")
    topic: str = Field(default="general")
    difficulty: DifficultyLevel = Field(default="medium")
    reason_summary: str = Field(default="")
    next_topic: Optional[str] = None


class ConversationMessage(BaseModel):
    role: Literal["interviewer", "candidate"]
    content: str
    topic: str = "general"
    kind: Literal["intro", "main_question", "follow_up", "answer", "closing"] = "answer"
    difficulty: Optional[DifficultyLevel] = None
    reason_summary: Optional[str] = None
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class TurnRecord(BaseModel):
    turn_index: int
    question_number: int
    is_follow_up: bool
    topic: str
    difficulty: DifficultyLevel
    question: str
    answer: Optional[str] = None
    reason_summary: Optional[str] = None
    reference_concepts: List[str] = Field(default_factory=list)


class ResumeProject(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    summary: str = ""
    technologies: List[str] = Field(default_factory=list)
    highlights: List[str] = Field(default_factory=list)


class ResumeExperience(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: str
    company: str = ""
    duration: Optional[str] = None
    technologies: List[str] = Field(default_factory=list)
    highlights: List[str] = Field(default_factory=list)


class GeminiResumeExtraction(BaseModel):
    """Structured resume facts extracted strictly from PDF text (no invented claims).

    Note: Kept free of nested max_length bounds so Gemini constrained decoding stays compact;
    caps and sanitization are enforced deterministically in ResumeService after validation.
    """

    model_config = ConfigDict(extra="ignore")

    technical_skills: List[str] = Field(default_factory=list)
    programming_languages: List[str] = Field(default_factory=list)
    frameworks_and_tools: List[str] = Field(default_factory=list)
    projects: List[ResumeProject] = Field(default_factory=list)
    experience: List[ResumeExperience] = Field(default_factory=list)
    education_summary: Optional[str] = None
    experience_summary: Optional[str] = None


class ResumeProfile(BaseModel):
    """Sanitized structured resume profile — never contains raw PDF bytes or full raw text."""

    resume_id: str
    filename: str
    technical_skills: List[str] = Field(default_factory=list)
    programming_languages: List[str] = Field(default_factory=list)
    frameworks_and_tools: List[str] = Field(default_factory=list)
    projects: List[ResumeProject] = Field(default_factory=list)
    experience: List[ResumeExperience] = Field(default_factory=list)
    education_summary: Optional[str] = None
    experience_summary: Optional[str] = None
    extraction_warnings: List[str] = Field(default_factory=list)
    char_count: int = 0
    page_count: int = 0
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class StoredResumeRecord(BaseModel):
    """Owner-scoped ephemeral resume profile persisted on backend disk (TTL-expired)."""

    user_id: str
    profile: ResumeProfile
    expires_at_epoch: float


class ResumeUploadResponse(BaseModel):
    resume_id: str
    profile: ResumeProfile
    suggested_rag_topics: List[RetrievedQuestion] = Field(default_factory=list)
    message: str


class InterviewSessionState(BaseModel):
    session_id: str
    user_id: str
    mock_interview_id: Optional[str] = None
    job_role: str
    job_description: str
    experience_years: float = Field(ge=0, le=50)
    tech_stack: str
    interview_type: str = "technical"
    max_main_questions: int = Field(default=5, ge=2, le=10)
    max_follow_ups_per_question: int = Field(default=1, ge=0, le=3)

    # Optional resume personalization (never shared across users)
    resume_id: Optional[str] = None
    resume_profile: Optional[ResumeProfile] = None
    resume_questions_asked: int = 0

    status: InterviewStatus = "in_progress"
    introduction: str = ""
    current_topic: str = ""
    current_question: str = ""
    current_difficulty: DifficultyLevel = "medium"
    current_is_follow_up: bool = False
    main_questions_asked: int = 0
    follow_up_count_current: int = 0
    topics_queue: List[str] = Field(default_factory=list)
    completed_topics: List[str] = Field(default_factory=list)
    previous_questions: List[str] = Field(default_factory=list)
    turns: List[TurnRecord] = Field(default_factory=list)
    conversation_history: List[ConversationMessage] = Field(default_factory=list)
    retrieved_references: List[RetrievedQuestion] = Field(default_factory=list)
    closing_message: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class InterviewStartRequest(BaseModel):
    job_role: str = Field(min_length=2, max_length=120)
    job_description: str = Field(min_length=5, max_length=4000)
    experience_years: float = Field(ge=0, le=50)
    tech_stack: str = Field(min_length=1, max_length=500)
    interview_type: Literal["technical", "mixed", "behavioral"] = "technical"
    max_main_questions: Optional[int] = Field(default=None, ge=2, le=10)
    mock_interview_id: Optional[str] = Field(default=None, max_length=128)
    resume_id: Optional[str] = Field(default=None, max_length=128)


class InterviewStartResponse(BaseModel):
    session_id: str
    status: InterviewStatus
    introduction: str
    current_question: str
    current_topic: str
    current_difficulty: DifficultyLevel
    main_questions_asked: int
    max_main_questions: int
    is_follow_up: bool = False
    resume_aware: bool = False
    retrieved_context: List[RetrievedQuestion] = Field(default_factory=list)


class InterviewTurnRequest(BaseModel):
    session_id: str = Field(min_length=4, max_length=128)
    answer: str = Field(min_length=1, max_length=6000)

    @field_validator("answer")
    @classmethod
    def answer_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Answer cannot be empty or whitespace only.")
        return stripped


class InterviewTurnResponse(BaseModel):
    session_id: str
    status: InterviewStatus
    action: TurnAction
    question: str
    topic: str
    difficulty: DifficultyLevel
    reason_summary: str
    next_topic: Optional[str] = None
    is_follow_up: bool
    follow_up_count_current: int
    main_questions_asked: int
    max_main_questions: int
    retrieved_context: List[RetrievedQuestion] = Field(default_factory=list)


class InterviewCompleteRequest(BaseModel):
    session_id: str = Field(min_length=4, max_length=128)


class InterviewCompleteResponse(BaseModel):
    session_id: str
    status: InterviewStatus
    closing_message: str
    total_questions_asked: int
    total_answers_submitted: int
    topics_covered: List[str]


class EvaluationRequest(BaseModel):
    question: str = Field(min_length=5, max_length=2000)
    user_answer: str = Field(min_length=5, max_length=6000)
    job_role: str = Field(default="Software Engineer", min_length=2, max_length=120)
    tech_stack: str = Field(default="", max_length=500)
    experience_years: float = Field(default=0, ge=0, le=50)
    reference_answer: Optional[str] = Field(default=None, max_length=4000)
    session_id: Optional[str] = Field(default=None, max_length=128)
    conversation_context: Optional[str] = Field(default=None, max_length=4000)

    @field_validator("user_answer")
    @classmethod
    def user_answer_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 5:
            raise ValueError("Answer must be at least 5 non-whitespace characters.")
        return stripped


class GeminiEvaluationPayload(BaseModel):
    """Raw structured evaluation output expected from Gemini."""

    model_config = ConfigDict(extra="ignore")

    technical_correctness: float = Field(ge=1.0, le=10.0)
    conceptual_understanding: float = Field(ge=1.0, le=10.0)
    depth: float = Field(ge=1.0, le=10.0)
    clarity: float = Field(ge=1.0, le=10.0)
    communication: float = Field(ge=1.0, le=10.0)
    strengths: List[str] = Field(default_factory=list, max_length=8)
    improvements: List[str] = Field(default_factory=list, max_length=8)
    ideal_answer: str = Field(min_length=1)
    reasoning_summary: str = Field(min_length=1)


class EvaluationResponse(BaseModel):
    technical_correctness: float = Field(ge=1.0, le=10.0)
    conceptual_understanding: float = Field(ge=1.0, le=10.0)
    depth: float = Field(ge=1.0, le=10.0)
    clarity: float = Field(ge=1.0, le=10.0)
    communication: float = Field(ge=1.0, le=10.0)
    overall_score: float = Field(ge=1.0, le=10.0)
    strengths: List[str] = Field(default_factory=list)
    improvements: List[str] = Field(default_factory=list)
    ideal_answer: str
    reasoning_summary: str
    retrieved_context: List[RetrievedQuestion] = Field(default_factory=list)
    rubric_version: str = "v1-5dim-1to10"


class RAGSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=4, ge=1, le=10)
    topic: Optional[str] = None


class RAGSearchResponse(BaseModel):
    query: str
    matches: List[RetrievedQuestion]
    embedding_model: str
    cache_used: bool
