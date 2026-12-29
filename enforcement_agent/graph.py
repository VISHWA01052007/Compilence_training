from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.engine import Engine

from agents.ai_service import generate_compliance_email
from agents.data_service import (
    ComplianceAction,
    evaluate_compliance_rule,
    fetch_active_assignments,
)
from agents.notification_service import deliver_and_log_action


class ComplianceState(TypedDict):
    run_id: str
    trigger_source: str  # "scheduler" | "hr_manual"
    as_of_date: date
    assignments: list[dict[str, Any]]
    planned_actions: list[tuple[dict[str, Any], ComplianceAction]]
    results: list[dict[str, Any]]
    summary: dict[str, Any]


def build_compliance_graph(engine: Engine):
    def fetch_node(state: ComplianceState) -> dict[str, Any]:
        assignments = fetch_active_assignments(engine, as_of_date=state["as_of_date"])
        return {"assignments": assignments}

    def evaluate_node(state: ComplianceState) -> dict[str, Any]:
        planned: list[tuple[dict[str, Any], ComplianceAction]] = []
        for assignment in state["assignments"]:
            action = evaluate_compliance_rule(
                assignment=assignment,
                engine=engine,
                as_of_date=state["as_of_date"],
            )
            if action is not None:
                planned.append((assignment, action))
        return {"planned_actions": planned}

    def execute_node(state: ComplianceState) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        for assignment, action in state["planned_actions"]:
            email_content = generate_compliance_email(assignment, action)
            outcome = deliver_and_log_action(
                engine=engine,
                run_id=state["run_id"],
                assignment=assignment,
                action=action,
                email_content=email_content,
            )
            results.append(outcome)
        return {"results": results}

    def summarize_node(state: ComplianceState) -> dict[str, Any]:
        results = state["results"]
        sent_count = sum(1 for r in results if r["status"] == "sent")
        failed_count = sum(1 for r in results if r["status"] == "failed")
        escalations_count = sum(1 for r in results if r["action_type"] == "escalation_7d")

        summary = {
            "run_id": state["run_id"],
            "trigger_source": state["trigger_source"],
            "as_of_date": state["as_of_date"].isoformat(),
            "assignments_evaluated": len(state["assignments"]),
            "actions_triggered": len(results),
            "sent": sent_count,
            "failed": failed_count,
            "escalations": escalations_count,
        }
        return {"summary": summary}

    builder = StateGraph(ComplianceState)
    builder.add_node("fetch_assignments", fetch_node)
    builder.add_node("evaluate_rules", evaluate_node)
    builder.add_node("execute_notifications", execute_node)
    builder.add_node("summarize", summarize_node)

    builder.add_edge(START, "fetch_assignments")
    builder.add_edge("fetch_assignments", "evaluate_rules")
    builder.add_edge("evaluate_rules", "execute_notifications")
    builder.add_edge("execute_notifications", "summarize")
    builder.add_edge("summarize", END)

    return builder.compile()


def run_compliance_enforcement(
    engine: Engine,
    trigger_source: str = "hr_manual",
    as_of_date: Optional[date] = None,
) -> dict[str, Any]:
    """Entrypoint called by both APScheduler and FastAPI manual HR trigger."""
    graph = build_compliance_graph(engine)
    initial_state: ComplianceState = {
        "run_id": str(uuid.uuid4()),
        "trigger_source": trigger_source,
        "as_of_date": as_of_date or datetime.now(timezone.utc).date(),
        "assignments": [],
        "planned_actions": [],
        "results": [],
        "summary": {},
    }
    final_state = graph.invoke(initial_state)
    return {
        "summary": final_state["summary"],
        "results": final_state["results"],
    }
