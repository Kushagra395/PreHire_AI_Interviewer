import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth import get_current_user
from app.config import Settings, get_settings
from app.schemas import AuthenticatedUser
from app.storage.firestore_store import init_firebase_admin

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


class FirebaseTokenResponse(BaseModel):
    firebase_token: str
    uid: str


@router.post("/firebase-token", response_model=FirebaseTokenResponse)
def mint_firebase_custom_token(
    current_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> FirebaseTokenResponse:
    """Exchange a verified Clerk JWT for a Firebase Auth custom token.

    Security invariant: UID is derived strictly from the verified Clerk JWT `sub` claim —
    never from any request body or query parameter.
    """
    if not settings.firebase_admin_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Clerk-to-Firebase token bridge is not configured. Set "
                "FIREBASE_CREDENTIALS_PATH or FIREBASE_SERVICE_ACCOUNT_JSON in backend/.env."
            ),
        )

    try:
        app = init_firebase_admin(settings)
        from firebase_admin import auth as firebase_auth

        raw_token = firebase_auth.create_custom_token(
            current_user.user_id,
            developer_claims={"provider": "clerk"},
            app=app,
        )
        token_str = raw_token.decode("utf-8") if isinstance(raw_token, bytes) else str(raw_token)
        return FirebaseTokenResponse(firebase_token=token_str, uid=current_user.user_id)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Failed to mint Firebase custom token: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not mint Firebase authentication token.",
        ) from exc
