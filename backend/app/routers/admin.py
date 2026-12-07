"""Security Roles admin endpoints: list every login user and change their
role. Admin-only - the only place a role is ever assigned."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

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
