import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from jwt import PyJWKClientConnectionError, PyJWKClientError

from app import auth
from app.config import Settings, get_settings
from app.main import create_app


def _generate_rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


def _clerk_settings(**overrides) -> Settings:
    return Settings(
        GEMINI_API_KEY="test-key-not-real",
        CLERK_ISSUER=overrides.get("CLERK_ISSUER", "https://example.clerk.accounts.dev"),
        CLERK_AUTHORIZED_PARTIES=overrides.get("CLERK_AUTHORIZED_PARTIES", ""),
        CORS_ORIGINS="http://localhost:5173",
    )


def _sign_jwt(private_key, kid: str, claims: dict) -> str:
    return jwt.encode(
        claims,
        private_key,
        algorithm="RS256",
        headers={"kid": kid, "typ": "JWT"},
    )


def test_health_endpoint(test_client):
    client, _ = test_client
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["question_bank_count"] == 128
    assert body["gemini_model"] == "gemini-3.5-flash-lite"


def test_protected_endpoints_reject_missing_token():
    app = create_app()
    with TestClient(app) as raw_client:
        assert raw_client.post("/api/interviews/start", json={}).status_code == 401
        assert raw_client.post("/api/interviews/turn", json={}).status_code == 401
        assert raw_client.post("/api/interviews/complete", json={}).status_code == 401
        assert raw_client.get("/api/interviews/sess_1234").status_code == 401
        assert raw_client.post("/api/evaluation/evaluate", json={}).status_code == 401
        assert raw_client.post("/api/evaluation/rag-search", json={"query": "python"}).status_code == 401


def test_protected_endpoint_rejects_malformed_token(monkeypatch):
    monkeypatch.setenv("CLERK_JWKS_URL", "https://example.clerk.accounts.dev/.well-known/jwks.json")
    get_settings.cache_clear()
    try:
        app = create_app()
        with TestClient(app) as raw_client:
            resp = raw_client.post(
                "/api/evaluation/evaluate",
                headers={"Authorization": "Bearer not-a-real-jwt"},
                json={"question": "What is React?", "user_answer": "A UI library for JavaScript."},
            )
            assert resp.status_code == 401
    finally:
        get_settings.cache_clear()


def test_verify_clerk_token_accepts_valid_rs256_jwt(monkeypatch):
    priv, pub = _generate_rsa_keypair()
    now = int(time.time())
    token = _sign_jwt(
        priv,
        kid="kid_test_1",
        claims={
            "sub": "user_clerk_123",
            "iss": "https://example.clerk.accounts.dev",
            "exp": now + 300,
            "nbf": now + 3,  # Slight future nbf covered by 10s leeway
            "iat": now,
            "azp": "http://localhost:5173",
            "email": "candidate@example.com",
        },
    )

    fake_client = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=pub)
    )
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _: fake_client)

    settings = _clerk_settings(CLERK_AUTHORIZED_PARTIES="http://localhost:5173")
    user = auth.verify_clerk_token(token, settings)
    assert user.user_id == "user_clerk_123"
    assert user.email == "candidate@example.com"


def test_verify_clerk_token_rejects_expired_wrong_sig_wrong_issuer_and_azp(monkeypatch):
    priv, pub = _generate_rsa_keypair()
    other_priv, _ = _generate_rsa_keypair()
    now = int(time.time())
    fake_client = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=pub)
    )
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _: fake_client)
    settings = _clerk_settings(CLERK_AUTHORIZED_PARTIES="http://localhost:5173")

    # 1. Expired JWT
    expired = _sign_jwt(
        priv,
        "kid_1",
        {"sub": "u1", "iss": "https://example.clerk.accounts.dev", "exp": now - 60, "azp": "http://localhost:5173"},
    )
    with pytest.raises(HTTPException) as exc:
        auth.verify_clerk_token(expired, settings)
    assert exc.value.status_code == 401
    assert "expired" in exc.value.detail.lower()

    # 2. Wrong signature
    wrong_sig = _sign_jwt(
        other_priv,
        "kid_1",
        {"sub": "u1", "iss": "https://example.clerk.accounts.dev", "exp": now + 300, "azp": "http://localhost:5173"},
    )
    with pytest.raises(HTTPException) as exc:
        auth.verify_clerk_token(wrong_sig, settings)
    assert exc.value.status_code == 401

    # 3. Wrong issuer
    wrong_iss = _sign_jwt(
        priv,
        "kid_1",
        {"sub": "u1", "iss": "https://different.clerk.accounts.dev", "exp": now + 300, "azp": "http://localhost:5173"},
    )
    with pytest.raises(HTTPException) as exc:
        auth.verify_clerk_token(wrong_iss, settings)
    assert exc.value.status_code == 401
    assert "issuer" in exc.value.detail.lower()

    # 4. Wrong authorized party (azp)
    wrong_azp = _sign_jwt(
        priv,
        "kid_1",
        {"sub": "u1", "iss": "https://example.clerk.accounts.dev", "exp": now + 300, "azp": "https://evil.example.com"},
    )
    with pytest.raises(HTTPException) as exc:
        auth.verify_clerk_token(wrong_azp, settings)
    assert exc.value.status_code == 401
    assert "azp" in exc.value.detail.lower()


def test_verify_clerk_token_distinguishes_jwks_connection_vs_key_mismatch(monkeypatch):
    settings = _clerk_settings()

    def raise_conn(_):
        raise PyJWKClientConnectionError("network down")

    monkeypatch.setattr(auth, "_get_jwks_client", lambda _: SimpleNamespace(get_signing_key_from_jwt=raise_conn))
    with pytest.raises(HTTPException) as exc:
        auth.verify_clerk_token("header.payload.sig", settings)
    assert exc.value.status_code == 503
    assert "jwks" in exc.value.detail.lower()

    def raise_key_missing(_):
        raise PyJWKClientError('Unable to find a signing key that matches: "unknown"')

    monkeypatch.setattr(auth, "_get_jwks_client", lambda _: SimpleNamespace(get_signing_key_from_jwt=raise_key_missing))
    with pytest.raises(HTTPException) as exc:
        auth.verify_clerk_token("header.payload.sig", settings)
    assert exc.value.status_code == 401
    assert "signing key" in exc.value.detail.lower()


def test_input_schema_validation(test_client):
    client, _ = test_client
    bad_start = client.post(
        "/api/interviews/start",
        json={
            "job_role": "A",
            "job_description": "x",
            "experience_years": -2,
            "tech_stack": "",
        },
    )
    assert bad_start.status_code == 422

    blank_turn = client.post(
        "/api/interviews/turn",
        json={"session_id": "sess_1234", "answer": "     "},
    )
    assert blank_turn.status_code == 422

    short_eval = client.post(
        "/api/evaluation/evaluate",
        json={"question": "Explain GIL", "user_answer": "  a "},
    )
    assert short_eval.status_code == 422
