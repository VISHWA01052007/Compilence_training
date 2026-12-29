from __future__ import annotations

import json
import os
from typing import Any

from openai import OpenAI

from agents.data_service import ComplianceAction


def generate_compliance_email(assignment: dict[str, Any], action: ComplianceAction) -> dict[str, str]:
    """
    Generate personalized email subject and body for reminders or escalations.
    Returns {"subject": ..., "body": ...}.
    """
    fallback = _fallback_email(assignment, action)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return fallback

    model = os.getenv("OPENAI_COMPLIANCE_MODEL", "gpt-4o-mini")
    client = OpenAI(api_key=api_key)

    context = {
        "action_type": action.action_type,
        "recipient_type": action.recipient_type,
        "recipient_name": action.recipient_name,
        "employee_name": assignment.get("employee_name"),
        "manager_name": assignment.get("manager_name"),
        "department_name": assignment.get("department_name"),
        "course_title": assignment.get("course_title"),
        "due_date": str(assignment.get("due_date")),
        "days_delta": action.days_delta,
    }

    system_prompt = (
        "You are an HR compliance communications assistant. "
        "Write clear, professional, concise training compliance emails. "
        "Do not invent policy deadlines or change the provided facts. "
        'Return strict JSON with keys "subject" and "body".'
    )

    try:
        response = client.chat.completions.create(
            model=model,
            temperature=0.2,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(context)},
            ],
        )
        content = response.choices[0].message.content or "{}"
        parsed = json.loads(content)
        subject = (parsed.get("subject") or "").strip()
        body = (parsed.get("body") or "").strip()
        if subject and body:
            return {"subject": subject, "body": body}
    except Exception:
        pass

    return fallback


def _fallback_email(assignment: dict[str, Any], action: ComplianceAction) -> dict[str, str]:
    course = assignment.get("course_title", "Mandatory Training")
    due_date = assignment.get("due_date")
    emp_name = assignment.get("employee_name", "Employee")
    dept = assignment.get("department_name") or "General"

    if action.action_type == "reminder_7d":
        return {
            "subject": f"Reminder: '{course}' due in 7 days ({due_date})",
            "body": (
                f"Hi {action.recipient_name},\n\n"
                f"This is a reminder that your mandatory training '{course}' is due on {due_date}.\n"
                "Please complete it ahead of the deadline.\n\n"
                "Thanks,\nHR Compliance"
            ),
        }
    if action.action_type == "reminder_1d":
        return {
            "subject": f"Final Reminder: '{course}' due tomorrow ({due_date})",
            "body": (
                f"Hi {action.recipient_name},\n\n"
                f"Your mandatory training '{course}' is due tomorrow ({due_date}). "
                "Please complete it as soon as possible.\n\n"
                "Thanks,\nHR Compliance"
            ),
        }
    if action.action_type == "overdue_1d":
        return {
            "subject": f"Overdue Notice: '{course}' was due {due_date}",
            "body": (
                f"Hi {action.recipient_name},\n\n"
                f"Your mandatory training '{course}' is now 1 day overdue (deadline: {due_date}). "
                "Please complete it immediately.\n\n"
                "Thanks,\nHR Compliance"
            ),
        }
    return {
        "subject": f"Escalation: {emp_name} overdue on '{course}' ({action.days_delta}d)",
        "body": (
            f"Hi {action.recipient_name},\n\n"
            f"{emp_name} ({dept}) has a mandatory training assignment '{course}' that is "
            f"{action.days_delta} days overdue (deadline: {due_date}).\n"
            "Automatic escalation has been logged for follow-up.\n\n"
            "Thanks,\nHR Compliance"
        ),
    }
