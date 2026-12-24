from app.schemas import AuthenticatedUser, GeminiTurnDecision


def _start_payload():
    return {
        "job_role": "AI Engineer",
        "job_description": "Build RAG systems, LLM evaluators, and FastAPI services.",
        "experience_years": 2,
        "tech_stack": "Python, RAG, React",
        "interview_type": "technical",
        "max_main_questions": 2,
    }


def test_multi_turn_state_machine_and_follow_up_limit(test_client, services):
    client, _ = test_client
    gemini = services["gemini"]

    # 1. Start interview
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="How does Python's GIL impact multithreading?",
            topic="Python",
            difficulty="medium",
            reason_summary="Welcome! Let's begin with Python fundamentals.",
            next_topic="RAG",
        )
    )
    start_resp = client.post("/api/interviews/start", json=_start_payload())
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    sid = start_data["session_id"]
    assert start_data["main_questions_asked"] == 1
    assert start_data["is_follow_up"] is False
    assert len(start_data["retrieved_context"]) > 0

    # 2. First answer triggers 1 allowed follow-up
    gemini.queue_response(
        GeminiTurnDecision(
            action="follow_up",
            question="How would you work around the GIL for CPU-bound matrix math?",
            topic="Python",
            difficulty="medium",
            reason_summary="Answer omitted concrete alternatives.",
        )
    )
    t1 = client.post("/api/interviews/turn", json={"session_id": sid, "answer": "It locks threads."})
    assert t1.status_code == 200
    d1 = t1.json()
    assert d1["action"] == "follow_up"
    assert d1["is_follow_up"] is True
    assert d1["follow_up_count_current"] == 1
    assert d1["main_questions_asked"] == 1

    # 3. Gemini tries a SECOND follow-up — backend guard MUST override to next_question!
    gemini.queue_response(
        GeminiTurnDecision(
            action="follow_up",
            question="Why does cosine similarity ignore vector magnitude?",
            topic="Python",
            difficulty="medium",
            reason_summary="Attempted extra follow-up.",
        )
    )
    t2 = client.post(
        "/api/interviews/turn",
        json={"session_id": sid, "answer": "Use multiprocessing or NumPy."},
    )
    assert t2.status_code == 200
    d2 = t2.json()
    assert d2["action"] == "next_question"
    assert d2["is_follow_up"] is False
    assert d2["follow_up_count_current"] == 0
    assert d2["main_questions_asked"] == 2
    assert d2["topic"] == "RAG"

    # 4. Finish follow-up on Q2, then verify max_main_questions forces complete
    gemini.queue_response(
        GeminiTurnDecision(
            action="follow_up",
            question="How do you cache corpus embeddings so they aren't recomputed?",
            topic="RAG",
            difficulty="medium",
            reason_summary="Check persistence knowledge.",
        )
    )
    t3 = client.post(
        "/api/interviews/turn",
        json={"session_id": sid, "answer": "Cosine similarity measures the angle."},
    )
    assert t3.status_code == 200
    assert t3.json()["action"] == "follow_up"

    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",  # Should be forced to complete!
            question="Thanks for completing the interview!",
            topic="RAG",
            difficulty="medium",
            reason_summary="Reached max questions and follow-up limit.",
        )
    )
    t4 = client.post(
        "/api/interviews/turn",
        json={"session_id": sid, "answer": "Fingerprint corpus and save vectors to disk."},
    )
    assert t4.status_code == 200
    d4 = t4.json()
    assert d4["action"] == "complete"
    assert d4["status"] == "completed"

    # 5. Subsequent turn on completed session is rejected with 409
    t5 = client.post("/api/interviews/turn", json={"session_id": sid, "answer": "More text"})
    assert t5.status_code == 409


def test_conversation_isolation_and_user_authorization(test_client, services):
    client, user_holder = test_client
    gemini = services["gemini"]

    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Alice Question 1: Explain SQL joins.",
            topic="SQL",
            difficulty="easy",
            reason_summary="Hello Alice.",
        )
    )
    alice_resp = client.post("/api/interviews/start", json=_start_payload())
    alice_sid = alice_resp.json()["session_id"]

    # Switch active user to Bob
    user_holder["user"] = AuthenticatedUser(user_id="user_bob", email="bob@example.com")

    # Bob CANNOT read, continue, or complete Alice's session
    assert client.get(f"/api/interviews/{alice_sid}").status_code == 403
    assert client.post("/api/interviews/turn", json={"session_id": alice_sid, "answer": "hi"}).status_code == 403
    assert client.post("/api/interviews/complete", json={"session_id": alice_sid}).status_code == 403

    # Bob starts his own session — Alice's prompt text must NOT leak into Bob's history
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Bob Question 1: Explain React hooks.",
            topic="React",
            difficulty="medium",
            reason_summary="Hello Bob.",
        )
    )
    bob_resp = client.post("/api/interviews/start", json=_start_payload())
    bob_sid = bob_resp.json()["session_id"]
    assert bob_sid != alice_sid

    bob_session = client.get(f"/api/interviews/{bob_sid}").json()
    joined_history = " ".join(m["content"] for m in bob_session["conversation_history"])
    assert "Alice Question 1" not in joined_history
    assert "Bob Question 1" in joined_history


def test_explicit_complete_endpoint(test_client, services):
    client, _ = test_client
    services["gemini"].queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Explain closure in JavaScript.",
            topic="JavaScript",
            difficulty="easy",
            reason_summary="Welcome!",
        )
    )
    sid = client.post("/api/interviews/start", json=_start_payload()).json()["session_id"]
    done = client.post("/api/interviews/complete", json={"session_id": sid})
    assert done.status_code == 200
    body = done.json()
    assert body["status"] == "completed"
    assert body["total_questions_asked"] == 1
    assert body["total_answers_submitted"] == 0


def test_duplicate_question_triggers_single_retry(test_client, services):
    client, _ = test_client
    gemini = services["gemini"]
    q1 = "How does Python manage memory with reference counting?"
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question=q1,
            topic="Python",
            difficulty="easy",
            reason_summary="Welcome!",
        )
    )
    sid = client.post("/api/interviews/start", json=_start_payload()).json()["session_id"]

    # First draft repeats Q1 verbatim; retry returns a fresh RAG question
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question=q1,
            topic="Python",
            difficulty="easy",
            reason_summary="Duplicate draft.",
        )
    )
    gemini.queue_response(
        GeminiTurnDecision(
            action="next_question",
            question="Walk through the offline indexing vs online query phases of RAG.",
            topic="RAG",
            difficulty="medium",
            reason_summary="Moving to RAG.",
        )
    )
    t1 = client.post("/api/interviews/turn", json={"session_id": sid, "answer": "Reference counting frees objects when zero."})
    assert t1.status_code == 200
    body = t1.json()
    assert body["action"] == "next_question"
    assert body["question"] != q1
    assert "RAG" in body["question"]
    assert body["main_questions_asked"] == 2
