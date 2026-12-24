from abc import ABC, abstractmethod
from typing import List, Optional

from app.schemas import InterviewSessionState, StoredResumeRecord


class SessionStore(ABC):
    """Persistent repository interface for multi-turn interview sessions."""

    @abstractmethod
    def save_session(self, session: InterviewSessionState) -> None:
        """Idempotently create or update an interview session."""

    @abstractmethod
    def get_session(self, session_id: str) -> Optional[InterviewSessionState]:
        """Return session state by ID, or None if missing."""

    @abstractmethod
    def list_sessions_for_user(self, user_id: str, limit: int = 50) -> List[InterviewSessionState]:
        """Return sessions owned exclusively by user_id, newest first."""

    @abstractmethod
    def delete_session(self, session_id: str) -> bool:
        """Delete a session by ID; return True if a row/doc was deleted."""

    @abstractmethod
    def count_sessions(self) -> int:
        """Return total persisted session count (diagnostic metric only)."""


class ResumeStore(ABC):
    """Persistent repository interface for ephemeral structured resume profiles."""

    @abstractmethod
    def save_resume(self, record: StoredResumeRecord) -> None:
        """Idempotently store a structured resume profile (never raw PDF bytes)."""

    @abstractmethod
    def get_resume(self, resume_id: str) -> Optional[StoredResumeRecord]:
        """Return stored resume record by ID, or None if missing."""

    @abstractmethod
    def delete_resume(self, resume_id: str) -> bool:
        """Delete a resume profile by ID; return True if deleted."""

    @abstractmethod
    def cleanup_expired(self, now_epoch: float) -> int:
        """Remove all resume records whose expires_at_epoch < now_epoch."""

    @abstractmethod
    def count_resumes(self) -> int:
        """Return total persisted resume record count (diagnostic metric only)."""
