"""Sign-in endpoints: email + password, or a Microsoft account; either way a signed session token comes out."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from app.auth import CurrentUser, create_token, get_current_user, verify_password
from app.db.models import AuditLog, User
from app.db.session import get_session
from app.entra import INVALID, NOT_CONFIGURED, WRONG_DOMAIN, EntraError, MicrosoftIdentity, verify_id_token

router = APIRouter(prefix="/auth", tags=["auth"])

# What each refused Microsoft sign-in returns.
_ENTRA_STATUS = {NOT_CONFIGURED: 503, INVALID: 401, WRONG_DOMAIN: 403}


class LoginRequest(BaseModel):
    email: str
    password: str


class MicrosoftLoginRequest(BaseModel):
    id_token: str


def _user_dict(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


@router.post("/login")
def login(payload: LoginRequest) -> dict:
    with get_session() as session:
        user = session.query(User).filter_by(email=payload.email.strip().lower()).one_or_none()
        if user is None or not user.password_hash or not verify_password(payload.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        token = create_token(user.id)
        return {"token": token, "user": _user_dict(user)}


def _sign_in_microsoft_user(identity: MicrosoftIdentity) -> dict:
    """Finds the person by email, or adds them as a User on their first Microsoft sign-in. Someone who already has a
    password account with the same email is the same person: their role is kept."""
    with get_session() as session:
        user = session.query(User).filter_by(email=identity.email).one_or_none()
        created = user is None
        if created:
            user = User(email=identity.email, name=identity.name, role="user")
            session.add(user)
            session.flush()
        session.add(
            AuditLog(
                user_id=user.id,
                action="microsoft_sign_in",
                entity_type="user",
                entity_id=str(user.id),
                details={"created": created},
            )
        )
        return {"token": create_token(user.id), "user": _user_dict(user)}


@router.post("/microsoft")
def login_with_microsoft(payload: MicrosoftLoginRequest) -> dict:
    """The browser sends the ID token Microsoft gave it; a valid one for our tenant and an allowed domain signs the
    person in (see app/entra.py)."""
    try:
        identity = verify_id_token(payload.id_token)
    except EntraError as exc:
        raise HTTPException(status_code=_ENTRA_STATUS[exc.kind], detail=exc.message)
    try:
        return _sign_in_microsoft_user(identity)
    except IntegrityError:
        # Two first sign-ins of the same person at the same moment: the other one added the row, so use it.
        return _sign_in_microsoft_user(identity)


@router.get("/me")
def me(current_user: CurrentUser = Depends(get_current_user)) -> dict:
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "role": current_user.role,
    }
