import numpy as np
import pytest

from app.services.embedding_service import EmbeddingService, preprocess_text
from app.services.rag_service import RAGService, cosine_similarity_scores


def test_cosine_similarity_math_and_edge_cases():
    docs = np.array(
        [
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [-1.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],  # Zero-norm vector guard
        ]
    )
    query = np.array([2.0, 0.0, 0.0])  # Scaled to verify magnitude invariance
    scores = cosine_similarity_scores(query, docs)
    assert np.isclose(scores[0], 1.0)
    assert np.isclose(scores[1], 0.0)
    assert np.isclose(scores[2], -1.0)
    assert scores[3] == 0.0

    zero_scores = cosine_similarity_scores(np.zeros(3), docs)
    assert np.all(zero_scores == 0.0)

    with pytest.raises(ValueError, match="dimension mismatch"):
        cosine_similarity_scores(np.array([1.0, 2.0]), docs)


def test_preprocess_text_normalizes():
    assert preprocess_text("  What is   useMemo() in React?! ") == "what is usememo in react"


def test_rag_semantic_retrieval_and_top_k(services):
    rag: RAGService = services["rag"]
    matches, cache_used = rag.retrieve("React useMemo useCallback hooks memoization", top_k=4)
    assert cache_used is False  # First call computes & persists embeddings
    assert len(matches) == 4
    assert matches[0].topic == "React"
    assert matches[0].similarity_score >= matches[1].similarity_score >= matches[2].similarity_score

    # Second query MUST hit the cache (no re-embedding of corpus!)
    gemini = services["gemini"]
    corpus_calls_before = len(gemini.embed_calls)
    sql_matches, cache_used_2 = rag.retrieve("SQL window functions WHERE vs HAVING join index", top_k=3)
    assert cache_used_2 is True
    assert len(sql_matches) == 3
    assert sql_matches[0].topic == "SQL"
    # Only 1 embed call made (for the query itself, NOT the 128-doc corpus)
    assert len(gemini.embed_calls) == corpus_calls_before + 1
    assert len(gemini.embed_calls[-1]) == 1


def test_rag_embedding_cache_persists_across_instances(temp_settings, fake_gemini):
    emb1 = EmbeddingService(temp_settings, fake_gemini)  # type: ignore[arg-type]
    rag1 = RAGService(temp_settings, emb1)
    _, used1 = rag1.retrieve("Python GIL CPython generator", top_k=2)
    assert used1 is False
    assert temp_settings.embeddings_cache_path.exists()
    assert temp_settings.embeddings_meta_path.exists()

    # Simulate process restart with fresh service instances
    emb2 = EmbeddingService(temp_settings, fake_gemini)  # type: ignore[arg-type]
    rag2 = RAGService(temp_settings, emb2)
    calls_before = len(fake_gemini.embed_calls)
    matches, used2 = rag2.retrieve("cosine similarity embedding retrieval chunk RAG", top_k=2)
    assert used2 is True
    assert matches[0].topic == "RAG"
    # Only the query was embedded; corpus loaded from disk .npz!
    assert len(fake_gemini.embed_calls) == calls_before + 1
    assert len(fake_gemini.embed_calls[-1]) == 1


def test_rag_search_endpoint(test_client):
    client, _ = test_client
    resp = client.post(
        "/api/evaluation/rag-search",
        json={"query": "TCP vs UDP handshake TLS HTTP", "top_k": 3},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["matches"]) == 3
    assert body["matches"][0]["topic"] == "Computer Networks"
