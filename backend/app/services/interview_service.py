import json
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import HTTPException, status

from app.config import Settings
from app.schemas import (
    ConversationMessage,
    DifficultyLevel,
    GeminiTurnDecision,
    InterviewCompleteResponse,
    InterviewSessionState,
    InterviewStartRequest,
    InterviewStartResponse,
    InterviewTurnResponse,
    ResumeProfile,
    RetrievedQuestion,
    SessionSummaryItem,
    TurnRecord,
)
from app.services.gemini_service import GeminiService
from app.services.rag_service import RAGService
from app.services.resume_service import build_resume_rag_query, format_resume_context
from app.storage.base import SessionStore
from app.storage.sqlite_store import SQLiteDatabase, SQLiteSessionStore

logger = logging.getLogger(__name__)


def _normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()


def _question_overlap_ratio(a: str, b: str) -> float:
    tokens_a = set(_normalize_question(a).split())
    tokens_b = set(_normalize_question(b).split())
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


def _initial_difficulty(experience_years: float) -> DifficultyLevel:
    if experience_years < 1.5:
        return "easy"
    if experience_years < 4.5:
        return "medium"
    return "hard"


def _build_topics_queue(tech_stack: str, job_role: str, interview_type: str, target_count: int) -> List[str]:
    parsed = [t.strip() for t in re.split(r"[,;/|\n]+", tech_stack) if t.strip()]
    topics: List[str] = []
    for item in parsed:
        if item.lower() not in {t.lower() for t in topics}:
            topics.append(item)

    if interview_type == "behavioral":
        defaults = [
            "Project ownership & impact",
            "Debugging & problem solving",
            "Collaboration & communication",
            "Handling ambiguity & trade-offs",
            f"Role fit for {job_role}",
        ]
    elif interview_type == "mixed":
        defaults = [
            f"Core fundamentals for {job_role}",
            "System design & trade-offs",
            "Debugging & production reliability",
            "Collaboration & engineering judgment",
        ]
    else:
        defaults = [
            f"Core fundamentals for {job_role}",
            "Applied problem solving",
            "Architecture & trade-offs",
            "Debugging & edge cases",
        ]

    for fallback in defaults:
        if len(topics) >= target_count:
            break
        if fallback.lower() not in {t.lower() for t in topics}:
            topics.append(fallback)

    return topics[: max(target_count, 2)]


INTERVIEWER_SYSTEM_INSTRUCTION = """You are PreHire, an experienced, encouraging, technically rigorous AI interviewer conducting a live, one-question-at-a-time mock interview.

Strict rules:
- Ask ONLY ONE clear, concise question per turn.
- Stay grounded in the job role, tech stack, experience level, conversation history, retrieved reference concepts, and candidate resume facts (when provided).
- When a resume is provided, ask a BALANCED mixture: core technical fundamentals, resume skills, project/internship questions, technical decisions/trade-offs, and contextual follow-ups. Do NOT ask every question solely from the resume.
- NEVER invent project features, architectures, metrics, or tools that are not explicitly present in the candidate's resume or their answers.
- Never repeat or lightly paraphrase any previously asked question.
- Never hallucinate candidate answers or claim you can see video/camera/facial expressions.
- Adapt difficulty naturally based on the candidate's demonstrated depth.
- Only return valid JSON matching the exact schema provided."""


class InterviewService:
    """Manages isolated multi-turn interview sessions with strict state-machine guards."""

    def __init__(
        self,
        settings: Settings,
        gemini_service: GeminiService,
        rag_service: RAGService,
        session_store: Optional[SessionStore] = None,
    ):
        self.settings = settings
        self.gemini_service = gemini_service
        self.rag_service = rag_service
        self.session_store: SessionStore = session_store or SQLiteSessionStore(
            SQLiteDatabase(settings.resolved_sqlite_path)
        )

    @staticmethod
    def _validate_session_id(session_id: str) -> str:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", session_id)
        if not safe_id or safe_id != session_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid session_id format.",
            )
        return safe_id

    def save_session(self, session: InterviewSessionState) -> None:
        self._validate_session_id(session.session_id)
        session.updated_at = datetime.now(timezone.utc).isoformat()
        self.session_store.save_session(session)

    def load_session(self, session_id: str, user_id: str) -> InterviewSessionState:
        safe_id = self._validate_session_id(session_id)
        session = self.session_store.get_session(safe_id)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Interview session not found.",
            )
        if session.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this interview session.",
            )
        return session

    def list_user_sessions(
        self,
        user_id: str,
        limit: int = 50,
        mock_interview_id: Optional[str] = None,
    ) -> List[SessionSummaryItem]:
        sessions = self.session_store.list_sessions_for_user(user_id, limit=limit)
        if mock_interview_id:
            sessions = [s for s in sessions if s.mock_interview_id == mock_interview_id]
        return [
            SessionSummaryItem(
                session_id=s.session_id,
                mock_interview_id=s.mock_interview_id,
                job_role=s.job_role,
                interview_type=s.interview_type,
                status=s.status,
                main_questions_asked=s.main_questions_asked,
                max_main_questions=s.max_main_questions,
                resume_aware=s.resume_profile is not None,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
            for s in sessions
        ]

    def _safe_retrieve(self, query: str, top_k: Optional[int] = None) -> List[RetrievedQuestion]:
        try:
            matches, _ = self.rag_service.retrieve(query, top_k=top_k)
            return matches
        except Exception as exc:
            logger.warning("RAG retrieval unavailable during interview turn: %s", exc)
            return []

    def _format_history(self, session: InterviewSessionState) -> str:
        if not session.conversation_history:
            return "(No prior turns)"
        lines = []
        for msg in session.conversation_history[-16:]:
            label = "INTERVIEWER" if msg.role == "interviewer" else "CANDIDATE"
            lines.append(f"{label} [{msg.kind} | topic={msg.topic}]: {msg.content}")
        return "\n".join(lines)

    def start_session(
        self,
        request: InterviewStartRequest,
        user_id: str,
        resume_profile: Optional[ResumeProfile] = None,
    ) -> InterviewStartResponse:
        session_id = f"sess_{uuid.uuid4().hex[:16]}"
        max_main = request.max_main_questions or self.settings.max_main_questions
        initial_diff = _initial_difficulty(request.experience_years)
        topics_queue = _build_topics_queue(
            request.tech_stack, request.job_role, request.interview_type, max_main
        )
        first_topic = topics_queue[0]

        if resume_profile is not None:
            rag_query = build_resume_rag_query(
                resume_profile,
                job_role=request.job_role,
                tech_stack=request.tech_stack,
                focus_topic=first_topic,
            )
            resume_context_text = format_resume_context(resume_profile)
            resume_section = (
                f"\nCandidate Resume Context (structured facts ONLY — do NOT invent unstated details):\n"
                f"{resume_context_text}\n"
            )
        else:
            rag_query = (
                f"{request.job_role} {request.tech_stack} {request.job_description} {first_topic}"
            )
            resume_section = ""

        retrieved = self._safe_retrieve(rag_query, top_k=self.settings.rag_top_k)
        rag_context = RAGService.format_context_for_prompt(retrieved)

        prompt = f"""Start a new {request.interview_type} mock interview.

Job Role: {request.job_role}
Experience: {request.experience_years} years
Tech Stack: {request.tech_stack}
Job Description: {request.job_description}
Planned Topics: {", ".join(topics_queue)}
Opening Topic: {first_topic}
Target Initial Difficulty: {initial_diff}
{resume_section}
Retrieved Reference Knowledge (use to ground your opening question, do not quote verbatim unless natural):
{rag_context}

Return JSON with:
- action: MUST be "next_question"
- question: ONE opening interview question targeting "{first_topic}" at "{initial_diff}" difficulty. If a resume is provided, you may ground it naturally in a relevant resume skill or keep it a core fundamental (save project deep-dives for a balanced mix across turns). Do NOT include greeting fluff inside the question field.
- topic: "{first_topic}"
- difficulty: "{initial_diff}"
- reason_summary: A brief 1–2 sentence welcoming introduction for the candidate before the first question (friendly, natural, concise).
- next_topic: optional second topic name."""

        decision = self.gemini_service.generate_json(
            system_instruction=INTERVIEWER_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_model=GeminiTurnDecision,
            temperature=0.5,
        )

        intro_text = decision.reason_summary.strip() or (
            f"Welcome! I'll be conducting your {request.interview_type} mock interview for the "
            f"{request.job_role} role. We'll cover {max_main} core topics one question at a time, "
            f"with occasional follow-ups. Let's get started!"
        )
        first_question = decision.question.strip()
        if not first_question:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI interviewer failed to generate an opening question.",
            )

        topic = decision.topic.strip() or first_topic
        ref_concepts = [
            concept
            for ref in retrieved
            for concept in ref.key_concepts
        ][:8]

        session = InterviewSessionState(
            session_id=session_id,
            user_id=user_id,
            mock_interview_id=request.mock_interview_id,
            resume_id=resume_profile.resume_id if resume_profile else None,
            resume_profile=resume_profile,
            job_role=request.job_role,
            job_description=request.job_description,
            experience_years=request.experience_years,
            tech_stack=request.tech_stack,
            interview_type=request.interview_type,
            max_main_questions=max_main,
            max_follow_ups_per_question=self.settings.max_follow_ups_per_question,
            status="in_progress",
            introduction=intro_text,
            current_topic=topic,
            current_question=first_question,
            current_difficulty=decision.difficulty,
            current_is_follow_up=False,
            main_questions_asked=1,
            follow_up_count_current=0,
            topics_queue=topics_queue,
            completed_topics=[],
            previous_questions=[first_question],
            turns=[
                TurnRecord(
                    turn_index=0,
                    question_number=1,
                    is_follow_up=False,
                    topic=topic,
                    difficulty=decision.difficulty,
                    question=first_question,
                    reason_summary=intro_text,
                    reference_concepts=ref_concepts,
                )
            ],
            conversation_history=[
                ConversationMessage(
                    role="interviewer",
                    content=intro_text,
                    topic=topic,
                    kind="intro",
                ),
                ConversationMessage(
                    role="interviewer",
                    content=first_question,
                    topic=topic,
                    kind="main_question",
                    difficulty=decision.difficulty,
                ),
            ],
            retrieved_references=retrieved,
        )
        self.save_session(session)

        return InterviewStartResponse(
            session_id=session.session_id,
            status=session.status,
            introduction=session.introduction,
            current_question=session.current_question,
            current_topic=session.current_topic,
            current_difficulty=session.current_difficulty,
            main_questions_asked=session.main_questions_asked,
            max_main_questions=session.max_main_questions,
            is_follow_up=False,
            resume_aware=resume_profile is not None,
            retrieved_context=retrieved,
        )

    def _pick_next_topic(self, session: InterviewSessionState) -> Optional[str]:
        covered = {t.lower() for t in session.completed_topics}
        if session.current_topic:
            covered.add(session.current_topic.lower())
        for candidate in session.topics_queue:
            if candidate.lower() not in covered:
                return candidate
        return None

    def _enforce_state_machine(
        self,
        session: InterviewSessionState,
        decision: GeminiTurnDecision,
        suggested_next_topic: Optional[str],
    ) -> GeminiTurnDecision:
        """Hard backend guardrails ensuring follow-up limits and clean termination."""
        can_follow_up = session.follow_up_count_current < session.max_follow_ups_per_question
        can_ask_more_main = session.main_questions_asked < session.max_main_questions

        action = decision.action

        # Prevent infinite follow-up loops
        if action == "follow_up" and not can_follow_up:
            action = "next_question" if can_ask_more_main else "complete"

        # Prevent exceeding max main questions
        if action == "next_question" and not can_ask_more_main:
            action = "complete"

        # Prevent premature completion before minimum 2 main questions unless Gemini insists?
        # Keep guard simple: respect complete if at least all planned questions or forced done.
        if action == "complete" and can_ask_more_main and not suggested_next_topic:
            action = "complete"

        # Guard against repeating a previous question
        if action in {"follow_up", "next_question"}:
            q_text = decision.question.strip()
            if not q_text:
                action = "complete" if not can_ask_more_main else "next_question"
            else:
                is_duplicate = any(
                    _question_overlap_ratio(q_text, prev) >= 0.80
                    for prev in session.previous_questions
                )
                if is_duplicate and action == "follow_up":
                    action = "next_question" if can_ask_more_main else "complete"

        topic = decision.topic.strip()
        if action == "follow_up":
            topic = session.current_topic
        elif action == "next_question" and (not topic or topic.lower() == session.current_topic.lower()):
            topic = suggested_next_topic or f"{session.job_role} deep dive"

        return GeminiTurnDecision(
            action=action,
            question=decision.question.strip(),
            topic=topic or session.current_topic,
            difficulty=decision.difficulty,
            reason_summary=decision.reason_summary.strip() or "Proceeding to the next step of the interview.",
            next_topic=suggested_next_topic if action != "complete" else None,
        )

    def process_turn(
        self, session_id: str, answer: str, user_id: str
    ) -> InterviewTurnResponse:
        session = self.load_session(session_id, user_id)

        if session.status == "completed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This interview session is already completed.",
            )

        # Record the candidate's answer onto the current turn & history
        if session.turns:
            session.turns[-1].answer = answer
        session.conversation_history.append(
            ConversationMessage(
                role="candidate",
                content=answer,
                topic=session.current_topic,
                kind="answer",
            )
        )

        can_follow_up = session.follow_up_count_current < session.max_follow_ups_per_question
        can_ask_more_main = session.main_questions_asked < session.max_main_questions
        suggested_next_topic = self._pick_next_topic(session)

        # Retrieve RAG references grounded in the current topic + candidate's answer (+ resume skills/projects)
        if session.resume_profile is not None:
            resume_rag = build_resume_rag_query(
                session.resume_profile,
                job_role=session.job_role,
                focus_topic=suggested_next_topic or session.current_topic,
            )
            rag_query = f"{session.current_topic} {session.current_question} {answer[:250]} {resume_rag}"[:1000]
            resume_section = (
                f"\nCandidate Resume Context (do NOT invent project features not listed; aim for a balanced mix of core fundamentals and resume/project questions):\n"
                f"{format_resume_context(session.resume_profile)}\n"
            )
        else:
            rag_query = f"{session.job_role} {session.current_topic} {session.current_question} {answer[:300]}"
            resume_section = ""

        retrieved = self._safe_retrieve(rag_query, top_k=self.settings.rag_top_k)
        rag_context = RAGService.format_context_for_prompt(retrieved)

        allowed_actions: List[str] = []
        if can_follow_up:
            allowed_actions.append("follow_up")
        if can_ask_more_main:
            allowed_actions.append("next_question")
        if not can_follow_up and not can_ask_more_main:
            allowed_actions = ["complete"]
        else:
            allowed_actions.append("complete")

        history_text = self._format_history(session)
        prev_qs_text = "\n".join(f"- {q}" for q in session.previous_questions)

        prompt = f"""Analyze the candidate's latest answer and decide the next interview action.

Interview Metadata:
- Job Role: {session.job_role}
- Experience: {session.experience_years} years
- Tech Stack: {session.tech_stack}
- Interview Type: {session.interview_type}
- Main Questions Asked So Far: {session.main_questions_asked} / {session.max_main_questions}
- Follow-ups Asked on Current Question: {session.follow_up_count_current} / {session.max_follow_ups_per_question}
- Current Topic: {session.current_topic}
- Current Difficulty: {session.current_difficulty}
- Suggested Next Topic: {suggested_next_topic or "None (all planned topics covered)"}
- Allowed Actions: {", ".join(allowed_actions)}

Previously Asked Questions (DO NOT REPEAT):
{prev_qs_text}

Conversation History:
{history_text}
{resume_section}
Retrieved Reference Knowledge:
{rag_context}

Decision Rules:
1. Choose "follow_up" (ONLY if allowed) if the candidate's answer missed a key concept, gave an unclear trade-off, or could go deeper on the SAME topic or project mentioned in the resume.
2. Choose "next_question" (ONLY if allowed) if the answer was adequate or follow-up limit is reached. Keep a balanced mix of core technical fundamentals and resume/project questions (never ask every question solely from the resume). Adjust difficulty up if strong, down if struggling.
3. Choose "complete" when all main questions and allowed follow-ups are finished, writing a warm closing message in the "question" field.

Return JSON with: action, question, topic, difficulty, reason_summary, next_topic."""

        # If state machine already forces completion (no follow-up and no more main questions),
        # ask Gemini only for a closing message or still validate decision as complete.
        raw_decision = self.gemini_service.generate_json(
            system_instruction=INTERVIEWER_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_model=GeminiTurnDecision,
            temperature=0.4,
        )

        # Retry once if Gemini generates a near-duplicate question on an active turn
        if raw_decision.action in {"follow_up", "next_question"} and raw_decision.question.strip():
            is_dup = any(
                _question_overlap_ratio(raw_decision.question.strip(), prev) >= 0.80
                for prev in session.previous_questions
            )
            if is_dup:
                logger.info("Duplicate question detected; retrying Gemini once for a fresh question.")
                retry_prompt = (
                    f"{prompt}\n\nIMPORTANT: Your previous draft question duplicated an earlier question. "
                    f"Generate a completely different, non-overlapping question on '{suggested_next_topic or session.current_topic}'."
                )
                raw_decision = self.gemini_service.generate_json(
                    system_instruction=INTERVIEWER_SYSTEM_INSTRUCTION,
                    prompt=retry_prompt,
                    response_model=GeminiTurnDecision,
                    temperature=0.6,
                )

        decision = self._enforce_state_machine(session, raw_decision, suggested_next_topic)

        if decision.action == "complete":
            closing = decision.question or (
                f"Thank you for completing this {session.job_role} mock interview! "
                "Your responses are ready for detailed rubric evaluation."
            )
            if session.current_topic and session.current_topic not in session.completed_topics:
                session.completed_topics.append(session.current_topic)
            session.status = "completed"
            session.closing_message = closing
            session.conversation_history.append(
                ConversationMessage(
                    role="interviewer",
                    content=closing,
                    topic=session.current_topic,
                    kind="closing",
                    reason_summary=decision.reason_summary,
                )
            )
            self.save_session(session)
            return InterviewTurnResponse(
                session_id=session.session_id,
                status="completed",
                action="complete",
                question=closing,
                topic=decision.topic,
                difficulty=decision.difficulty,
                reason_summary=decision.reason_summary,
                next_topic=None,
                is_follow_up=False,
                follow_up_count_current=session.follow_up_count_current,
                main_questions_asked=session.main_questions_asked,
                max_main_questions=session.max_main_questions,
                retrieved_context=retrieved,
            )

        is_follow_up = decision.action == "follow_up"
        if is_follow_up:
            session.follow_up_count_current += 1
        else:
            if session.current_topic and session.current_topic not in session.completed_topics:
                session.completed_topics.append(session.current_topic)
            session.main_questions_asked += 1
            session.follow_up_count_current = 0

        session.current_topic = decision.topic
        session.current_question = decision.question
        session.current_difficulty = decision.difficulty
        session.current_is_follow_up = is_follow_up
        session.previous_questions.append(decision.question)
        session.retrieved_references = retrieved

        ref_concepts = [c for ref in retrieved for c in ref.key_concepts][:8]
        session.turns.append(
            TurnRecord(
                turn_index=len(session.turns),
                question_number=session.main_questions_asked,
                is_follow_up=is_follow_up,
                topic=decision.topic,
                difficulty=decision.difficulty,
                question=decision.question,
                reason_summary=decision.reason_summary,
                reference_concepts=ref_concepts,
            )
        )
        session.conversation_history.append(
            ConversationMessage(
                role="interviewer",
                content=decision.question,
                topic=decision.topic,
                kind="follow_up" if is_follow_up else "main_question",
                difficulty=decision.difficulty,
                reason_summary=decision.reason_summary,
            )
        )
        self.save_session(session)

        return InterviewTurnResponse(
            session_id=session.session_id,
            status=session.status,
            action=decision.action,
            question=decision.question,
            topic=decision.topic,
            difficulty=decision.difficulty,
            reason_summary=decision.reason_summary,
            next_topic=decision.next_topic,
            is_follow_up=is_follow_up,
            follow_up_count_current=session.follow_up_count_current,
            main_questions_asked=session.main_questions_asked,
            max_main_questions=session.max_main_questions,
            retrieved_context=retrieved,
        )

    def complete_session(
        self, session_id: str, user_id: str
    ) -> InterviewCompleteResponse:
        session = self.load_session(session_id, user_id)
        if session.current_topic and session.current_topic not in session.completed_topics:
            session.completed_topics.append(session.current_topic)

        closing = session.closing_message or (
            f"Thank you for practicing for the {session.job_role} role. "
            "Your interview session is now complete — review your rubric feedback below."
        )
        if session.status != "completed":
            session.status = "completed"
            session.closing_message = closing
            session.conversation_history.append(
                ConversationMessage(
                    role="interviewer",
                    content=closing,
                    topic=session.current_topic,
                    kind="closing",
                )
            )
            self.save_session(session)

        total_answers = sum(1 for t in session.turns if t.answer and t.answer.strip())
        return InterviewCompleteResponse(
            session_id=session.session_id,
            status=session.status,
            closing_message=closing,
            total_questions_asked=len(session.turns),
            total_answers_submitted=total_answers,
            topics_covered=session.completed_topics,
        )
