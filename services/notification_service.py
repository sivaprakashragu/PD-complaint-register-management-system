from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage


def send_email_notification(to_email: str, subject: str, body_text: str) -> bool:
    """Send a notification email via SMTP if configured; returns True on success."""
    host = os.environ.get("SMTP_HOST", "").strip()
    username = os.environ.get("SMTP_USERNAME", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    sender = os.environ.get("SMTP_FROM", username).strip() or username
    port = int(os.environ.get("SMTP_PORT", "587") or 587)
    use_tls = os.environ.get("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")

    if not all([host, username, password, to_email]):
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(host, port, timeout=8) as server:
            if use_tls:
                server.starttls()
            server.login(username, password)
            server.send_message(msg)
        return True
    except Exception:
        return False


def create_notification(
    sb,
    user_id: int,
    title: str,
    message: str,
    complaint_id: int | None = None,
    to_email: str | None = None,
) -> None:
    """Persist an in-app notification and optionally send an email notification."""
    email_sent = False
    if to_email:
        email_sent = send_email_notification(
            to_email=to_email,
            subject=f"[PD Complaint System] {title}",
            body_text=f"{title}\n\n{message}\n\nLog in to the PD Complaint Management System to view full details.",
        )

    channel = "both" if email_sent else "in_app"
    try:
        sb.table("notifications").insert(
            {
                "user_id": user_id,
                "complaint_id": complaint_id,
                "title": title[:200],
                "message": message,
                "channel": channel,
                "is_read": False,
                "email_sent": email_sent,
            }
        ).execute()
    except Exception:
        pass


def notify_admins(
    sb,
    title: str,
    message: str,
    complaint_id: int | None = None,
) -> None:
    """Notify all active administrators about a new, overdue, or escalated complaint."""
    try:
        res = (
            sb.table("users")
            .select("id, email")
            .eq("role", "admin")
            .eq("is_active", True)
            .execute()
        )
        for admin in res.data or []:
            create_notification(
                sb=sb,
                user_id=admin["id"],
                title=title,
                message=message,
                complaint_id=complaint_id,
                to_email=admin.get("email"),
            )
    except Exception:
        pass
