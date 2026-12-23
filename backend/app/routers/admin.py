"""Admin endpoints: Security Roles (list every login user and change their role - the only place a role is ever
assigned), the Activity log (app/activity.py) and the Assistant's usage (agent/usage_report.py). Admin-only."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from agent import usage_report
from app import activity
from app.auth import CurrentUser, require_roles
from app.db.models import AuditLog, User
from app.db.session import get_session

router = APIRouter(prefix="/admin", tags=["admin"])

ROLES = ("user", "marketing_head", "director", "admin")


@router.get("/users")
def list_users(current_user: CurrentUser = Depends(require_roles("admin"))) -> list[dict]:
    with get_session() as session:
        users = session.query(User).order_by(User.name).all()
        return [{"id": u.id, "email": u.email, "name": u.name, "role": u.role} for u in users]


class UpdateUserRoleRequest(BaseModel):
    role: str


@router.patch("/users/{user_id}/role")
def update_user_role(
    user_id: int,
    payload: UpdateUserRoleRequest,
    current_user: CurrentUser = Depends(require_roles("admin")),
) -> dict:
    if payload.role not in ROLES:
        raise HTTPException(status_code=400, detail=f"Role must be one of {ROLES}.")

    with get_session() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found.")

        if user.role == "admin" and payload.role != "admin":
            remaining_admins = session.query(User).filter(User.role == "admin", User.id != user_id).count()
            if remaining_admins == 0:
                raise HTTPException(status_code=400, detail="At least one admin must remain.")

        old_role = user.role
        user.role = payload.role

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="update_user_role",
                entity_type="user",
                entity_id=str(user_id),
                details={"old_role": old_role, "new_role": payload.role},
            )
        )

        return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


@router.get("/activity")
def list_activity(
    kind: str = Query("all", pattern="^(all|sign_ins|posting|notes|assistant)$"),
    user_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
    _admin: CurrentUser = Depends(require_roles("admin")),
) -> dict:
    """The Activity log, newest first, 50 a page: who signed in (and failed to) and who posted what and when, plus
    everything else the app records. `kind`: all | sign_ins | posting | notes | assistant (what the Assistant did in
    people's chats); dates are IST days, both included."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="The start date is after the end date.")
    filters = activity.Filters(kind=kind, user_id=user_id, date_from=date_from, date_to=date_to)
    with get_session() as session:
        return activity.page(session, filters, page)


@router.get("/assistant/usage")
def assistant_usage(
    days: int = Query(7, ge=1, le=90), _admin: CurrentUser = Depends(require_roles("admin"))
) -> dict:
    """What the Assistant cost and did over the last `days` days, per person and per model (numbers only: chats stay
    private to the person who started them)."""
    with get_session() as session:
        return usage_report.usage(session, days)


@router.get("/assistant/runs")
def assistant_runs(
    days: int = Query(7, ge=1, le=90),
    user_id: int | None = None,
    page: int = Query(1, ge=1),
    _admin: CurrentUser = Depends(require_roles("admin")),
) -> dict:
    """The Assistant's replies, newest first, 25 a page: who, when, how long, tokens and the actions taken."""
    with get_session() as session:
        return usage_report.runs(session, days, user_id, page)
