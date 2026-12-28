"""What waits for approval, posts and videos together, for the signed-in person (app/pending_reviews.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.auth import CurrentUser, get_current_user
from app.db.session import get_session
from app.pending_reviews import pending_for

router = APIRouter(prefix="/reviews", tags=["reviews"])


@router.get("/pending")
def list_pending_reviews(current_user: CurrentUser = Depends(get_current_user)) -> list[dict]:
    """The open requests this person reviews, and the ones they sent; newest first. Any role: someone who reviews
    nothing gets only their own."""
    with get_session() as session:
        return pending_for(session, current_user.id, current_user.role)
