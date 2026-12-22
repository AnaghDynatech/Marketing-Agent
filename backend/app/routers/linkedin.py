"""LinkedIn for the Admin card and the Approved page: the status (app/linkedin.py: whether the app can post now, where
to, when the token expires; the settings live in backend/.env), publishing an approved post and taking it off LinkedIn
again (app/linkedin_posting.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import linkedin, linkedin_posting
from app.auth import CurrentUser, get_current_user, require_roles
from app.workflow import LINKEDIN_REMOVE_ROLES

router = APIRouter(prefix="/linkedin", tags=["linkedin"])


@router.get("/status")
def get_status(refresh: bool = False, _user: CurrentUser = Depends(get_current_user)) -> dict:
    """`refresh=true` asks LinkedIn again now instead of using the answer from the last 10 minutes."""
    return linkedin.status(refresh=refresh)


class PublishRequest(BaseModel):
    # After a try LinkedIn didn't confirm: the person checked LinkedIn and the post isn't there.
    confirm_not_posted: bool = False


@router.post("/posts/{post_id}/publish")
def publish_post(
    post_id: int,
    payload: PublishRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Publishes the post's approved version on LinkedIn now (anyone signed in). 409 with a plain sentence when it
    can't be published (nothing was sent); otherwise the outcome: posted (with the link), rejected (LinkedIn's reason;
    nothing posted) or unknown (it may be on LinkedIn; check before trying again)."""
    try:
        outcome = linkedin_posting.publish(post_id, current_user.id, confirm_not_posted=payload.confirm_not_posted)
    except linkedin_posting.PublishRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    return {"state": outcome.state, "message": outcome.message, "post_url": outcome.post_url}


class RemoveRequest(BaseModel):
    # The post was posted by hand and the app knows no ID to delete it by: only move it back to Ready to post.
    app_only: bool = False


@router.post("/posts/{post_id}/remove")
def remove_post(
    post_id: int,
    payload: RemoveRequest,
    current_user: CurrentUser = Depends(require_roles(*LINKEDIN_REMOVE_ROLES)),
) -> dict:
    """Takes a posted post off LinkedIn and back to Ready to post (Marketing Head, Director, Admin). 409 when it
    can't (not posted; posted by hand without app_only), 502 with LinkedIn's reason when LinkedIn didn't delete it;
    nothing changes in either case."""
    try:
        removal = linkedin_posting.remove(post_id, current_user.id, app_only=payload.app_only)
    except linkedin_posting.PublishRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    return {"state": removal.state, "message": removal.message}
