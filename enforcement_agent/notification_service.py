from __future__ import annotations

import json
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from agents.data_service import ComplianceAction


def send_email_smtp(to_email: str, subject: str, body: str) -> None:
    """Send a live email via SMTP."""
    host = os.environ["SMTP_HOST"]
    port = int(os.getenv("SMTP_PORT", "587"))
    username = os.getenv("SMTP_USERNAME")
    password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("SMTP_FROM", username or "compliance@technova.local")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP(host, port, timeout=30) as server:
        if use_tls:
            server.starttls()
        if username and password:
            server.login(username, password)
        server.send_message(msg)


def deliver_and_log_action(
    engine: Engine,
    run_id: str,
    assignment: dict[str, Any],
    action: ComplianceAction,
    email_content: dict[str, str],
) -> dict[str, Any]:
    """
    Deliver email via SMTP and persist results to PostgreSQL:
      - notifications (with unique idempotency_key)
      - escalation_logs (when action_type == 'escalation_7d')
      - agent_action_logs (audit trail for every attempt)
    """
    now = datetime.now(timezone.utc)
    status = "sent"
    error_message: str | None = None

    try:
        send_email_smtp(
            to_email=action.recipient_email,
            subject=email_content["subject"],
            body=email_content["body"],
        )
    except Exception as exc:
        status = "failed"
        error_message = str(exc)

    with engine.begin() as conn:
        # 1. Record notification (idempotent upsert by idempotency_key)
        conn.execute(
            text(
                """
                INSERT INTO notifications (
                    assignment_id,
                    employee_id,
                    recipient_email,
                    channel,
                    notification_type,
                    subject,
                    status,
                    error_message,
                    idempotency_key,
                    sent_at,
                    created_at
                )
                VALUES (
                    :assignment_id,
                    :employee_id,
                    :recipient_email,
                    'email',
                    :notification_type,
                    :subject,
                    :status,
                    :error_message,
                    :idempotency_key,
                    :sent_at,
                    :created_at
                )
                ON CONFLICT (idempotency_key) DO UPDATE SET
                    status = EXCLUDED.status,
                    error_message = EXCLUDED.error_message,
                    sent_at = COALESCE(EXCLUDED.sent_at, notifications.sent_at)
                """
            ),
            {
                "assignment_id": assignment["assignment_id"],
                "employee_id": assignment["employee_id"],
                "recipient_email": action.recipient_email,
                "notification_type": action.action_type,
                "subject": email_content["subject"],
                "status": status,
                "error_message": error_message,
                "idempotency_key": action.idempotency_key,
                "sent_at": now if status == "sent" else None,
                "created_at": now,
            },
        )

        # 2. Record escalation log for manager escalations
        if action.recipient_type == "manager":
            conn.execute(
                text(
                    """
                    INSERT INTO escalation_logs (
                        assignment_id,
                        employee_id,
                        manager_id,
                        escalation_level,
                        status,
                        reason,
                        escalated_at,
                        created_at
                    )
                    VALUES (
                        :assignment_id,
                        :employee_id,
                        :manager_id,
                        'manager_7d_overdue',
                        :status,
                        :reason,
                        :escalated_at,
                        :created_at
                    )
                    """
                ),
                {
                    "assignment_id": assignment["assignment_id"],
                    "employee_id": assignment["employee_id"],
                    "manager_id": assignment.get("manager_id"),
                    "status": status,
                    "reason": error_message or f"Training overdue by {action.days_delta} days",
                    "escalated_at": now if status == "sent" else None,
                    "created_at": now,
                },
            )

        # 3. Record agent action audit log
        conn.execute(
            text(
                """
                INSERT INTO agent_action_logs (
                    run_id,
                    agent_name,
                    assignment_id,
                    action_type,
                    outcome,
                    details,
                    created_at
                )
                VALUES (
                    :run_id,
                    'compliance_enforcement_agent',
                    :assignment_id,
                    :action_type,
                    :outcome,
                    CAST(:details AS jsonb),
                    :created_at
                )
                """
            ),
            {
                "run_id": run_id,
                "assignment_id": assignment["assignment_id"],
                "action_type": action.action_type,
                "outcome": status,
                "details": json.dumps(
                    {
                        "recipient_type": action.recipient_type,
                        "recipient_email": action.recipient_email,
                        "idempotency_key": action.idempotency_key,
                        "error": error_message,
                    }
                ),
                "created_at": now,
            },
        )

    return {
        "assignment_id": assignment["assignment_id"],
        "action_type": action.action_type,
        "recipient_email": action.recipient_email,
        "status": status,
        "error": error_message,
    }
