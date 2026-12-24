from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini (server-side only)
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    gemini_embedding_model: str = Field(
        default="gemini-embedding-001", alias="GEMINI_EMBEDDING_MODEL"
    )
    gemini_timeout_seconds: float = Field(default=30.0, alias="GEMINI_TIMEOUT_SECONDS")
    gemini_max_retries: int = Field(default=2, alias="GEMINI_MAX_RETRIES")

    # Clerk JWT verification
    clerk_issuer: str = Field(default="", alias="CLERK_ISSUER")
    clerk_jwks_url: str = Field(default="", alias="CLERK_JWKS_URL")
    clerk_authorized_parties: str = Field(default="", alias="CLERK_AUTHORIZED_PARTIES")

    # CORS & security
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173", alias="CORS_ORIGINS"
    )
    rate_limit_requests_per_minute: int = Field(
        default=60, alias="RATE_LIMIT_REQUESTS_PER_MINUTE"
    )

    # Interview & RAG defaults
    max_follow_ups_per_question: int = Field(
        default=1, alias="MAX_FOLLOW_UPS_PER_QUESTION"
    )
    max_main_questions: int = Field(default=5, alias="MAX_MAIN_QUESTIONS")
    rag_top_k: int = Field(default=4, alias="RAG_TOP_K")

    # Resume upload limits (in-memory PDF parsing, ephemeral structured profiles only)
    max_resume_size_bytes: int = Field(default=5 * 1024 * 1024, alias="MAX_RESUME_SIZE_BYTES")
    max_resume_pages: int = Field(default=15, alias="MAX_RESUME_PAGES")
    resume_ttl_hours: int = Field(default=24, alias="RESUME_TTL_HOURS")

    # Persistence backend: "sqlite" (default, zero external creds) or "firestore" (requires Admin SDK)
    storage_backend: str = Field(default="sqlite", alias="STORAGE_BACKEND")
    sqlite_db_path: str = Field(default="", alias="SQLITE_DB_PATH")
    firebase_credentials_path: str = Field(default="", alias="FIREBASE_CREDENTIALS_PATH")
    firebase_service_account_json: str = Field(default="", alias="FIREBASE_SERVICE_ACCOUNT_JSON")

    # Local persistent data paths
    data_dir: Path = BACKEND_ROOT / "app" / "data"

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def authorized_party_list(self) -> List[str]:
        return [p.strip() for p in self.clerk_authorized_parties.split(",") if p.strip()]

    @property
    def resolved_jwks_url(self) -> str:
        if self.clerk_jwks_url.strip():
            return self.clerk_jwks_url.strip()
        if self.clerk_issuer.strip():
            return f"{self.clerk_issuer.rstrip('/')}/.well-known/jwks.json"
        return ""

    @property
    def question_bank_path(self) -> Path:
        return self.data_dir / "question_bank.json"

    @property
    def embeddings_cache_path(self) -> Path:
        return self.data_dir / "embeddings_cache.npz"

    @property
    def embeddings_meta_path(self) -> Path:
        return self.data_dir / "embeddings_meta.json"

    @property
    def sessions_dir(self) -> Path:
        return self.data_dir / "sessions"

    @property
    def resumes_dir(self) -> Path:
        return self.data_dir / "resumes"

    @property
    def resolved_sqlite_path(self) -> Path:
        if self.sqlite_db_path.strip():
            return Path(self.sqlite_db_path.strip())
        return self.data_dir / "prehire.db"

    @property
    def firebase_admin_configured(self) -> bool:
        return bool(
            self.firebase_credentials_path.strip()
            or self.firebase_service_account_json.strip()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
