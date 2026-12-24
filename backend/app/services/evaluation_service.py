import logging
from typing import List, Optional

from app.config import Settings
from app.schemas import (
    EvaluationRequest,
    EvaluationResponse,
    GeminiEvaluationPayload,
    ResumeProfile,
    RetrievedQuestion,
)
from app.services.gemini_service import GeminiService
from app.services.rag_service import RAGService
from app.services.resume_service import format_resume_context

logger = logging.getLogger(__name__)

EVALUATION_SYSTEM_INSTRUCTION = """You are an expert technical hiring rubric evaluator for PreHire.

Evaluation principles:
1. Score each of the 5 criteria fairly on a 1–10 scale:
   - technical_correctness: factual accuracy, valid algorithms/APIs/architecture, absence of errors.
   - conceptual_understanding: grasp of underlying principles, "why" rather than just memorized terms.
   - depth: edge cases, trade-offs, scalability, complexity, concrete real-world nuance.
   - clarity: logical structure, precision, directness without rambling.
   - communication: professional phrasing, conciseness, ease of following the explanation.
2. Accept multiple valid technical approaches. Do NOT penalize candidates for wording differences from a reference answer.
3. When candidate resume context is provided, compare project-related answers against the stated resume details where relevant — but NEVER penalize a candidate simply because their resume contains limited implementation details.
4. NEVER mention, penalize, or reward webcam status, camera presence, eye contact, or body language — no video is analyzed.
5. Provide actionable strengths and specific improvements grounded in the question and retrieved concepts.
6. Keep `reasoning_summary` concise (2–4 sentences), transparent, and explainable. Do NOT output private chain-of-thought scratchpads.
7. Return ONLY valid JSON matching the exact schema."""

FEW_SHOT_EXAMPLES = """### Example 1 (Strong Answer)
Question: "Why does Python's GIL matter for CPU-bound vs I/O-bound workloads?"
Candidate Answer: "In CPython, the GIL lets only one thread execute Python bytecode at a time. For CPU-bound tasks, threads contend on the GIL and don't speed up across cores, so multiprocessing or native extensions like NumPy are better. For I/O-bound tasks like HTTP calls or DB queries, threads release the GIL while waiting on I/O, so threading or asyncio works well."
Expected JSON:
{
  "technical_correctness": 9,
  "conceptual_understanding": 9,
  "depth": 8,
  "clarity": 9,
  "communication": 9,
  "strengths": ["Accurately distinguishes CPU-bound vs I/O-bound behavior", "Names practical alternatives (multiprocessing, NumPy, asyncio)"],
  "improvements": ["Could briefly mention that the GIL is specific to CPython and mention free-threaded Python (PEP 703)"],
  "ideal_answer": "In CPython, the Global Interpreter Lock (GIL) allows only one thread to execute Python bytecode at once. CPU-bound workloads cannot scale across cores with standard threads and benefit from multiprocessing or C extensions that release the GIL. I/O-bound workloads release the GIL during blocking waits, making threading or asyncio effective.",
  "reasoning_summary": "The answer is factually accurate, clearly contrasts CPU-bound and I/O-bound trade-offs, and proposes valid alternatives. Mentioning CPython specificity would make it complete."
}

### Example 2 (Partial Answer with Conceptual Gap)
Question: "How do React's useMemo and useCallback differ?"
Candidate Answer: "They are both hooks that make React faster by caching stuff so components don't re-render."
Expected JSON:
{
  "technical_correctness": 5,
  "conceptual_understanding": 4,
  "depth": 3,
  "clarity": 6,
  "communication": 6,
  "strengths": ["Correctly identifies both as memoization hooks in React"],
  "improvements": ["Distinguish that useMemo caches a computed value while useCallback caches a function reference", "Clarify that neither automatically prevents component re-renders without React.memo or dependency checks", "Discuss when memoization adds unnecessary overhead"],
  "ideal_answer": "useMemo memoizes the return value of an expensive calculation, while useCallback memoizes a function reference across renders. Neither prevents a component from re-rendering on its own; they mainly help preserve referential equality for memoized children (React.memo) or effect dependencies. Overusing them can add memory and comparison overhead.",
  "reasoning_summary": "The candidate recognizes the shared caching goal but confuses value vs function memoization and overstates re-render prevention. Depth and accuracy are limited."
}"""


def compute_overall_score(payload: GeminiEvaluationPayload) -> float:
    """Compute overall_score deterministically from the 5 validated rubric dimensions."""
    avg = (
        payload.technical_correctness
        + payload.conceptual_understanding
        + payload.depth
        + payload.clarity
        + payload.communication
    ) / 5.0
    return round(avg, 1)


class EvaluationService:
    """Evaluates candidate answers against a 5-dimension rubric grounded by RAG."""

    def __init__(
        self,
        settings: Settings,
        gemini_service: GeminiService,
        rag_service: RAGService,
    ):
        self.settings = settings
        self.gemini_service = gemini_service
        self.rag_service = rag_service

    def _safe_retrieve(self, query: str) -> List[RetrievedQuestion]:
        try:
            matches, _ = self.rag_service.retrieve(query, top_k=self.settings.rag_top_k)
            return matches
        except Exception as exc:
            logger.warning("RAG retrieval unavailable during evaluation: %s", exc)
            return []

    def evaluate(
        self,
        request: EvaluationRequest,
        *,
        resume_profile: Optional[ResumeProfile] = None,
    ) -> EvaluationResponse:
        rag_query = f"{request.job_role} {request.tech_stack} {request.question}"
        retrieved = self._safe_retrieve(rag_query)
        rag_context = RAGService.format_context_for_prompt(retrieved)

        resume_section = (
            f"Candidate Resume Context (for factual project alignment only — do NOT penalize sparse resume details):\n"
            f"{format_resume_context(resume_profile)}\n\n"
            if resume_profile is not None
            else ""
        )
        ref_section = (
            f"Session Reference Answer:\n{request.reference_answer}\n\n"
            if request.reference_answer and request.reference_answer.strip()
            else ""
        )
        ctx_section = (
            f"Recent Interview Context:\n{request.conversation_context}\n\n"
            if request.conversation_context and request.conversation_context.strip()
            else ""
        )

        prompt = f"""Evaluate the following candidate interview answer using the 5-dimension rubric.

{FEW_SHOT_EXAMPLES}

---

### Target Evaluation Task
Job Role: {request.job_role}
Experience Level: {request.experience_years} years
Tech Stack: {request.tech_stack or "General Software Engineering"}

Question Asked:
{request.question}

Candidate Answer:
{request.user_answer}

{resume_section}{ctx_section}{ref_section}Retrieved Reference Knowledge & Rubrics (use as grounding context):
{rag_context}

Return JSON with fields:
- technical_correctness (number 1-10)
- conceptual_understanding (number 1-10)
- depth (number 1-10)
- clarity (number 1-10)
- communication (number 1-10)
- strengths (array of concise bullet strings)
- improvements (array of concise actionable strings)
- ideal_answer (concise model answer)
- reasoning_summary (concise 2-4 sentence summary explaining the score)"""

        payload = self.gemini_service.generate_json(
            system_instruction=EVALUATION_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_model=GeminiEvaluationPayload,
            temperature=0.2,
        )
        overall = compute_overall_score(payload)

        return EvaluationResponse(
            technical_correctness=round(payload.technical_correctness, 1),
            conceptual_understanding=round(payload.conceptual_understanding, 1),
            depth=round(payload.depth, 1),
            clarity=round(payload.clarity, 1),
            communication=round(payload.communication, 1),
            overall_score=overall,
            strengths=payload.strengths,
            improvements=payload.improvements,
            ideal_answer=payload.ideal_answer,
            reasoning_summary=payload.reasoning_summary,
            retrieved_context=retrieved,
        )
