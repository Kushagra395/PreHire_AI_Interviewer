"""Precompute and persist real Gemini embeddings for the curated question bank.

Respects Gemini Free Tier rate limits (100 embed items/min) by batching with a cooldown.
Usage:
    cd backend
    source .venv/bin/activate
    python scripts/build_embeddings.py
"""

import sys
import time
from pathlib import Path

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings  # noqa: E402
from app.services.embedding_service import (  # noqa: E402
    EmbeddingService,
    build_document_text,
    compute_corpus_fingerprint,
)
from app.services.gemini_service import GeminiService  # noqa: E402
from app.services.rag_service import RAGService  # noqa: E402


def main() -> None:
    settings = get_settings()
    if not settings.gemini_api_key.strip():
        # Optional check only: never store or print keys automatically
        print("ERROR: GEMINI_API_KEY is not set in backend/.env or environment.")
        sys.exit(1)

    gemini = GeminiService(settings)
    emb = EmbeddingService(settings, gemini)
    rag = RAGService(settings, emb)

    items = rag.load_question_bank()
    if emb.has_valid_disk_cache(items):
        print(f"Valid embedding cache already exists for {len(items)} items.")
        return

    texts = [build_document_text(item) for item in items]
    batch_size = 50
    all_vectors = []

    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        end = start + len(batch)
        print(f"Embedding items {start + 1}..{end} / {len(texts)} using {settings.gemini_embedding_model}...")
        vecs = gemini.embed_texts(batch, task_type="RETRIEVAL_DOCUMENT", batch_size=batch_size)
        all_vectors.extend(vecs)
        if end < len(texts):
            # Stay comfortably under Gemini free-tier 100 req/min embed quota
            if end % 100 == 0:
                print("Waiting 62s for free-tier per-minute embedding quota window...")
                time.sleep(62)
            else:
                time.sleep(2)

    matrix = np.asarray(all_vectors, dtype=np.float32)
    fp = compute_corpus_fingerprint(items, settings.gemini_embedding_model)
    emb._save_to_disk(
        matrix=matrix,
        item_ids=[i.id for i in items],
        fingerprint=fp,
        model_name=settings.gemini_embedding_model,
    )
    print(f"Saved {matrix.shape[0]} embeddings (dim={matrix.shape[1]}) to {settings.embeddings_cache_path}")


if __name__ == "__main__":
    main()
