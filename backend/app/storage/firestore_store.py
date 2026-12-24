"""Optional Firebase Admin Firestore adapter for SessionStore & ResumeStore.

Activated only when STORAGE_BACKEND=firestore and firebase-admin + service account
credentials (FIREBASE_CREDENTIALS_PATH or FIREBASE_SERVICE_ACCOUNT_JSON) are configured.
All collections written here (`interviewSessions`, `resumeProfiles`) are denied to
client SDKs in `firestore.rules`.
"""

import json
import time
from typing import Any, List, Optional

from app.config import Settings
from app.schemas import InterviewSessionState, StoredResumeRecord
from app.storage.base import ResumeStore, SessionStore

SESSIONS_COLLECTION = "interviewSessions"
RESUMES_COLLECTION = "resumeProfiles"


def init_firebase_admin(settings: Settings) -> Any:
    """Initialize Firebase Admin SDK once from explicit server-side credentials."""
    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError as exc:
        raise RuntimeError(
            "firebase-admin is not installed. Run `pip install firebase-admin` to enable "
            "Firestore backend storage or Clerk→Firebase custom token minting."
        ) from exc

    if firebase_admin._apps:
        return firebase_admin.get_app()

    if settings.firebase_service_account_json.strip():
        cred_dict = json.loads(settings.firebase_service_account_json)
        cred = credentials.Certificate(cred_dict)
    elif settings.firebase_credentials_path.strip():
        cred = credentials.Certificate(settings.firebase_credentials_path.strip())
    else:
        raise RuntimeError(
            "Firebase Admin credentials missing. Set FIREBASE_CREDENTIALS_PATH or "
            "FIREBASE_SERVICE_ACCOUNT_JSON in backend/.env."
        )

    return firebase_admin.initialize_app(cred)


class FirestoreSessionStore(SessionStore):
    """Server-side Firestore SessionStore using Firebase Admin SDK."""

    def __init__(self, firestore_client: Any):
        self._col = firestore_client.collection(SESSIONS_COLLECTION)

    def save_session(self, session: InterviewSessionState) -> None:
        self._col.document(session.session_id).set(session.model_dump(mode="json"))

    def get_session(self, session_id: str) -> Optional[InterviewSessionState]:
        snap = self._col.document(session_id).get()
        if not snap.exists:
            return None
        return InterviewSessionState.model_validate(snap.to_dict())

    def list_sessions_for_user(self, user_id: str, limit: int = 50) -> List[InterviewSessionState]:
        docs = self._col.where("user_id", "==", user_id).limit(max(1, min(limit, 200))).stream()
        items = [InterviewSessionState.model_validate(d.to_dict()) for d in docs]
        items.sort(key=lambda s: s.updated_at, reverse=True)
        return items

    def delete_session(self, session_id: str) -> bool:
        ref = self._col.document(session_id)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def count_sessions(self) -> int:
        return sum(1 for _ in self._col.select([]).stream())


class FirestoreResumeStore(ResumeStore):
    """Server-side Firestore ResumeStore with TTL expiry cleanup."""

    def __init__(self, firestore_client: Any):
        self._col = firestore_client.collection(RESUMES_COLLECTION)

    def save_resume(self, record: StoredResumeRecord) -> None:
        self._col.document(record.profile.resume_id).set(record.model_dump(mode="json"))

    def get_resume(self, resume_id: str) -> Optional[StoredResumeRecord]:
        snap = self._col.document(resume_id).get()
        if not snap.exists:
            return None
        return StoredResumeRecord.model_validate(snap.to_dict())

    def delete_resume(self, resume_id: str) -> bool:
        ref = self._col.document(resume_id)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def cleanup_expired(self, now_epoch: float | None = None) -> int:
        cutoff = float(now_epoch if now_epoch is not None else time.time())
        docs = self._col.where("expires_at_epoch", "<", cutoff).stream()
        deleted = 0
        for doc in docs:
            doc.reference.delete()
            deleted += 1
        return deleted

    def count_resumes(self) -> int:
        return sum(1 for _ in self._col.select([]).stream())
