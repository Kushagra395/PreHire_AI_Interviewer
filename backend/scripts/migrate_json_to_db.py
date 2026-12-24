"""Idempotent migration script: copy legacy local JSON sessions & resume profiles into the persistent DB.

- NEVER deletes or modifies source JSON files (safe backup preserved).
- Safe to re-run multiple times (idempotent upsert by primary key).
- Skips already-expired resume profiles by default and cleans up expired rows.
- Never prints resume contents or secrets.

Usage:
    cd backend
    source .venv/bin/activate
    python scripts/migrate_json_to_db.py
"""

import json
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings  # noqa: E402
from app.schemas import InterviewSessionState, StoredResumeRecord  # noqa: E402
from app.storage.factory import build_stores  # noqa: E402


def migrate_directory(
    sessions_dir: Path,
    resumes_dir: Path,
    session_store,
    resume_store,
) -> dict:
    stats = {
        "sessions_migrated": 0,
        "sessions_failed": 0,
        "resumes_migrated": 0,
        "resumes_skipped_expired": 0,
        "resumes_failed": 0,
        "expired_rows_cleaned": 0,
    }
    now = time.time()

    if sessions_dir.exists():
        for path in sorted(sessions_dir.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                session = InterviewSessionState.model_validate(raw)
                session_store.save_session(session)
                stats["sessions_migrated"] += 1
            except Exception as exc:
                print(f"WARN: failed migrating session {path.name}: {type(exc).__name__}")
                stats["sessions_failed"] += 1

    if resumes_dir.exists():
        for path in sorted(resumes_dir.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                record = StoredResumeRecord.model_validate(raw)
                if record.expires_at_epoch < now:
                    stats["resumes_skipped_expired"] += 1
                    continue
                resume_store.save_resume(record)
                stats["resumes_migrated"] += 1
            except Exception as exc:
                print(f"WARN: failed migrating resume {path.name}: {type(exc).__name__}")
                stats["resumes_failed"] += 1

    stats["expired_rows_cleaned"] = resume_store.cleanup_expired(now)
    return stats


def main() -> None:
    settings = get_settings()
    session_store, resume_store, backend_name = build_stores(settings)
    print(f"Target persistence backend: {backend_name}")
    stats = migrate_directory(
        settings.sessions_dir,
        settings.resumes_dir,
        session_store,
        resume_store,
    )
    print("Migration summary (source JSON backups preserved):")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print(
        f"Total in DB -> sessions={session_store.count_sessions()}, "
        f"resumes={resume_store.count_resumes()}"
    )


if __name__ == "__main__":
    main()
