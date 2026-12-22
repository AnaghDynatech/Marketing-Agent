"""Sign-in endpoints: email + password, or a Microsoft account; either way a signed session token comes out.

Every sign-in is recorded in the audit log for the Admin's Activity log (app/activity.py): `sign_in` (password) or
`microsoft_sign_in`, and every refused attempt as `sign_in_failed` with the email typed, the reason and the address the
request came from. The password is never recorded. "Microsoft sign-in isn't set up" is a setup problem, not an
attempt, so it isn't recorded."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from app.auth import CurrentUser, create_token, get_current_user, verify_password
from app.db.models import AuditLog, User
from app.db.session import get_session
from app.entra import INVALID, NOT_CONFIGURED, WRONG_DOMAIN, EntraError, MicrosoftIdentity, verify_id_token

router = APIRouter(prefix="/auth", tags=["auth"])

# What each refused Microsoft sign-in returns.
_ENTRA_STATUS = {NOT_CONFIGURED: 503, INVALID: 401, WRONG_DOMAIN: 403}

# Why a sign-in was refused, as the Activity log says it.
NO_ACCOUNT = "no account with this email"
WRONG_PASSWORD = "wrong password"
MICROSOFT_ONLY = "this account signs in with Microsoft"
_MICROSOFT_REASON = {INVALID: "Microsoft sign-in couldn't be verified", WRONG_DOMAIN: "email domain not allowed"}


class LoginRequest(BaseModel):
    email: str
    password: str


class MicrosoftLoginRequest(BaseModel):
    id_token: str


def _user_dict(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


def _ip(request: Request | None) -> str | None:
    """The address the request came from, as the server sees it."""
    return request.client.host if request is not None and request.client else None


def _record_failed_sign_in(method: str, email: str | None, reason: str, ip: str | None) -> None:
    """One `sign_in_failed` row, on the account the email belongs to when there is one. Never the password."""
    email = (email or "").strip().lower()[:320] or None
    with get_session() as session:
        user = session.query(User).filter_by(email=email).one_or_none() if email else None
        session.add(
            AuditLog(
                user_id=user.id if user else None,
                action="sign_in_failed",
                entity_type="user",
                entity_id=str(user.id) if user else None,
                details={"method": method, "email_typed": email, "reason": reason, "ip": ip},
            )
        )


@router.post("/login")
def login(payload: LoginRequest, request: Request) -> dict:
    email = payload.email.strip().lower()
    with get_session() as session:
        user = session.query(User).filter_by(email=email).one_or_none()
        if user is None:
            reason = NO_ACCOUNT
        elif not user.password_hash:
            reason = MICROSOFT_ONLY
        elif not verify_password(payload.password, user.password_hash):
            reason = WRONG_PASSWORD
        else:
            session.add(
                AuditLog(
                    user_id=user.id,
                    action="sign_in",
                    entity_type="user",
                    entity_id=str(user.id),
                    details={"method": "password", "ip": _ip(request)},
                )
            )
            return {"token": create_token(user.id), "user": _user_dict(user)}
    # Recorded in its own transaction, then refused: the person only ever learns the email or password was wrong.
    _record_failed_sign_in("password", email, reason, _ip(request))
    raise HTTPException(status_code=401, detail="Invalid email or password.")


def _sign_in_microsoft_user(identity: MicrosoftIdentity, ip: str | None = None) -> dict:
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
                details={"created": created, "method": "microsoft", "ip": ip},
            )
        )
        return {"token": create_token(user.id), "user": _user_dict(user)}


@router.post("/microsoft")
def login_with_microsoft(payload: MicrosoftLoginRequest, request: Request) -> dict:
    """The browser sends the ID token Microsoft gave it; a valid one for our tenant and an allowed domain signs the
    person in (see app/entra.py)."""
    ip = _ip(request)
    try:
        identity = verify_id_token(payload.id_token)
    except EntraError as exc:
        if exc.kind in _MICROSOFT_REASON:
            _record_failed_sign_in("microsoft", exc.email, _MICROSOFT_REASON[exc.kind], ip)
        raise HTTPException(status_code=_ENTRA_STATUS[exc.kind], detail=exc.message)
    try:
        return _sign_in_microsoft_user(identity, ip)
    except IntegrityError:
        # Two first sign-ins of the same person at the same moment: the other one added the row, so use it.
        return _sign_in_microsoft_user(identity, ip)


@router.get("/me")
def me(current_user: CurrentUser = Depends(get_current_user)) -> dict:
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "role": current_user.role,
    }
