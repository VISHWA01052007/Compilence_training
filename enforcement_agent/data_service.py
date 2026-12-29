from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine


@dataclass(frozen=True)
class ComplianceAction:
    action_type: str       # "reminder_7d" | "reminder_1d" | "overdue_1d" | "escalation_7d"
    recipient_type: str    # "employee" | "manager"
    recipient_email: str
    recipient_name: str
    idempotency_key: str
    days_delta: int        # negative = before due_date, positive = overdue days


def fetch_active_assignments(engine: Engine, as_of_date: Optional[date] = None) -> list[dict[str, Any]]:
    """
    Fetch active mandatory training assignments joined with employee, manager, and course info.
    Excludes completed and cancelled assignments.
    """
    ref_date = as_of_date or datetime.now(timezone.utc).date()

    query = text(
        """
        SELECT
            ta.id AS assignment_id,
            ta.status AS assignment_status,
            ta.due_date,
            ta.assigned_at,
            tc.id AS course_id,
            tc.title AS course_title,
            tc.is_mandatory,
            e.id AS employee_id,
            e.full_name AS employee_name,
            e.email AS employee_email,
            e.status AS employee_status,
            d.name AS department_name,
            m.id AS manager_id,
            m.full_name AS manager_name,
            m.email AS manager_email
        FROM training_assignments ta
        JOIN training_courses tc ON tc.id = ta.course_id
        JOIN employees e ON e.id = ta.employee_id
        LEFT JOIN departments d ON d.id = e.department_id
        LEFT JOIN employees m ON m.id = e.manager_id
        WHERE COALESCE(LOWER(ta.status), '') NOT IN ('completed', 'cancelled')
          AND COALESCE(LOWER(e.status), 'active') = 'active'
          AND tc.is_mandatory IS TRUE
          AND ta.due_date IS NOT NULL
        ORDER BY ta.due_date ASC, ta.id ASC
        """
    )

    with engine.connect() as conn:
        rows = conn.execute(query).mappings().all()

    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        due = item["due_date"]
        if isinstance(due, datetime):
            due = due.date()
        item["due_date"] = due
        # days_delta: -7 means 7 days before deadline; +1 means 1 day overdue
        item["days_delta"] = (ref_date - due).days
        results.append(item)

    return results


def has_notification_been_sent(engine: Engine, idempotency_key: str) -> bool:
    """
    Check if a notification/escalation with this idempotency_key was already sent
    (or is currently recorded as sent) to prevent duplicates.
    """
    query = text(
        """
        SELECT 1
        FROM notifications
        WHERE idempotency_key = :key
          AND status = 'sent'
        LIMIT 1
        """
    )
    with engine.connect() as conn:
        row = conn.execute(query, {"key": idempotency_key}).first()
    return row is not None


def evaluate_compliance_rule(
    assignment: dict[str, Any],
    engine: Engine,
    as_of_date: Optional[date] = None,
) -> Optional[ComplianceAction]:
    """
    Deterministic Python compliance rules:
      - Completed or cancelled -> None
      - 7 days before deadline (days_delta == -7) -> reminder_7d (employee)
      - 1 day before deadline (days_delta == -1) -> reminder_1d (employee)
      - 1 day overdue (days_delta == 1) -> overdue_1d (employee)
      - 7 days overdue (days_delta >= 7) -> escalation_7d (manager)
    """
    status = (assignment.get("assignment_status") or "").strip().lower()
    if status in {"completed", "cancelled"}:
        return None

    ref_date = as_of_date or datetime.now(timezone.utc).date()
    due_date: date = assignment["due_date"]
    days_delta = (ref_date - due_date).days

    assignment_id = assignment["assignment_id"]
    employee_email = (assignment.get("employee_email") or "").strip()
    employee_name = (assignment.get("employee_name") or "Employee").strip()
    manager_email = (assignment.get("manager_email") or "").strip()
    manager_name = (assignment.get("manager_name") or "Manager").strip()

    action: Optional[ComplianceAction] = None

    if days_delta == -7 and employee_email:
        key = f"assign:{assignment_id}:reminder_7d:{due_date.isoformat()}"
        action = ComplianceAction(
            action_type="reminder_7d",
            recipient_type="employee",
            recipient_email=employee_email,
            recipient_name=employee_name,
            idempotency_key=key,
            days_delta=days_delta,
        )
    elif days_delta == -1 and employee_email:
        key = f"assign:{assignment_id}:reminder_1d:{due_date.isoformat()}"
        action = ComplianceAction(
            action_type="reminder_1d",
            recipient_type="employee",
            recipient_email=employee_email,
            recipient_name=employee_name,
            idempotency_key=key,
            days_delta=days_delta,
        )
    elif days_delta == 1 and employee_email:
        key = f"assign:{assignment_id}:overdue_1d:{due_date.isoformat()}"
        action = ComplianceAction(
            action_type="overdue_1d",
            recipient_type="employee",
            recipient_email=employee_email,
            recipient_name=employee_name,
            idempotency_key=key,
            days_delta=days_delta,
        )
    elif days_delta >= 7 and manager_email:
        key = f"assign:{assignment_id}:escalation_7d:{due_date.isoformat()}"
        action = ComplianceAction(
            action_type="escalation_7d",
            recipient_type="manager",
            recipient_email=manager_email,
            recipient_name=manager_name,
            idempotency_key=key,
            days_delta=days_delta,
        )

    if action is None:
        return None

    if has_notification_been_sent(engine, action.idempotency_key):
        return None

    return action
