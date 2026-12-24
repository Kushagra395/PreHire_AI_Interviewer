import json

import pytest

from app.schemas import GeminiEvaluationPayload
from app.services.gemini_service import GeminiService, GeminiServiceError, extract_json_object


def test_extract_json_preserves_inner_json_words():
    raw = '```json\n{"ideal_answer": "Call response.json() in fetch.", "score": 8}\n```'
    extracted = extract_json_object(raw)
    parsed = json.loads(extracted)
    assert parsed["ideal_answer"] == "Call response.json() in fetch."
    assert parsed["score"] == 8


def test_extract_json_rejects_empty_or_non_json():
    with pytest.raises(GeminiServiceError):
        extract_json_object("")
    with pytest.raises(GeminiServiceError):
        extract_json_object("No structured content here at all.")


def test_evaluate_endpoint_computes_deterministic_overall_and_includes_rag(test_client, services):
    client, _ = test_client
    services["gemini"].queue_response(
        {
            "technical_correctness": 9,
            "conceptual_understanding": 8,
            "depth": 7,
            "clarity": 8,
            "communication": 9,
            "strengths": ["Clear distinction between CPU and I/O workloads"],
            "improvements": ["Mention CPython specificity"],
            "ideal_answer": "The GIL prevents parallel bytecode execution in CPython threads.",
            "reasoning_summary": "Accurate and well-structured explanation with minor room for depth.",
        }
    )

    resp = client.post(
        "/api/evaluation/evaluate",
        json={
            "question": "How does Python's GIL affect CPU-bound vs I/O-bound workloads?",
            "user_answer": "Threads release the GIL during I/O waits, while CPU tasks need multiprocessing.",
            "job_role": "Backend Engineer",
            "tech_stack": "Python",
            "experience_years": 2,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["overall_score"] == round((9 + 8 + 7 + 8 + 9) / 5.0, 1)
    assert len(body["retrieved_context"]) > 0
    assert body["retrieved_context"][0]["topic"] == "Python"
    assert "Few-Shot" in services["gemini"].generate_calls[0]["prompt"] or "Example 1" in services["gemini"].generate_calls[0]["prompt"]
    assert "webcam" not in body["reasoning_summary"].lower()


def test_evaluate_rejects_invalid_gemini_payload(test_client, services):
    client, _ = test_client
    services["gemini"].queue_response(GeminiServiceError("Malformed JSON after retries"))
    resp = client.post(
        "/api/evaluation/evaluate",
        json={
            "question": "Explain React hooks.",
            "user_answer": "Hooks let function components manage state and side effects.",
        },
    )
    assert resp.status_code == 502


def test_evaluation_schema_bounds():
    with pytest.raises(Exception):
        GeminiEvaluationPayload(
            technical_correctness=15,  # Out of 1-10 range!
            conceptual_understanding=8,
            depth=7,
            clarity=8,
            communication=8,
            strengths=[],
            improvements=[],
            ideal_answer="x",
            reasoning_summary="y",
        )


def test_gemini_service_retries_on_malformed_json(temp_settings):
    class MockModels:
        def __init__(self):
            self.calls = 0

        def generate_content(self, model, contents, config):
            self.calls += 1
            if self.calls == 1:
                return type("Resp", (), {"text": "oops not json"})()
            return type(
                "Resp",
                (),
                {
                    "text": json.dumps(
                        {
                            "technical_correctness": 7,
                            "conceptual_understanding": 7,
                            "depth": 6,
                            "clarity": 8,
                            "communication": 8,
                            "strengths": ["Clear"],
                            "improvements": ["Add edge cases"],
                            "ideal_answer": "Ideal.",
                            "reasoning_summary": "Solid.",
                        }
                    )
                },
            )()

    service = GeminiService(temp_settings)
    fake_models = MockModels()
    service._client = type("Client", (), {"models": fake_models})()  # type: ignore[assignment]

    result = service.generate_json(
        system_instruction="sys",
        prompt="test",
        response_model=GeminiEvaluationPayload,
    )
    assert fake_models.calls == 2
    assert result.clarity == 8
