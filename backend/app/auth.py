"""Lightweight email/password auth - a stand-in for the architecture's Entra ID
sign-in until that's wired up. Passwords are bcrypt-hashed, never stored or
logged in plain text. Sessions are a signed, time-limited opaque token (not a
full JWT - simpler, same practical effect: the server can trust whatever the
token decodes to because only the server could have signed it).
"""
from __future__ import annotations

import os

import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.db.models import User
from app.db.session import BACKEND_DIR, get_session

load_dotenv(BACKEND_DIR / ".env")

_SECRET_KEY = os.getenv("AUTH_SECRET_KEY", "")
_TOKEN_MAX_AGE_SECONDS = int(os.getenv("AUTH_TOKEN_MAX_AGE_SECONDS", str(7 * 24 * 3600)))  # 7 days

_bearer_scheme = HTTPBearer(auto_error=False)


def _serializer() -> URLSafeTimedSerializer:
    if not _SECRET_KEY:
        raise RuntimeError(
            "AUTH_SECRET_KEY is not set in backend/.env - generate one and set it "
            "before using login (see backend/.env.example)."
        )
    return URLSafeTimedSerializer(_SECRET_KEY, salt="marketing-agent-auth")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_token(user_id: int) -> str:
    return _serializer().dumps({"user_id": user_id})


def _decode_token(token: str) -> int:
    try:
        payload = _serializer().loads(token, max_age=_TOKEN_MAX_AGE_SECONDS)
    except SignatureExpired:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    except BadSignature:
        raise HTTPException(status_code=401, detail="Invalid session token.")
    return payload["user_id"]


class CurrentUser:
    def __init__(self, id: int, email: str, name: str, role: str):
        self.id = id
        self.email = email
        self.name = name
        self.role = role


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> CurrentUser:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    user_id = _decode_token(credentials.credentials)

    with get_session() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="User no longer exists.")
        return CurrentUser(id=user.id, email=user.email, name=user.name, role=user.role)


def require_roles(*roles: str):
    """FastAPI dependency factory: 403s unless the caller's role is one of
    `roles`. The role itself is always read fresh from the DB (see
    get_current_user above), so a role change takes effect on this user's
    very next request - no re-login needed."""
    allowed = set(roles)

    def _dependency(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if current_user.role not in allowed:
            raise HTTPException(status_code=403, detail="You don't have permission to do this.")
        return current_user

    return _dependency
