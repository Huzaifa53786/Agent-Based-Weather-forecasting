"""Deterministic agent implementations with auditable persisted outcomes."""

from __future__ import annotations

import operator
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

from agentweather.config import LocationRegistry, ProjectSettings
from agentweather.drift.monitor import check_data_drift, decision_for_database
from agentweather.models.training import train_target
from agentweather.pipeline.forecasting import run_forecast_agent
from agentweather.storage.sqlite import latest_forecasts, list_events, record_event


class AgentWeatherState(TypedDict, total=False):
    """Bounded, versioned graph state; durable records hold detailed payloads."""

    schema_version: int
    run_id: str
    run_type: str
    city_id: str
    location_ids: list[str]
    origin_time_utc: str
    target_time_utc: str
    route: str
    agent_status: dict[str, str]
    forecast_summary: dict[str, Any]
    alert_summary: dict[str, Any]
    drift_summary: dict[str, Any]
    training_summary: dict[str, Any]
    report_summary: dict[str, Any]
    errors: list[str]


def forecast_agent_node(
    state: AgentWeatherState,
    registry: LocationRegistry,
    settings: ProjectSettings,
) -> AgentWeatherState:
    run_id = state["run_id"]
    try:
        origin = datetime.fromisoformat(state["origin_time_utc"])
        summary = run_forecast_agent(
            registry,
            settings.database_path,
            origin_utc=origin,
            run_id=run_id,
            fetch_live=True,
            location_ids=tuple(state.get("location_ids", [])) or None,
        )
        status = "complete" if summary["unavailable_count"] == 0 else "partial"
    except Exception as exc:
        summary = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        status = "failed"
    return _agent_update(state, "forecast", status, "forecast", summary, settings.database_path)


def alert_agent_node(state: AgentWeatherState, settings: ProjectSettings) -> AgentWeatherState:
    config_path = settings.config_dir / "alert_rules.toml"
    rules: list[dict[str, Any]] = []
    try:
        with config_path.open("rb") as file:
            raw = tomllib.load(file)
        candidate_rules = raw.get("rules", [])
        if not isinstance(candidate_rules, list):
            raise ValueError("alert_rules.toml rules must be an array")
        rules = [rule for rule in candidate_rules if isinstance(rule, dict) and rule.get("enabled")]
        forecasts = latest_forecasts(settings.database_path)
        alerts = []
        for forecast in forecasts:
            for rule in rules:
                if forecast["metric"] != rule.get("metric") or forecast["value"] is None:
                    continue
                if _matches(float(forecast["value"]), rule):
                    alerts.append(
                        {
                            "rule_id": rule["id"],
                            "location_id": forecast["location_id"],
                            "forecast_id": forecast["forecast_id"],
                            "metric": forecast["metric"],
                            "value": forecast["value"],
                            "unit": forecast["unit"],
                            "threshold": rule["threshold"],
                            "operator": rule["operator"],
                            "severity": rule["severity"],
                            "audience": rule["audience"],
                            "source_reference": rule["source_reference"],
                            "target_time_utc": forecast["target_time_utc"],
                            "explanation": rule["explanation"],
                        }
                    )
                    record_event(
                        settings.database_path,
                        "alert",
                        "active",
                        alerts[-1],
                        run_id=state["run_id"],
                        location_id=forecast["location_id"],
                    )
        summary = {
            "status": "active" if alerts else ("no_rule_triggered" if rules else "not_configured"),
            "rule_count": len(rules),
            "active_alert_count": len(alerts),
            "alerts": alerts,
            "explanation": (
                "No approved alert rules are configured; this is not a safety clearance."
                if not rules
                else "Only configured, source-cited deterministic rules were evaluated."
            ),
        }
        status = "complete"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        summary = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        status = "failed"
    return _agent_update(state, "alert", status, "alerts", summary, settings.database_path)


def drift_agent_node(
    state: AgentWeatherState,
    settings: ProjectSettings,
) -> AgentWeatherState:
    try:
        drift = check_data_drift(settings.database_path)
        confirmed = bool(drift.get("confirmed_drift_features"))
        training_events = [
            event
            for event in list_events(settings.database_path, event_type="training", limit=500)
            if event["status"] in {"active", "complete", "promoted"}
        ]
        decision = decision_for_database(
            settings.database_path,
            confirmed_drift=confirmed,
            matured_count=0,
            automatic_enabled=settings.automatic_drift_retraining_enabled,
            reference_available=bool(training_events),
            training_active=False,
        )
        summary = {
            **drift,
            "retraining_requested": decision.requested,
            "retraining_reason": decision.reason,
            "retraining_safeguards": dict(decision.safeguards),
            "retraining_mode": "candidate-only; no promotion without the daily comparison gate",
        }
        status = str(drift["status"])
    except Exception as exc:
        summary = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        status = "failed"
    return _agent_update(state, "drift", status, "drift", summary, settings.database_path)


def report_agent_node(state: AgentWeatherState, settings: ProjectSettings) -> AgentWeatherState:
    try:
        forecasts = latest_forecasts(settings.database_path)
        alert_events = list_events(settings.database_path, event_type="alert", limit=500)
        now = datetime.now(UTC)
        active_alert_events = [
            event
            for event in alert_events
            if event["status"] == "active"
            and datetime.fromisoformat(
                event["payload"]["target_time_utc"].replace("Z", "+00:00")
            ).astimezone(UTC)
            > now
        ]
        alerts = [event["payload"] for event in active_alert_events]
        selected = [row for row in forecasts if row["location_id"] in state.get("location_ids", [])]
        available = [row for row in selected if row["value"] is not None]
        locations = {
            location.location_id: location.name for location in _registry(settings).locations
        }
        sections = []
        for location_id in state.get("location_ids", []):
            facts = [row for row in available if row["location_id"] == location_id]
            names = [
                f"{row['metric']}: {row['value']} {row['unit']} ({row['status']})" for row in facts
            ]
            sections.append(
                {
                    "location_id": location_id,
                    "location_name": locations.get(location_id, location_id),
                    "text": "; ".join(names)
                    if names
                    else "No validated forecast values are available.",
                    "forecast_ids": [row["forecast_id"] for row in facts],
                }
            )
        report = {
            "report_time_utc": datetime.now(UTC).isoformat(),
            "target_time_utc": state.get("target_time_utc"),
            "generation_mode": "deterministic_template",
            "headline": (
                f"{sections[0]['location_name']} weather forecast summary"
                if len(sections) == 1
                else "Karachi forecast summary"
            ),
            "summary": (
                f"{len(available)} of {len(selected)} recorded metric points are available. "
                f"{len(alerts)} stored alert records are referenced."
            ),
            "sections": sections,
            "alert_refs": [event["event_id"] for event in active_alert_events[:50]],
            "aqi_note": (
                "AQI is unavailable until the pollutant source and station mapping are approved."
            ),
            "recommendations": [],
            "raw_measurements_in_report": False,
        }
        record_event(
            settings.database_path,
            "report",
            "complete" if available else "partial",
            report,
            run_id=state["run_id"],
        )
        status = "complete" if available else "partial"
    except Exception as exc:
        report = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        status = "failed"
    return _agent_update(state, "report", status, "report", report, settings.database_path)


def training_agent_node(
    state: AgentWeatherState,
    registry: LocationRegistry,
    settings: ProjectSettings,
) -> AgentWeatherState:
    results = []
    for target in (
        "temperature_c",
        "precipitation_mm",
        "precipitation_probability_pct",
        "relative_humidity_pct",
        "uv_index",
        "wind_speed_m_s",
        "wind_direction_deg",
        "aqi",
    ):
        try:
            results.append(train_target(registry, settings.database_path, target))
        except Exception as exc:
            results.append(
                {"target": target, "status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
            )
    succeeded = sum(item["status"] in {"active", "rejected"} for item in results)
    summary = {
        "targets": results,
        "target_count": len(results),
        "completed_count": succeeded,
        "failed_count": sum(item["status"] == "failed" for item in results),
    }
    status = "partial" if succeeded < len(results) else "complete"
    return _agent_update(state, "training", status, "training", summary, settings.database_path)


def _agent_update(
    state: AgentWeatherState,
    agent: str,
    status: str,
    event_type: str,
    summary: dict[str, Any],
    database_path: Path,
) -> AgentWeatherState:
    record_event(database_path, f"agent_{event_type}", status, summary, run_id=state["run_id"])
    statuses = {**state.get("agent_status", {}), agent: status}
    update: AgentWeatherState = {**state, "agent_status": statuses}
    if event_type == "forecast":
        update["forecast_summary"] = summary
    elif event_type == "alerts":
        update["alert_summary"] = summary
    elif event_type == "drift":
        update["drift_summary"] = summary
    elif event_type == "training":
        update["training_summary"] = summary
    else:
        update["report_summary"] = summary
    return update


def _matches(value: float, rule: dict[str, Any]) -> bool:
    operations = {
        ">=": operator.ge,
        ">": operator.gt,
        "<=": operator.le,
        "<": operator.lt,
    }
    operation = operations.get(str(rule.get("operator")))
    if operation is None:
        raise ValueError(f"Unsupported alert operator: {rule.get('operator')}")
    return bool(operation(value, float(rule["threshold"])))


def _registry(settings: ProjectSettings) -> LocationRegistry:
    from agentweather.config import load_location_registry

    return load_location_registry(settings.config_dir / "locations.toml")
