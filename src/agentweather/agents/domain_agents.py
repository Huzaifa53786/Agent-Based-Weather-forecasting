"""Deterministic agent implementations with auditable persisted outcomes."""

from __future__ import annotations

import operator
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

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
        selected_location_ids = set(state.get("location_ids", []))
        forecasts = latest_forecasts(settings.database_path)
        if selected_location_ids:
            forecasts = [
                forecast
                for forecast in forecasts
                if forecast["location_id"] in selected_location_ids
            ]
        alerts = []
        evaluations = []
        for forecast in forecasts:
            for rule in rules:
                if forecast["metric"] != rule.get("metric"):
                    continue
                value = forecast["value"]
                crossed = value is not None and _matches(float(value), rule)
                evaluation_status = (
                    "triggered"
                    if crossed
                    else ("unavailable" if value is None else "not_triggered")
                )
                evaluation = {
                    "rule_id": rule["id"],
                    "location_id": forecast["location_id"],
                    "forecast_id": forecast["forecast_id"],
                    "metric": forecast["metric"],
                    "value": value,
                    "unit": forecast["unit"],
                    "threshold": rule["threshold"],
                    "operator": rule["operator"],
                    "severity": rule["severity"],
                    "audience": rule["audience"],
                    "source_reference": rule["source_reference"],
                    "target_time_utc": forecast["target_time_utc"],
                    "source_time_utc": forecast.get("provenance", {}).get("source_time_utc"),
                    "source_offset_minutes": forecast.get("provenance", {}).get(
                        "target_offset_minutes"
                    ),
                    "explanation": rule["explanation"],
                    "evaluation_status": evaluation_status,
                    "reason": forecast.get("reason") if value is None else None,
                }
                evaluations.append(evaluation)
                record_event(
                    settings.database_path,
                    "alert_evaluation",
                    evaluation_status,
                    evaluation,
                    run_id=state["run_id"],
                    location_id=forecast["location_id"],
                )
                if crossed:
                    alerts.append(evaluation)
                    record_event(
                        settings.database_path,
                        "alert",
                        "active",
                        evaluation,
                        run_id=state["run_id"],
                        location_id=forecast["location_id"],
                    )
        summary = {
            "status": "active" if alerts else ("no_rule_triggered" if rules else "not_configured"),
            "rule_count": len(rules),
            "active_alert_count": len(alerts),
            "alerts": alerts,
            "evaluated_count": len(evaluations),
            "evaluations": evaluations,
            "explanation": (
                "No enabled alert thresholds are configured."
                if not rules
                else (
                    "Source-cited AQI and UV thresholds were evaluated against the latest "
                    "forecast ledger; notices are model-based, not official warnings."
                )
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
        selected = [row for row in forecasts if row["location_id"] in state.get("location_ids", [])]
        selected_forecast_ids = {row["forecast_id"] for row in selected}
        active_alert_events = [
            event
            for event in alert_events
            if event["status"] == "active"
            and event["payload"].get("forecast_id") in selected_forecast_ids
            and datetime.fromisoformat(
                event["payload"]["target_time_utc"].replace("Z", "+00:00")
            ).astimezone(UTC)
            > now
        ]
        alerts = [event["payload"] for event in active_alert_events]
        registry = _registry(settings)
        locations = {location.location_id: location.name for location in registry.locations}
        forecasts_by_location = {
            location_id: [row for row in selected if row["location_id"] == location_id]
            for location_id in state.get("location_ids", [])
        }
        available = [row for row in selected if row["value"] is not None]
        sections = []
        for location_id in state.get("location_ids", []):
            area_rows = forecasts_by_location.get(location_id, [])
            area_alerts = [alert for alert in alerts if alert.get("location_id") == location_id]
            paragraph = _weather_summary_paragraph(
                locations.get(location_id, location_id),
                area_rows,
                target_time_utc=state.get("target_time_utc"),
                timezone_name=registry.city.timezone,
                active_alerts=area_alerts,
            )
            sections.append(
                {
                    "location_id": location_id,
                    "location_name": locations.get(location_id, location_id),
                    "text": paragraph,
                    "forecast_ids": [row["forecast_id"] for row in area_rows],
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
            "summary": "\n\n".join(str(section["text"]) for section in sections),
            "sections": sections,
            "alert_refs": [event["event_id"] for event in active_alert_events[:50]],
            "aqi_note": (
                "The U.S. AQI is an Open-Meteo/CAMS Global model-grid estimate (about 45 km), "
                "not a station measurement."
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


def _weather_summary_paragraph(
    location_name: str,
    rows: list[dict[str, Any]],
    *,
    target_time_utc: str | None,
    timezone_name: str,
    active_alerts: list[dict[str, Any]],
) -> str:
    by_metric = {row["metric"]: row for row in rows}
    available = {key: row for key, row in by_metric.items() if row.get("value") is not None}
    if target_time_utc:
        target = datetime.fromisoformat(target_time_utc.replace("Z", "+00:00"))
        local_target = target.astimezone(ZoneInfo(timezone_name))
        target_text = local_target.strftime("%A, %d %b %Y at %I:%M %p").replace(" at 0", " at ")
        lead = f"For {location_name} at {target_text} PKT, "
    else:
        lead = f"For {location_name}, "
    if not available:
        return lead + "no validated forecast values were available in this run."

    conditions: list[str] = []
    temperature = available.get("temperature_c")
    if temperature:
        conditions.append(f"air temperature is forecast near {float(temperature['value']):.1f} °C")
    humidity = available.get("relative_humidity_pct")
    if humidity:
        conditions.append(f"relative humidity near {float(humidity['value']):.0f}%")
    wind_speed = available.get("wind_speed_m_s")
    if wind_speed:
        wind_text = f"winds near {float(wind_speed['value']):.1f} m/s"
        direction = available.get("wind_direction_deg")
        if direction:
            wind_text += f" from {_compass_direction(float(direction['value']))}"
        conditions.append(wind_text)

    precipitation = available.get("precipitation_mm")
    rain_chance = available.get("precipitation_probability_pct")
    if precipitation and rain_chance:
        conditions.append(
            f"rain chance is {float(rain_chance['value']):.0f}% with "
            f"{float(precipitation['value']):.1f} mm forecast"
        )
    elif precipitation:
        conditions.append(f"precipitation is forecast at {float(precipitation['value']):.1f} mm")
    elif rain_chance:
        conditions.append(f"rain chance is {float(rain_chance['value']):.0f}%")

    sentence = (
        lead + ", ".join(conditions) + "."
        if conditions
        else lead + "weather details are unavailable."
    )
    aqi = available.get("aqi")
    if aqi:
        index = round(float(aqi["value"]))
        provenance = aqi.get("provenance", {})
        metadata = provenance.get("source_metadata", {})
        drivers = metadata.get("aqi_driver_pollutants", "")
        pollutant_names = {
            "pm2_5": "PM2.5",
            "pm10": "PM10",
            "no2": "NO₂",
            "ozone": "ozone",
            "so2": "SO₂",
            "co": "CO",
        }
        driver_labels = [
            pollutant_names.get(driver, driver) for driver in drivers.split(",") if driver
        ]
        driver_text = f", led by {', '.join(driver_labels)}" if driver_labels else ""
        source_offset = provenance.get("target_offset_minutes", 0)
        step_text = "nearest CAMS step " if source_offset else ""
        sentence += (
            f" The {step_text}modeled U.S. AQI is {index} "
            f"({_aqi_category(index)}{driver_text})."
        )
    else:
        sentence += " A U.S. AQI estimate was unavailable for this target."
    uv = available.get("uv_index")
    if uv:
        uv_index = float(uv["value"])
        sentence += f" The UV Index is {uv_index:.1f} ({_uv_category(uv_index)})."
    if active_alerts:
        labels = ", ".join(
            f"{alert.get('severity', 'forecast notice')} for {alert.get('metric')}"
            for alert in active_alerts
        )
        sentence += f" Configured notices are active: {labels}."
    sentence += (
        " Weather values are provider forecasts; AQI is a gridded model estimate, "
        "not a station reading."
    )
    return sentence


def _aqi_category(index: int) -> str:
    if index <= 50:
        return "Good"
    if index <= 100:
        return "Moderate"
    if index <= 150:
        return "Unhealthy for Sensitive Groups"
    if index <= 200:
        return "Unhealthy"
    if index <= 300:
        return "Very Unhealthy"
    return "Hazardous"


def _uv_category(index: float) -> str:
    if index < 3:
        return "Low"
    if index < 6:
        return "Moderate"
    if index < 8:
        return "High"
    if index < 11:
        return "Very High"
    return "Extreme"


def _compass_direction(degrees: float) -> str:
    directions = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return directions[round(degrees / 45) % len(directions)]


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
