"""Email/password auth and the app's own sign-in token. Microsoft (Entra ID)
sign-in, in app/entra.py, ends in the same token. Passwords are bcrypt-hashed,
never stored or logged in plain text. Sessions are a signed, time-limited opaque
token (not a full JWT - simpler, same practical effect: the server can trust
whatever the token decodes to because only the server could have signed it).
"""
from __future__ import annotations

import os

import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from itsdangerous import BadSignature, SignatureExpired, URLSafeSerializer, URLSafeTimedSerializer

from app.db.models import User
from app.db.session import BACKEND_DIR, get_session

load_dotenv(BACKEND_DIR / ".env")

_SECRET_KEY = os.getenv("AUTH_SECRET_KEY", "")
_TOKEN_MAX_AGE_SECONDS = int(os.getenv("AUTH_TOKEN_MAX_AGE_SECONDS", str(7 * 24 * 3600)))  # 7 days

_bearer_scheme = HTTPBearer(auto_error=False)


def _serializer() -> URLSafeTimedSerializer:
    return link_signer("marketing-agent-auth")


def link_signer(salt: str) -> URLSafeTimedSerializer:
    """Signs with AUTH_SECRET_KEY. Each use has its own salt, so a value signed for one use is refused by another
    (a file link is never a sign-in token)."""
    if not _SECRET_KEY:
        raise RuntimeError(
            "AUTH_SECRET_KEY is not set in backend/.env - generate one and set it "
            "before using login (see backend/.env.example)."
        )
    return URLSafeTimedSerializer(_SECRET_KEY, salt=salt)


def stable_signer(salt: str) -> URLSafeSerializer:
    """Like link_signer, but with no time in what it signs: the same value always gives the same text (a link the
    browser can cache), and it doesn't expire by itself. Only for what loses its meaning on its own, such as a link to a
    file that is deleted with its record."""
    if not _SECRET_KEY:
        raise RuntimeError("AUTH_SECRET_KEY is not set in backend/.env - generate one and set it (see backend/.env.example).")
    return URLSafeSerializer(_SECRET_KEY, salt=salt)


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


def get_signed_in_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> int:
    """The caller's user id from the sign-in token alone (its signature and age), without reading the database, so the
    answer comes at once: only for answers that say nothing about anyone, such as how far a save has got. Unlike
    get_current_user it still lets a deleted user's token through until the token expires."""
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return _decode_token(credentials.credentials)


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
