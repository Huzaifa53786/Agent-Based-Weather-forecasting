"""Deterministic supervisor graph for hourly, daily, and drift runs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from agentweather.agents.domain_agents import (
    AgentWeatherState,
    alert_agent_node,
    drift_agent_node,
    forecast_agent_node,
    report_agent_node,
    training_agent_node,
)
from agentweather.config import LocationRegistry, ProjectSettings
from agentweather.storage.sqlite import record_event


def run_workflow(
    registry: LocationRegistry,
    settings: ProjectSettings,
    *,
    run_type: str,
    origin_utc: datetime | None = None,
) -> dict[str, Any]:
    """Run one checkpointed graph using a stable interval-based execution key."""
    allowed = {"hourly", "daily", "drift_training", "manual_recovery"}
    if run_type not in allowed:
        raise ValueError(f"run_type must be one of {sorted(allowed)}")
    origin = (
        (origin_utc or datetime.now(UTC)).astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    )
    run_id = str(
        uuid5(
            NAMESPACE_URL, f"agentweather:{run_type}:{registry.city.city_id}:{origin.isoformat()}"
        )
    )
    target_time = (
        origin.isoformat() if run_type == "daily" else ((origin + timedelta(hours=24)).isoformat())
    )
    initial: AgentWeatherState = {
        "schema_version": 1,
        "run_id": run_id,
        "run_type": run_type,
        "city_id": registry.city.city_id,
        "location_ids": [item.location_id for item in registry.locations],
        "origin_time_utc": origin.isoformat(),
        "target_time_utc": target_time,
        "agent_status": {"supervisor": "running"},
        "errors": [],
    }

    graph = StateGraph(AgentWeatherState)

    def supervisor(state: AgentWeatherState) -> AgentWeatherState:
        route = {
            "hourly": "forecast",
            "manual_recovery": "forecast",
            "daily": "training",
            "drift_training": "drift",
        }[state["run_type"]]
        status = {**state.get("agent_status", {}), "supervisor": f"routed_{route}"}
        record_event(
            settings.database_path,
            "supervisor",
            "complete",
            {"run_type": state["run_type"], "route": route, "schema_version": 1},
            run_id=state["run_id"],
        )
        return {**state, "route": route, "agent_status": status}

    graph.add_node("supervisor", supervisor)
    graph.add_node(
        "forecast",
        lambda state: forecast_agent_node(state, registry, settings),
    )
    graph.add_node("alerts", lambda state: alert_agent_node(state, settings))
    graph.add_node("drift", lambda state: drift_agent_node(state, settings))
    graph.add_node("daily_training", lambda state: training_agent_node(state, registry, settings))
    graph.add_node("drift_training", lambda state: training_agent_node(state, registry, settings))
    graph.add_node("report", lambda state: report_agent_node(state, settings))
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda state: state["route"],
        {"forecast": "forecast", "training": "daily_training", "drift": "drift"},
    )
    graph.add_edge("forecast", "alerts")
    graph.add_edge("alerts", "drift")
    graph.add_conditional_edges(
        "drift",
        lambda state: (
            "candidate_training"
            if state.get("drift_summary", {}).get("retraining_requested")
            else (
                "report"
                if state.get("run_type") in {"hourly", "manual_recovery"}
                or state.get("alert_summary", {}).get("active_alert_count", 0)
                else "end"
            )
        ),
        {"candidate_training": "drift_training", "report": "report", "end": END},
    )
    graph.add_edge("daily_training", "report")
    graph.add_edge("drift_training", END)
    graph.add_edge("report", END)
    with SqliteSaver.from_conn_string(str(settings.database_path)) as checkpointer:
        checkpointer.setup()
        workflow = graph.compile(checkpointer=checkpointer)
        result = workflow.invoke(
            initial,
            {"configurable": {"thread_id": run_id}},
        )
    result_status = (
        "partial"
        if any(
            status in {"failed", "partial"} for status in result.get("agent_status", {}).values()
        )
        else "complete"
    )
    record_event(
        settings.database_path,
        "workflow",
        result_status,
        {
            "run_type": run_type,
            "agent_status": result.get("agent_status", {}),
            "forecast_count": result.get("forecast_summary", {}).get("forecast_count"),
            "alert_count": result.get("alert_summary", {}).get("active_alert_count"),
        },
        run_id=run_id,
    )
    return result
