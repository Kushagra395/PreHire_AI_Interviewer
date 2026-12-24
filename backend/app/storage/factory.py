import logging
from typing import Tuple

from app.config import Settings
from app.storage.base import ResumeStore, SessionStore
from app.storage.firestore_store import (
    FirestoreResumeStore,
    FirestoreSessionStore,
    init_firebase_admin,
)
from app.storage.sqlite_store import (
    SQLiteDatabase,
    SQLiteResumeStore,
    SQLiteSessionStore,
)

logger = logging.getLogger(__name__)


def build_stores(settings: Settings) -> Tuple[SessionStore, ResumeStore, str]:
    """Instantiate configured SessionStore & ResumeStore pair.

    Returns (session_store, resume_store, active_backend_name).
    """
    backend = settings.storage_backend.strip().lower()

    if backend == "firestore":
        app = init_firebase_admin(settings)
        from firebase_admin import firestore

        client = firestore.client(app=app)
        logger.info("Using Firebase Admin Firestore backend for sessions & resume profiles.")
        return FirestoreSessionStore(client), FirestoreResumeStore(client), "firestore"

    if backend != "sqlite":
        raise ValueError(
            f"Unsupported STORAGE_BACKEND='{settings.storage_backend}'. Use 'sqlite' or 'firestore'."
        )

    db = SQLiteDatabase(settings.resolved_sqlite_path)
    logger.info("Using ACID SQLite backend (WAL mode) at %s", settings.resolved_sqlite_path)
    return SQLiteSessionStore(db), SQLiteResumeStore(db), "sqlite"
