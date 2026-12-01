"""In-app bell notifications - no email, just this app's own list (confirmed
scope: an in-app list is enough, no SMTP setup in this repo). Each row
belongs to exactly one user; content.py's request_approval creates one per
marketing_head/admin user when someone submits a version for approval."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.auth import CurrentUser, get_current_user
from app.db.models import Notification
from app.db.session import get_session

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _notification_dict(n: Notification) -> dict:
    return {
        "id": n.id,
        "type": n.type,
        "message": n.message,
        "link": n.link,
        "is_read": n.is_read,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


@router.get("")
def list_notifications(current_user: CurrentUser = Depends(get_current_user)) -> list[dict]:
    with get_session() as session:
        rows = (
            session.query(Notification)
            .filter_by(user_id=current_user.id)
            .order_by(Notification.created_at.desc())
            .limit(50)
            .all()
        )
        return [_notification_dict(n) for n in rows]


@router.post("/{notification_id}/read")
def mark_notification_read(
    notification_id: int, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    with get_session() as session:
        n = session.get(Notification, notification_id)
        if n is None or n.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Notification not found.")
        n.is_read = True
        return _notification_dict(n)


@router.post("/mark-all-read")
def mark_all_read(current_user: CurrentUser = Depends(get_current_user)) -> dict:
    with get_session() as session:
        session.query(Notification).filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    return {"ok": True}
