import json
import logging
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.config import Settings
from app.schemas import QuestionBankItem, RetrievedQuestion
from app.services.embedding_service import EmbeddingService

logger = logging.getLogger(__name__)


def cosine_similarity_scores(query_vector: np.ndarray, doc_matrix: np.ndarray) -> np.ndarray:
    """Compute exact vectorized cosine similarity between a query vector and document matrix."""
    q = np.asarray(query_vector, dtype=np.float64).reshape(-1)
    m = np.asarray(doc_matrix, dtype=np.float64)

    if m.ndim != 2 or m.shape[0] == 0:
        return np.asarray([], dtype=np.float64)
    if m.shape[1] != q.shape[0]:
        raise ValueError(
            f"Embedding dimension mismatch: query has {q.shape[0]}, corpus has {m.shape[1]}."
        )

    q_norm = np.linalg.norm(q)
    if q_norm == 0.0:
        return np.zeros(m.shape[0], dtype=np.float64)

    doc_norms = np.linalg.norm(m, axis=1)
    denom = doc_norms * q_norm

    scores = np.zeros(m.shape[0], dtype=np.float64)
    valid = denom > 0.0
    scores[valid] = (m[valid] @ q) / denom[valid]
    return np.clip(scores, -1.0, 1.0)


class RAGService:
    """Real dense-embedding retrieval service over the curated PreHire question bank."""

    def __init__(self, settings: Settings, embedding_service: EmbeddingService):
        self.settings = settings
        self.embedding_service = embedding_service
        self._items: List[QuestionBankItem] = []
        self._items_by_id: Dict[str, QuestionBankItem] = {}

    def load_question_bank(self, *, force_reload: bool = False) -> List[QuestionBankItem]:
        if self._items and not force_reload:
            return self._items

        path = self.settings.question_bank_path
        if not path.exists():
            logger.warning("Question bank not found at %s", path)
            return []

        raw = json.loads(path.read_text(encoding="utf-8"))
        items = [QuestionBankItem.model_validate(entry) for entry in raw]
        self._items = items
        self._items_by_id = {item.id: item for item in items}
        return items

    @property
    def question_count(self) -> int:
        return len(self.load_question_bank())

    @property
    def is_ready(self) -> bool:
        items = self.load_question_bank()
        if not items:
            return False
        return self.embedding_service.is_cached_in_memory or self.embedding_service.has_valid_disk_cache(items)

    def available_topics(self) -> List[str]:
        return sorted({item.topic for item in self.load_question_bank()})

    def retrieve(
        self,
        query: str,
        *,
        top_k: Optional[int] = None,
        topic: Optional[str] = None,
        min_similarity: float = -1.0,
    ) -> Tuple[List[RetrievedQuestion], bool]:
        """Return (top_k RetrievedQuestion items, cache_used)."""
        items = self.load_question_bank()
        if not items:
            return [], False

        k = max(1, top_k or self.settings.rag_top_k)
        matrix, item_ids, cache_used = self.embedding_service.ensure_corpus_embeddings(items)
        query_vec = self.embedding_service.embed_query(query)
        scores = cosine_similarity_scores(query_vec, matrix)

        ranked_indices = np.argsort(scores)[::-1]
        topic_filter = topic.strip().lower() if topic and topic.strip() else None

        matches: List[RetrievedQuestion] = []
        for idx in ranked_indices:
            score = float(scores[idx])
            if score < min_similarity:
                continue
            item = self._items_by_id.get(item_ids[idx])
            if item is None:
                continue
            if topic_filter and item.topic.lower() != topic_filter:
                continue
            matches.append(
                RetrievedQuestion(
                    id=item.id,
                    topic=item.topic,
                    subtopic=item.subtopic,
                    difficulty=item.difficulty,
                    question=item.question,
                    reference_answer=item.reference_answer,
                    key_concepts=item.key_concepts,
                    evaluation_rubric=item.evaluation_rubric,
                    similarity_score=round(score, 4),
                )
            )
            if len(matches) >= k:
                break

        return matches, cache_used

    @staticmethod
    def format_context_for_prompt(matches: List[RetrievedQuestion]) -> str:
        """Render retrieved question-bank items into structured grounding context for prompts."""
        if not matches:
            return "No retrieved reference items available."

        lines: List[str] = []
        for i, m in enumerate(matches, start=1):
            concepts = ", ".join(m.key_concepts)
            lines.append(
                f"[Ref {i} | id={m.id} | sim={m.similarity_score:.3f} | "
                f"{m.topic}/{m.subtopic} ({m.difficulty})]\n"
                f"Reference Question: {m.question}\n"
                f"Key Concepts: {concepts}\n"
                f"Reference Answer Summary: {m.reference_answer}\n"
                f"Rubric: {m.evaluation_rubric}"
            )
        return "\n\n".join(lines)
