from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from services.notification_service import create_notification, notify_admins

PRIORITY_SLA_HOURS: dict[str, int] = {
    "Emergency": 6,
    "High": 24,
    "Medium": 48,
    "Low": 72,
}

OPEN_STATUSES = {
    "Pending",
    "Verified",
    "Assigned",
    "In Process",
    "Reopened",
    "Escalated",
}


def parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def compute_sla_deadline(
    priority: str,
    category_sla_hours: int | None = None,
    base_time: datetime | None = None,
) -> tuple[int, str]:
    """Calculate SLA hours and ISO deadline timestamp based on priority and category."""
    now = base_time or datetime.now(timezone.utc)
    prio_hours = PRIORITY_SLA_HOURS.get(priority, 48)
    if category_sla_hours and category_sla_hours > 0:
        sla_hours = min(prio_hours, int(category_sla_hours))
    else:
        sla_hours = prio_hours
    deadline = now + timedelta(hours=sla_hours)
    return sla_hours, deadline.isoformat()


def is_complaint_overdue(complaint: dict[str, Any]) -> bool:
    """Return True if an open complaint has exceeded its SLA deadline."""
    if complaint.get("status") not in OPEN_STATUSES:
        return False
    deadline = parse_iso_dt(complaint.get("sla_deadline"))
    if deadline is None:
        return False
    return datetime.now(timezone.utc) > deadline


def run_auto_escalation(sb, actor_id: int | None = None) -> int:
    """Check open complaints past SLA deadline and escalate them automatically."""
    now = datetime.now(timezone.utc)
    res = (
        sb.table("complaints")
        .select("id, complaint_code, user_id, email, assigned_staff_id, status, priority, sla_deadline, is_escalated, escalation_level")
        .in_("status", list(OPEN_STATUSES))
        .execute()
    )

    escalated_count = 0
    for c in res.data or []:
        deadline = parse_iso_dt(c.get("sla_deadline"))
        if deadline is None or now <= deadline:
            continue

        current_level = int(c.get("escalation_level") or 0)
        overdue_hours = (now - deadline).total_seconds() / 3600.0
        target_level = 2 if overdue_hours >= 24 else 1

        if current_level >= target_level and c.get("is_escalated"):
            continue

        reason = (
            f"SLA deadline exceeded by {overdue_hours:.1f} hour(s) "
            f"(Priority: {c.get('priority', 'Medium')}). Automatically escalated to Level {target_level}."
        )
        sb.table("complaints").update(
            {
                "is_escalated": True,
                "escalated_at": now.isoformat(),
                "escalation_level": target_level,
                "status": "Escalated",
                "updated_at": now.isoformat(),
            }
        ).eq("id", c["id"]).execute()

        sb.table("escalation_logs").insert(
            {
                "complaint_id": c["id"],
                "from_level": current_level,
                "to_level": target_level,
                "reason": reason,
                "escalated_by": actor_id,
            }
        ).execute()

        sb.table("complaint_history").insert(
            {
                "complaint_id": c["id"],
                "stage": "Complaint Escalated",
                "status": "Escalated",
                "description": reason,
                "actor_id": actor_id,
                "actor_role": "system" if actor_id is None else "admin",
                "actor_name": "SLA Escalation Monitor",
            }
        ).execute()

        code = c.get("complaint_code") or f"#{c['id']}"
        notify_admins(
            sb=sb,
            title=f"SLA Escalation: {code}",
            message=reason,
            complaint_id=c["id"],
        )
        if c.get("assigned_staff_id"):
            create_notification(
                sb=sb,
                user_id=c["assigned_staff_id"],
                title=f"Overdue Complaint Escalated: {code}",
                message=reason,
                complaint_id=c["id"],
            )
        create_notification(
            sb=sb,
            user_id=c["user_id"],
            title=f"Complaint {code} Escalated",
            message="Your complaint has exceeded its target SLA deadline and was escalated to senior administrators.",
            complaint_id=c["id"],
            to_email=c.get("email"),
        )
        escalated_count += 1

    return escalated_count
