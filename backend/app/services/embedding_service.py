import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.config import Settings
from app.schemas import QuestionBankItem
from app.services.gemini_service import GeminiService, GeminiServiceError

logger = logging.getLogger(__name__)


def preprocess_text(text: str) -> str:
    """Normalize text consistently before embedding generation or query encoding."""
    cleaned = text.lower().strip()
    cleaned = re.sub(r"[^\w\s+#./-]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def build_document_text(item: QuestionBankItem) -> str:
    """Create rich retrieval text combining topic, question, key concepts, and reference answer."""
    concepts = ", ".join(item.key_concepts)
    raw = (
        f"Topic: {item.topic}. Subtopic: {item.subtopic}. Difficulty: {item.difficulty}. "
        f"Question: {item.question} Key concepts: {concepts}. Reference: {item.reference_answer}"
    )
    return preprocess_text(raw)


def compute_corpus_fingerprint(items: List[QuestionBankItem], model_name: str) -> str:
    """Compute a deterministic SHA-256 fingerprint of the bank contents and embedding model."""
    hasher = hashlib.sha256()
    hasher.update(model_name.encode("utf-8"))
    for item in items:
        payload = json.dumps(item.model_dump(), sort_keys=True, ensure_ascii=True)
        hasher.update(payload.encode("utf-8"))
    return hasher.hexdigest()


class EmbeddingService:
    """Manages persistent caching of real dense embeddings for the curated question bank."""

    def __init__(self, settings: Settings, gemini_service: GeminiService):
        self.settings = settings
        self.gemini_service = gemini_service
        self._matrix: Optional[np.ndarray] = None
        self._item_ids: List[str] = []
        self._fingerprint: Optional[str] = None
        self._model_name: Optional[str] = None

    @property
    def is_cached_in_memory(self) -> bool:
        return self._matrix is not None and len(self._item_ids) > 0

    @property
    def cache_count(self) -> int:
        if self._matrix is not None:
            return int(self._matrix.shape[0])
        if self.settings.embeddings_meta_path.exists():
            try:
                meta = json.loads(self.settings.embeddings_meta_path.read_text(encoding="utf-8"))
                return int(meta.get("count", 0))
            except Exception:
                return 0
        return 0

    @property
    def embedding_dim(self) -> int:
        if self._matrix is not None and self._matrix.ndim == 2:
            return int(self._matrix.shape[1])
        return 0

    def has_valid_disk_cache(self, items: List[QuestionBankItem]) -> bool:
        cache_path = self.settings.embeddings_cache_path
        meta_path = self.settings.embeddings_meta_path
        if not cache_path.exists() or not meta_path.exists():
            return False
        expected_fp = compute_corpus_fingerprint(items, self.settings.gemini_embedding_model)
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return (
                meta.get("fingerprint") == expected_fp
                and meta.get("model") == self.settings.gemini_embedding_model
                and int(meta.get("count", -1)) == len(items)
            )
        except Exception:
            return False

    def _load_from_disk(self, items: List[QuestionBankItem]) -> bool:
        if not self.has_valid_disk_cache(items):
            return False
        try:
            data = np.load(self.settings.embeddings_cache_path, allow_pickle=False)
            matrix = data["embeddings"].astype(np.float32)
            meta = json.loads(self.settings.embeddings_meta_path.read_text(encoding="utf-8"))
            item_ids = meta.get("item_ids", [])
            if matrix.ndim != 2 or matrix.shape[0] != len(items) or len(item_ids) != len(items):
                return False
            self._matrix = matrix
            self._item_ids = item_ids
            self._fingerprint = meta["fingerprint"]
            self._model_name = meta["model"]
            logger.info(
                "Loaded %d cached embeddings (dim=%d, model=%s) from disk.",
                matrix.shape[0],
                matrix.shape[1],
                self._model_name,
            )
            return True
        except Exception as exc:
            logger.warning("Failed to load embeddings cache from disk: %s", exc)
            return False

    def _save_to_disk(
        self,
        matrix: np.ndarray,
        item_ids: List[str],
        fingerprint: str,
        model_name: str,
    ) -> None:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(self.settings.embeddings_cache_path, embeddings=matrix.astype(np.float32))
        meta = {
            "model": model_name,
            "fingerprint": fingerprint,
            "count": int(matrix.shape[0]),
            "dimension": int(matrix.shape[1]) if matrix.ndim == 2 else 0,
            "item_ids": item_ids,
        }
        self.settings.embeddings_meta_path.write_text(
            json.dumps(meta, indent=2), encoding="utf-8"
        )

    def ensure_corpus_embeddings(
        self, items: List[QuestionBankItem], *, force_rebuild: bool = False
    ) -> Tuple[np.ndarray, List[str], bool]:
        """Return (embeddings_matrix, item_ids, cache_used). Never regenerates when cache matches."""
        if not items:
            raise ValueError("Question bank is empty; cannot build embeddings.")

        expected_fp = compute_corpus_fingerprint(items, self.settings.gemini_embedding_model)
        if (
            not force_rebuild
            and self._matrix is not None
            and self._fingerprint == expected_fp
            and self._model_name == self.settings.gemini_embedding_model
        ):
            return self._matrix, self._item_ids, True

        if not force_rebuild and self._load_from_disk(items):
            assert self._matrix is not None
            return self._matrix, self._item_ids, True

        if not self.gemini_service.is_configured:
            raise GeminiServiceError(
                "No valid embedding cache found and GEMINI_API_KEY is not configured."
            )

        texts = [build_document_text(item) for item in items]
        logger.info(
            "Generating embeddings for %d question bank items using %s...",
            len(texts),
            self.settings.gemini_embedding_model,
        )
        vectors = self.gemini_service.embed_texts(
            texts, task_type="RETRIEVAL_DOCUMENT"
        )
        matrix = np.asarray(vectors, dtype=np.float32)
        item_ids = [item.id for item in items]

        self._save_to_disk(
            matrix=matrix,
            item_ids=item_ids,
            fingerprint=expected_fp,
            model_name=self.settings.gemini_embedding_model,
        )
        self._matrix = matrix
        self._item_ids = item_ids
        self._fingerprint = expected_fp
        self._model_name = self.settings.gemini_embedding_model
        return matrix, item_ids, False

    def embed_query(self, query: str) -> np.ndarray:
        cleaned = preprocess_text(query)
        vectors = self.gemini_service.embed_texts([cleaned], task_type="RETRIEVAL_QUERY")
        return np.asarray(vectors[0], dtype=np.float32)
