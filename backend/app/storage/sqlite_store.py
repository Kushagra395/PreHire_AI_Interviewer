import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import List, Optional

from app.schemas import InterviewSessionState, StoredResumeRecord
from app.storage.base import ResumeStore, SessionStore


class SQLiteDatabase:
    """Thread-safe WAL-mode SQLite database for durable session & resume persistence."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS interview_sessions (
                        session_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        mock_interview_id TEXT,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        payload_json TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_sessions_user_updated
                    ON interview_sessions (user_id, updated_at DESC);
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS resume_profiles (
                        resume_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        filename TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        expires_at_epoch REAL NOT NULL,
                        payload_json TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_resumes_user
                    ON resume_profiles (user_id);
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_resumes_expires
                    ON resume_profiles (expires_at_epoch);
                    """
                )
            finally:
                conn.close()


class SQLiteSessionStore(SessionStore):
    """ACID SQLite implementation of SessionStore surviving restarts & concurrent users."""

    def __init__(self, db: SQLiteDatabase):
        self.db = db

    def save_session(self, session: InterviewSessionState) -> None:
        payload = session.model_dump_json()
        with self.db._lock:
            conn = self.db._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                conn.execute(
                    """
                    INSERT INTO interview_sessions
                        (session_id, user_id, mock_interview_id, status, created_at, updated_at, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        user_id = excluded.user_id,
                        mock_interview_id = excluded.mock_interview_id,
                        status = excluded.status,
                        updated_at = excluded.updated_at,
                        payload_json = excluded.payload_json
                    """,
                    (
                        session.session_id,
                        session.user_id,
                        session.mock_interview_id,
                        session.status,
                        session.created_at,
                        session.updated_at,
                        payload,
                    ),
                )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
            finally:
                conn.close()

    def get_session(self, session_id: str) -> Optional[InterviewSessionState]:
        with self.db._lock:
            conn = self.db._connect()
            try:
                row = conn.execute(
                    "SELECT payload_json FROM interview_sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                if row is None:
                    return None
                return InterviewSessionState.model_validate(json.loads(row["payload_json"]))
            finally:
                conn.close()

    def list_sessions_for_user(self, user_id: str, limit: int = 50) -> List[InterviewSessionState]:
        with self.db._lock:
            conn = self.db._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT payload_json FROM interview_sessions
                    WHERE user_id = ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (user_id, max(1, min(limit, 200))),
                ).fetchall()
                return [
                    InterviewSessionState.model_validate(json.loads(r["payload_json"]))
                    for r in rows
                ]
            finally:
                conn.close()

    def delete_session(self, session_id: str) -> bool:
        with self.db._lock:
            conn = self.db._connect()
            try:
                cur = conn.execute(
                    "DELETE FROM interview_sessions WHERE session_id = ?",
                    (session_id,),
                )
                return cur.rowcount > 0
            finally:
                conn.close()

    def count_sessions(self) -> int:
        with self.db._lock:
            conn = self.db._connect()
            try:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM interview_sessions").fetchone()
                return int(row["cnt"]) if row else 0
            finally:
                conn.close()


class SQLiteResumeStore(ResumeStore):
    """ACID SQLite implementation of ResumeStore with indexed TTL cleanup."""

    def __init__(self, db: SQLiteDatabase):
        self.db = db

    def save_resume(self, record: StoredResumeRecord) -> None:
        payload = record.model_dump_json()
        with self.db._lock:
            conn = self.db._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                conn.execute(
                    """
                    INSERT INTO resume_profiles
                        (resume_id, user_id, filename, created_at, expires_at_epoch, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(resume_id) DO UPDATE SET
                        user_id = excluded.user_id,
                        filename = excluded.filename,
                        expires_at_epoch = excluded.expires_at_epoch,
                        payload_json = excluded.payload_json
                    """,
                    (
                        record.profile.resume_id,
                        record.user_id,
                        record.profile.filename,
                        record.profile.created_at,
                        float(record.expires_at_epoch),
                        payload,
                    ),
                )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
            finally:
                conn.close()

    def get_resume(self, resume_id: str) -> Optional[StoredResumeRecord]:
        with self.db._lock:
            conn = self.db._connect()
            try:
                row = conn.execute(
                    "SELECT payload_json FROM resume_profiles WHERE resume_id = ?",
                    (resume_id,),
                ).fetchone()
                if row is None:
                    return None
                return StoredResumeRecord.model_validate(json.loads(row["payload_json"]))
            finally:
                conn.close()

    def delete_resume(self, resume_id: str) -> bool:
        with self.db._lock:
            conn = self.db._connect()
            try:
                cur = conn.execute(
                    "DELETE FROM resume_profiles WHERE resume_id = ?",
                    (resume_id,),
                )
                return cur.rowcount > 0
            finally:
                conn.close()

    def cleanup_expired(self, now_epoch: float | None = None) -> int:
        cutoff = float(now_epoch if now_epoch is not None else time.time())
        with self.db._lock:
            conn = self.db._connect()
            try:
                cur = conn.execute(
                    "DELETE FROM resume_profiles WHERE expires_at_epoch < ?",
                    (cutoff,),
                )
                return int(cur.rowcount or 0)
            finally:
                conn.close()

    def count_resumes(self) -> int:
        with self.db._lock:
            conn = self.db._connect()
            try:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM resume_profiles").fetchone()
                return int(row["cnt"]) if row else 0
            finally:
                conn.close()
