import logging
import ssl
from typing import Optional

import certifi
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import (
    ExpiredSignatureError,
    InvalidIssuerError,
    InvalidTokenError,
    PyJWKClient,
    PyJWKClientConnectionError,
    PyJWKClientError,
)

from app.config import Settings, get_settings
from app.schemas import AuthenticatedUser

logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)

_jwks_clients: dict[str, PyJWKClient] = {}


def _build_ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    if jwks_url not in _jwks_clients:
        _jwks_clients[jwks_url] = PyJWKClient(
            jwks_url,
            cache_jwk_set=True,
            lifespan=3600,
            timeout=10,
            headers={"User-Agent": "PreHire-FastAPI/2.0"},
            ssl_context=_build_ssl_context(),
            cooldown_duration=30,
        )
    return _jwks_clients[jwks_url]


def verify_clerk_token(token: str, settings: Settings) -> AuthenticatedUser:
    """Verify a Clerk-issued RS256 JWT using Clerk's JWKS endpoint."""
    jwks_url = settings.resolved_jwks_url
    if not jwks_url:
        logger.error("CLERK_JWKS_URL / CLERK_ISSUER is not configured on the backend.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is not configured on the server.",
        )

    try:
        jwks_client = _get_jwks_client(jwks_url)
        signing_key = jwks_client.get_signing_key_from_jwt(token)

        decode_kwargs: dict = {
            "algorithms": ["RS256"],
            "leeway": 10,
            "options": {
                "verify_signature": True,
                "verify_exp": True,
                "verify_nbf": True,
                "verify_aud": False,
                "require": ["exp", "sub"],
            },
        }
        if settings.clerk_issuer.strip():
            decode_kwargs["issuer"] = settings.clerk_issuer.strip().rstrip("/")

        claims = jwt.decode(token, signing_key.key, **decode_kwargs)
    except PyJWKClientConnectionError as exc:
        logger.error("Failed to fetch Clerk JWKS from %s: %s", jwks_url, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to reach Clerk JWKS endpoint to verify authentication token.",
        ) from exc
    except PyJWKClientError as exc:
        logger.warning("Clerk JWKS signing key lookup failed (%s): %s", jwks_url, exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token signing key does not match the configured Clerk issuer.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except ExpiredSignatureError as exc:
        logger.warning("Clerk JWT verification failed: token expired")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except InvalidIssuerError as exc:
        logger.warning("Clerk JWT verification failed: issuer mismatch (expected %s)", settings.clerk_issuer.strip().rstrip("/"))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token issuer does not match backend configuration.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except InvalidTokenError as exc:
        logger.warning("Clerk JWT verification failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error during Clerk JWT verification: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not verify authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    allowed_parties = settings.authorized_party_list
    if allowed_parties:
        azp = claims.get("azp")
        if azp not in allowed_parties:
            logger.warning("Clerk JWT rejected: azp %r not in authorized parties", azp)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token authorized party (azp) is not allowed.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    user_id = claims.get("sub")
    if not user_id or not isinstance(user_id, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is missing a valid subject (sub) claim.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    email = claims.get("email") if isinstance(claims.get("email"), str) else None
    return AuthenticatedUser(user_id=user_id, email=email, claims=claims)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_clerk_token(credentials.credentials, settings)
