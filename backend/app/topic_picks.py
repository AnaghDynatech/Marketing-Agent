"""The topics a person selected (the ones they like), from the topics cards in the Assistant's chat.

A selection belongs to one person and holds in all their chats. It is kept in the audit_log table, like a topic's
sources: one record each time a topic is selected or taken off, and the latest record of a topic counts. These are data
records, so the Activity log leaves them out (app/activity.py DATA_ACTIONS).
"""
from __future__ import annotations

from app.db.models import AuditLog, Topic

PICKED, UNPICKED = "topic_selected", "topic_unselected"
PICK_ACTIONS = (PICKED, UNPICKED)


def picked_ids(session, user_id: int) -> list[int]:
    """The ids of the topics this person has selected now, the latest selected first (deleted topics left out)."""
    rows = (
        session.query(AuditLog.entity_id, AuditLog.action)
        .filter(AuditLog.user_id == user_id, AuditLog.action.in_(PICK_ACTIONS), AuditLog.entity_type == "topic")
        .order_by(AuditLog.id.desc())
    )
    latest: dict[int, str] = {}
    for entity_id, action in rows:
        latest.setdefault(int(entity_id), action)
    ids = [i for i, action in latest.items() if action == PICKED]
    if not ids:
        return []
    there = {i for (i,) in session.query(Topic.id).filter(Topic.id.in_(ids))}
    return [i for i in ids if i in there]


def set_picked(session, user_id: int, topic_ids: list[int], picked: bool) -> list[int]:
    """Select these topics, or take them off. Returns the ones that changed."""
    now = set(picked_ids(session, user_id))
    changed = [i for i in dict.fromkeys(topic_ids) if (i in now) != picked]
    for topic_id in changed:
        session.add(AuditLog(user_id=user_id, action=PICKED if picked else UNPICKED, entity_type="topic",
                             entity_id=str(topic_id), details={}))
        session.flush()  # one at a time, so the ids keep the order they were selected in
    return changed
