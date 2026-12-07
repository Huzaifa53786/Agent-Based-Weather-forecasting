from __future__ import annotations

import json
import math
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any, TypedDict

import pandas as pd
from dotenv import dotenv_values
from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
GROQ_MODEL = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL)


class AgentState(TypedDict, total=False):
    question: str
    weather_current: dict[str, Any]
    weather_forecast: list[dict[str, Any]]
    air_current: dict[str, Any]
    air_forecast: list[dict[str, Any]]
    weather_summary: str
    air_quality_summary: str
    final_answer: str
    weather_mode: str
    air_quality_mode: str
    coordinator_mode: str


def _groq_api_key() -> str | None:
    """Read the key from the repo .env, Streamlit secrets, or the environment."""
    local_key = dotenv_values(PROJECT_ROOT / ".env").get("GROQ_API_KEY")
    if local_key:
        return str(local_key)

    try:
        import streamlit as st

        streamlit_key = st.secrets.get("GROQ_API_KEY")
        if streamlit_key:
            return str(streamlit_key)
    except Exception:
        pass

    return os.getenv("GROQ_API_KEY")


def _json_safe(value: Any) -> Any:
    """Convert pandas, NumPy, and date values to JSON-compatible values."""
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]

    if value is None:
        return None

    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.isoformat()

    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except (TypeError, ValueError):
            pass

    if isinstance(value, float) and not math.isfinite(value):
        return None

    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    return value


def _records(value: Any) -> list[dict[str, Any]]:
    """Accept a DataFrame or a list of record dictionaries."""
    if value is None:
        return []

    if isinstance(value, pd.DataFrame):
        return _json_safe(value.to_dict(orient="records"))

    if isinstance(value, dict):
        return [_json_safe(value)]

    if isinstance(value, (list, tuple)):
        return [_json_safe(row) for row in value if isinstance(row, dict)]

    return []


def _number(data: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = data.get(key)
        try:
            result = float(value)
            if math.isfinite(result):
                return result
        except (TypeError, ValueError):
            continue
    return None


def _format(value: float | None, units: str = "") -> str:
    if value is None:
        return "unavailable"
    return f"{value:.1f}{units}"


def _weather_rules(state: AgentState) -> str:
    current = state.get("weather_current", {})
    forecast = state.get("weather_forecast", [])
    city = current.get("city", "the selected city")
    lines = [f"Weather for {city}:"]

    temp = _number(current, "temperature_2m_c", "T2M")
    humidity = _number(current, "relative_humidity_2m_pct", "RH2M")
    wind = _number(current, "wind_speed_10m_ms", "WS10M")
    precipitation = _number(current, "precipitation_mm", "PRECTOTCORR")
    direction = _number(current, "wind_direction_10m_deg", "WD10M")
    observed_at = current.get("timestamp_utc")

    if temp is not None:
        lines.append(f"Current temperature: {_format(temp, ' °C')}.")
    if humidity is not None:
        lines.append(f"Current relative humidity: {_format(humidity, '%')}.")
    if wind is not None:
        lines.append(f"Current wind speed: {_format(wind, ' m/s')}.")
    if direction is not None:
        lines.append(f"Current wind direction: {_format(direction, '°')}.")
    if precipitation is not None:
        lines.append(f"Current reported precipitation: {_format(precipitation, ' mm')}.")
    if observed_at:
        lines.append(f"Current conditions timestamp: {observed_at}.")

    forecast_temps = [
        _number(row, "temperature_2m_c", "T2M")
        for row in forecast
    ]
    forecast_temps = [value for value in forecast_temps if value is not None]

    if forecast_temps:
        lines.append(
            "Next-hourly forecast temperature range: "
            f"{min(forecast_temps):.1f} to {max(forecast_temps):.1f} °C."
        )

    wet_hours = 0
    for row in forecast:
        rain = _number(row, "precipitation_mm", "PRECTOTCORR")
        if rain is not None and rain > 0:
            wet_hours += 1

    if forecast:
        lines.append(
            f"Forecast rows received: {len(forecast)}; "
            f"rows with reported precipitation above zero: {wet_hours}."
        )

    if len(lines) == 1:
        lines.append("Current weather data is unavailable.")

    return "\n".join(lines)


def _air_quality_rules(state: AgentState) -> str:
    current = state.get("air_current", {})
    forecast = state.get("air_forecast", [])
    city = current.get("city", "the selected city")
    lines = [f"Air quality for {city}, at the configured monitoring station:"]

    usable_value = current.get("usable_as_current")
    if usable_value is None:
        usable = str(current.get("status", "")).lower() in {
            "fresh",
            "available",
            "usable",
        }
    else:
        usable = bool(usable_value)

    aqi = _number(
        current,
        "last_available_aqi_estimate",
        "aqi_estimate",
    )
    category = (
        current.get("last_available_aqi_category")
        or current.get("aqi_category")
    )
    pm25 = _number(
        current,
        "latest_pm25_ug_m3",
        "last_available_nowcast_pm25_ug_m3",
        "pm25_nowcast_ug_m3",
    )
    age = _number(current, "data_age_hours")

    if usable:
        lines.append("The latest station reading is marked usable as current.")
        if pm25 is not None:
            lines.append(f"Latest PM2.5 value: {_format(pm25, ' µg/m³')}.")
        if aqi is not None:
            label = f", category {category}" if category else ""
            lines.append(f"Latest available NowCast AQI: {aqi:.0f}{label}.")
    else:
        lines.append("The station reading is stale or unavailable as current.")
        if age is not None:
            lines.append(f"Age of the latest available data: {age:.1f} hours.")
        if aqi is not None:
            label = f", category {category}" if category else ""
            lines.append(f"Last available AQI, not current: {aqi:.0f}{label}.")

    available = [
        row for row in forecast
        if str(row.get("status", "available")).lower() == "available"
    ]
    if available:
        first = available[0]
        last = available[-1]
        first_aqi = _number(first, "aqi_estimate")
        last_aqi = _number(last, "aqi_estimate")
        first_category = first.get("aqi_category")
        last_category = last.get("aqi_category")

        if first_aqi is not None:
            label = f", {first_category}" if first_category else ""
            lines.append(
                f"First available forecast AQI estimate: {first_aqi:.0f}{label}."
            )
        if last_aqi is not None:
            label = f", {last_category}" if last_category else ""
            lines.append(
                f"Last available forecast AQI estimate: {last_aqi:.0f}{label}."
            )

        lines.append(
            "These are station-level persistence-based estimates, "
            "not an independently validated pollution forecast."
        )
    else:
        lines.append("No available future station AQI estimates were provided.")

    return "\n".join(lines)


def _ask_groq(
    role: str,
    question: str,
    evidence: str,
) -> tuple[str | None, str]:
    """Ask Groq; return no answer when a deterministic fallback is needed."""
    api_key = _groq_api_key()
    if not api_key:
        return None, "deterministic_rules"

    system_prompt = (
        "You are one specialist in a Karachi weather and air-quality assistant. "
        "Use only the supplied evidence. Do not invent measurements, causes, "
        "warnings, or predictions. Clearly distinguish current observations "
        "from forecasts and estimates. Keep the response concise. "
        "If the evidence does not answer the question, say so."
    )

    user_prompt = (
        f"Your specialist role: {role}\n\n"
        f"User question: {question}\n\n"
        f"Evidence supplied by the application:\n{evidence}"
    )

    try:
        model = ChatGroq(
            model=GROQ_MODEL,
            api_key=api_key,
            temperature=0,
            max_tokens=350,
            max_retries=1,
        )
        response = model.invoke(
            [
                ("system", system_prompt),
                ("human", user_prompt),
            ]
        )
        content = response.content

        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict)
            )

        answer = str(content).strip()
        if answer:
            return answer, "Groq"
    except Exception:
        # Do not expose API details or interrupt the dashboard.
        pass

    return None, "deterministic_fallback"


def _weather_agent(state: AgentState) -> dict[str, str]:
    fallback = _weather_rules(state)
    evidence = json.dumps(
        {
            "current": state.get("weather_current", {}),
            "forecast_summary": fallback,
        },
        ensure_ascii=False,
    )

    answer, mode = _ask_groq(
        role="Weather specialist",
        question=state.get("question", ""),
        evidence=evidence,
    )
    return {
        "weather_summary": answer or fallback,
        "weather_mode": mode,
    }


def _air_quality_agent(state: AgentState) -> dict[str, str]:
    fallback = _air_quality_rules(state)
    evidence = json.dumps(
        {
            "current": state.get("air_current", {}),
            "forecast_summary": fallback,
        },
        ensure_ascii=False,
    )

    answer, mode = _ask_groq(
        role="Air-quality specialist",
        question=state.get("question", ""),
        evidence=evidence,
    )
    return {
        "air_quality_summary": answer or fallback,
        "air_quality_mode": mode,
    }


def _coordinator(state: AgentState) -> dict[str, str]:
    weather = state.get("weather_summary", "Weather summary unavailable.")
    air_quality = state.get(
        "air_quality_summary",
        "Air-quality summary unavailable.",
    )

    # These summaries come directly from the supplied feed data.
    verified_weather = _weather_rules(state)
    verified_air_quality = _air_quality_rules(state)

    fallback = (
        f"Weather\n{verified_weather}\n\n"
        f"Air quality\n{verified_air_quality}"
    )

    evidence = json.dumps(
        {
            "verified_feed_summaries": {
                "weather": verified_weather,
                "air_quality": verified_air_quality,
            },
            "specialist_summaries": {
                "weather": weather,
                "air_quality": air_quality,
            },
        },
        ensure_ascii=False,
    )

    answer, mode = _ask_groq(
        role="Coordinator",
        question=state.get("question", ""),
        evidence=evidence,
    )

    # If weather forecast rows were supplied but Groq claims they were missing,
    # show the deterministic feed summaries instead.
    if answer and state.get("weather_forecast"):
        normalized_answer = " ".join(answer.casefold().split())
        missing_forecast_claims = (
            "no weather forecast",
            "no forecast data",
            "forecast data were not supplied",
            "forecast data was not supplied",
            "forecast data were not provided",
            "forecast data was not provided",
            "weather forecast is unavailable",
            "weather forecast data is unavailable",
        )

        if any(claim in normalized_answer for claim in missing_forecast_claims):
            answer = fallback
            mode = "deterministic_fallback"

    return {
        "final_answer": answer or fallback,
        "coordinator_mode": mode,
    }


def _build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("weather_agent", _weather_agent)
    graph.add_node("air_quality_agent", _air_quality_agent)
    graph.add_node("coordinator", _coordinator)

    graph.add_edge(START, "weather_agent")
    graph.add_edge(START, "air_quality_agent")
    graph.add_edge("weather_agent", "coordinator")
    graph.add_edge("air_quality_agent", "coordinator")
    graph.add_edge("coordinator", END)

    return graph.compile()


_AGENT_GRAPH = _build_graph()


def run_weather_agents(
    question: str,
    weather_current: dict[str, Any],
    weather_forecast: Any,
    air_current: dict[str, Any],
    air_forecast: Any,
) -> dict[str, Any]:
    """Run the specialist agents and coordinator for one user question."""
    state: AgentState = {
        "question": str(question).strip(),
        "weather_current": _json_safe(weather_current or {}),
        "weather_forecast": _records(weather_forecast),
        "air_current": _json_safe(air_current or {}),
        "air_forecast": _records(air_forecast),
    }

    result = _AGENT_GRAPH.invoke(state)

    modes = {
        "weather": result.get("weather_mode", "deterministic_rules"),
        "air_quality": result.get("air_quality_mode", "deterministic_rules"),
        "coordinator": result.get("coordinator_mode", "deterministic_rules"),
    }

    if all(mode == "Groq" for mode in modes.values()):
        provider_status = "Groq"
    elif any(mode == "Groq" for mode in modes.values()):
        provider_status = "Groq with deterministic fallback"
    else:
        provider_status = "deterministic fallback"

    return {
        "answer": result.get("final_answer", ""),
        "weather_summary": result.get("weather_summary", ""),
        "air_quality_summary": result.get("air_quality_summary", ""),
        "provider_status": provider_status,
        "model": GROQ_MODEL if any(mode == "Groq" for mode in modes.values()) else None,
        "agent_modes": modes,
        "fallback_used": any(mode != "Groq" for mode in modes.values()),
    }