import io
import json
import logging
import re
import time
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from fastapi import HTTPException, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.config import Settings
from app.schemas import (
    GeminiResumeExtraction,
    ResumeProfile,
    StoredResumeRecord,
)
from app.services.gemini_service import GeminiService
from app.storage.base import ResumeStore
from app.storage.sqlite_store import SQLiteDatabase, SQLiteResumeStore

logger = logging.getLogger(__name__)

MIN_EXTRACTED_CHARS = 50
MAX_TEXT_FOR_LLM_CHARS = 18000
PDF_MAGIC_HEADER = b"%PDF-"

RESUME_EXTRACTION_SYSTEM_INSTRUCTION = """You are a strict, factual technical resume parser.

Rules:
- Extract ONLY facts explicitly written in the provided resume text.
- NEVER invent, infer, embellish, or fabricate skills, tools, frameworks, metrics, project features, or job responsibilities that are not explicitly present.
- Deduplicate items cleanly while preserving accurate technical names (e.g., Python, FastAPI, React, PostgreSQL).
- If a section (projects, experience, education) is absent, return an empty list or null.
- Keep summaries concise and faithful to the source text.
- Return ONLY valid JSON matching the exact schema."""


def sanitize_filename(filename: Optional[str]) -> str:
    if not filename:
        return "resume.pdf"
    base = Path(filename).name
    cleaned = re.sub(r"[^a-zA-Z0-9._ -]", "_", base).strip()
    return cleaned[:120] or "resume.pdf"


def _dedupe_clean(items: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for raw in items:
        item = raw.strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def extract_pdf_text(
    raw_bytes: bytes,
    *,
    filename: str,
    content_type: Optional[str],
    max_size_bytes: int,
    max_pages: int,
) -> Tuple[str, int, List[str]]:
    """Validate and extract text strictly in memory from an uploaded PDF file."""
    warnings: List[str] = []
    safe_name = sanitize_filename(filename)

    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    if len(raw_bytes) > max_size_bytes:
        max_mb = round(max_size_bytes / (1024 * 1024), 1)
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Resume PDF exceeds the {max_mb} MB size limit.",
        )

    ext_ok = safe_name.lower().endswith(".pdf")
    ct = (content_type or "").lower().split(";")[0].strip()
    ct_ok = ct in {"", "application/pdf", "application/x-pdf", "application/octet-stream"}
    magic_ok = raw_bytes[:5] == PDF_MAGIC_HEADER

    if not (ext_ok and ct_ok and magic_ok):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only valid PDF (.pdf) files are accepted.",
        )

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except PdfReadError as exc:
        logger.warning("Corrupted/unreadable PDF rejected (bytes=%d): %s", len(raw_bytes), type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The uploaded PDF is corrupted or unreadable. Please export a clean text-based PDF and try again.",
        ) from exc
    except Exception as exc:
        logger.warning("Unexpected PDF parse failure (bytes=%d): %s", len(raw_bytes), type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Could not parse the uploaded PDF file.",
        ) from exc

    if reader.is_encrypted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Password-protected PDFs cannot be processed. Please upload an unlocked PDF.",
        )

    page_count = len(reader.pages)
    if page_count == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The uploaded PDF contains no pages.",
        )

    if page_count > max_pages:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Resume PDF exceeds the maximum allowed limit of {max_pages} pages.",
        )

    chunks: List[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            page_text = page.extract_text() or ""
            if page_text.strip():
                chunks.append(page_text.strip())
        except Exception as exc:
            logger.warning("Failed reading PDF page %d: %s", idx, type(exc).__name__)
            warnings.append(f"Could not extract text from page {idx}.")

    full_text = "\n\n".join(chunks).strip()
    if len(full_text) < MIN_EXTRACTED_CHARS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Very little selectable text was found in this PDF. It appears to be scanned "
                "or image-based. Please upload a text-based PDF (or continue without a resume)."
            ),
        )

    if len(full_text) > MAX_TEXT_FOR_LLM_CHARS:
        full_text = full_text[:MAX_TEXT_FOR_LLM_CHARS]
        warnings.append("Resume text was truncated to stay within processing limits.")

    # Never log resume text contents — only non-sensitive stats
    logger.info("Extracted PDF text in memory: pages=%d chars=%d bytes=%d", page_count, len(full_text), len(raw_bytes))
    return full_text, page_count, warnings


def format_resume_context(profile: Optional[ResumeProfile]) -> str:
    """Render concise structured resume facts for grounding LLM prompts."""
    if profile is None:
        return "No candidate resume provided."

    parts: List[str] = []
    if profile.programming_languages:
        parts.append(f"Programming Languages: {', '.join(profile.programming_languages)}")
    if profile.frameworks_and_tools:
        parts.append(f"Frameworks & Tools: {', '.join(profile.frameworks_and_tools)}")
    if profile.technical_skills:
        parts.append(f"Technical Skills: {', '.join(profile.technical_skills)}")
    if profile.experience_summary:
        parts.append(f"Experience Summary: {profile.experience_summary}")
    if profile.projects:
        proj_lines = []
        for p in profile.projects[:6]:
            tech = f" [{', '.join(p.technologies)}]" if p.technologies else ""
            summary = f": {p.summary}" if p.summary else ""
            hl = f" Highlights: {'; '.join(p.highlights[:3])}" if p.highlights else ""
            proj_lines.append(f"- {p.name}{tech}{summary}{hl}")
        parts.append("Projects:\n" + "\n".join(proj_lines))
    if profile.experience:
        exp_lines = []
        for e in profile.experience[:5]:
            comp = f" @ {e.company}" if e.company else ""
            dur = f" ({e.duration})" if e.duration else ""
            tech = f" [{', '.join(e.technologies)}]" if e.technologies else ""
            hl = f" Highlights: {'; '.join(e.highlights[:3])}" if e.highlights else ""
            exp_lines.append(f"- {e.role}{comp}{dur}{tech}{hl}")
        parts.append("Experience:\n" + "\n".join(exp_lines))
    if profile.education_summary:
        parts.append(f"Education: {profile.education_summary}")

    return "\n".join(parts) if parts else "Resume uploaded, but limited structured facts were extracted."


def build_resume_rag_query(
    profile: ResumeProfile,
    *,
    job_role: str = "",
    tech_stack: str = "",
    focus_topic: str = "",
) -> str:
    """Build a semantic retrieval query combining resume skills/projects with role context."""
    tokens: List[str] = []
    if job_role:
        tokens.append(job_role)
    if focus_topic:
        tokens.append(focus_topic)
    if tech_stack:
        tokens.append(tech_stack)
    tokens.extend(profile.programming_languages[:8])
    tokens.extend(profile.frameworks_and_tools[:10])
    tokens.extend(profile.technical_skills[:12])
    for proj in profile.projects[:4]:
        tokens.append(proj.name)
        tokens.extend(proj.technologies[:6])
        if proj.summary:
            tokens.append(proj.summary[:160])
    for exp in profile.experience[:3]:
        tokens.append(exp.role)
        tokens.extend(exp.technologies[:5])
    return " ".join(t.strip() for t in tokens if t and t.strip())[:1000]


class ResumeService:
    """Handles in-memory PDF extraction, structured Gemini parsing, and persistent owner-scoped storage."""

    def __init__(
        self,
        settings: Settings,
        gemini_service: GeminiService,
        resume_store: Optional[ResumeStore] = None,
    ):
        self.settings = settings
        self.gemini_service = gemini_service
        self.resume_store: ResumeStore = resume_store or SQLiteResumeStore(
            SQLiteDatabase(settings.resolved_sqlite_path)
        )

    @staticmethod
    def _validate_resume_id(resume_id: str) -> str:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", resume_id)
        if not safe_id or safe_id != resume_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid resume_id format.",
            )
        return safe_id

    def cleanup_expired(self) -> int:
        deleted = self.resume_store.cleanup_expired(time.time())
        if deleted:
            logger.info("Cleaned up %d expired resume profile(s).", deleted)
        return deleted

    def process_upload(
        self,
        *,
        raw_bytes: bytes,
        filename: str,
        content_type: Optional[str],
        user_id: str,
    ) -> ResumeProfile:
        self.cleanup_expired()

        extracted_text, page_count, warnings = extract_pdf_text(
            raw_bytes,
            filename=filename,
            content_type=content_type,
            max_size_bytes=self.settings.max_resume_size_bytes,
            max_pages=self.settings.max_resume_pages,
        )

        # Prompt contains extracted text ONLY for Gemini parsing — never logged!
        prompt = f"""Extract structured technical interview facts from this resume text.
Only include facts explicitly stated below. Do NOT invent or assume any skills, features, or metrics.

<resume_text>
{extracted_text}
</resume_text>

Return JSON with:
- technical_skills: list of technical skills/concepts explicitly mentioned
- programming_languages: list of programming languages explicitly mentioned
- frameworks_and_tools: list of frameworks, libraries, databases, cloud, and dev tools explicitly mentioned
- projects: list of projects (name, concise summary, technologies explicitly listed, concise highlights)
- experience: list of internships/jobs (role, company, duration if stated, technologies explicitly listed, concise highlights)
- education_summary: brief education string or null
- experience_summary: brief 1-2 sentence experience overview or null"""

        parsed = self.gemini_service.generate_json(
            system_instruction=RESUME_EXTRACTION_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_model=GeminiResumeExtraction,
            temperature=0.0,
            max_output_tokens=2048,
        )

        resume_id = f"res_{uuid.uuid4().hex[:16]}"
        profile = ResumeProfile(
            resume_id=resume_id,
            filename=sanitize_filename(filename),
            technical_skills=_dedupe_clean(parsed.technical_skills)[:40],
            programming_languages=_dedupe_clean(parsed.programming_languages)[:25],
            frameworks_and_tools=_dedupe_clean(parsed.frameworks_and_tools)[:35],
            projects=parsed.projects[:10],
            experience=parsed.experience[:10],
            education_summary=(parsed.education_summary or "").strip()[:400] or None,
            experience_summary=(parsed.experience_summary or "").strip()[:600] or None,
            extraction_warnings=warnings,
            char_count=len(extracted_text),
            page_count=page_count,
        )

        if not (
            profile.technical_skills
            or profile.programming_languages
            or profile.frameworks_and_tools
            or profile.projects
            or profile.experience
        ):
            profile.extraction_warnings.append(
                "No explicit technical skills or projects were detected in this PDF."
            )

        record = StoredResumeRecord(
            user_id=user_id,
            profile=profile,
            expires_at_epoch=time.time() + (self.settings.resume_ttl_hours * 3600),
        )
        self.resume_store.save_resume(record)
        logger.info(
            "Stored structured resume profile: id=%s skills=%d projects=%d exp=%d",
            resume_id,
            len(profile.technical_skills) + len(profile.programming_languages),
            len(profile.projects),
            len(profile.experience),
        )
        return profile

    def load_profile(
        self, resume_id: str, user_id: str, *, allow_missing: bool = False
    ) -> Optional[ResumeProfile]:
        safe_id = self._validate_resume_id(resume_id)
        record = self.resume_store.get_resume(safe_id)
        if record is None:
            if allow_missing:
                return None
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Resume profile not found or expired.",
            )
        if record.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this resume profile.",
            )
        if record.expires_at_epoch < time.time():
            self.resume_store.delete_resume(safe_id)
            if allow_missing:
                return None
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Resume profile has expired. Please re-upload if desired.",
            )
        return record.profile

    def delete_profile(self, resume_id: str, user_id: str) -> bool:
        safe_id = self._validate_resume_id(resume_id)
        record = self.resume_store.get_resume(safe_id)
        if record is None:
            return False
        if record.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to delete this resume profile.",
            )
        deleted = self.resume_store.delete_resume(safe_id)
        if deleted:
            logger.info("Deleted structured resume profile: id=%s", safe_id)
        return deleted
