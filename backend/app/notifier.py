"""Email notifications for a particular person (e.g. when a Research run
fails). Stands in for the architecture's Notifier (Azure Communication
Services) using plain SMTP instead, so it works without provisioning an Azure
resource - swap `_send_email`'s implementation later; the `notifications`
table record stays the same either way.
"""
from __future__ import annotations

import logging
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from dotenv import load_dotenv

from app.db.models import Notification
from app.db.session import BACKEND_DIR, get_session

logger = logging.getLogger(__name__)

load_dotenv(BACKEND_DIR / ".env")


def _smtp_config() -> dict | None:
    host = os.getenv("SMTP_HOST")
    if not host:
        return None
    return {
        "host": host,
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER"),
        "password": os.getenv("SMTP_PASSWORD"),
        "from_email": os.getenv("NOTIFY_FROM_EMAIL") or os.getenv("SMTP_USER", ""),
    }


def _send_email(smtp: dict, recipient_email: str, subject: str, message: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp["from_email"]
    msg["To"] = recipient_email
    msg.set_content(message)

    with smtplib.SMTP(smtp["host"], smtp["port"], timeout=15) as server:
        server.starttls()
        if smtp["user"]:
            server.login(smtp["user"], smtp["password"])
        server.send_message(msg)


def notify(notification_type: str, subject: str, message: str, recipient_email: str | None = None) -> None:
    """Records a notification (always) and attempts to email it (only if
    both a recipient and SMTP settings are configured). Never raises - a
    failed or skipped send still leaves a row in `notifications` so the
    event is visible even without email delivery."""
    recipient_email = recipient_email or os.getenv("NOTIFY_RECIPIENT_EMAIL")

    status = "pending"
    sent_at = None

    if not recipient_email:
        logger.warning("No recipient configured for notification %r; recording only.", notification_type)
    else:
        smtp = _smtp_config()
        if smtp is None:
            logger.warning(
                "No SMTP configured; recording notification %r for %s without sending.",
                notification_type,
                recipient_email,
            )
        else:
            try:
                _send_email(smtp, recipient_email, subject, message)
                status = "sent"
                sent_at = datetime.now(tz=timezone.utc)
            except Exception as exc:
                logger.warning("Failed to send notification email to %s: %s", recipient_email, exc)
                status = "failed"

    with get_session() as session:
        session.add(
            Notification(
                recipient_email=recipient_email,
                type=notification_type,
                message=message,
                status=status,
                sent_at=sent_at,
            )
        )
