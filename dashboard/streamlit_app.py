"""Streamlit entry point for the local interactive AgentWeather dashboard."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
for import_path in (PROJECT_ROOT, PROJECT_ROOT / "src"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

from agentweather.agents.domain_agents import (  # noqa: E402
    alert_agent_node,
    forecast_agent_node,
    report_agent_node,
)
from agentweather.config import (  # noqa: E402
    ProjectSettings,
    load_location_registry,
)

st.set_page_config(
    page_title="AgentWeather · Karachi",
    page_icon=":material/partly_cloudy_day:",
    layout="wide",
)

try:
    settings = ProjectSettings.from_environment()
    registry = load_location_registry(settings.config_dir / "locations.toml")
except ValueError as exc:
    st.error(f"Configuration unavailable: {exc}")
    st.stop()

st.session_state["agentweather_settings"] = settings
st.session_state["agentweather_registry"] = registry


def _refresh_selected_area_forecast() -> None:
    """Refresh only the area the user just selected and save its report."""
    area_id = st.session_state["area_id"]
    try:
        origin = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        run_id = str(uuid4())
        state = {
            "run_id": run_id,
            "origin_time_utc": origin.isoformat(),
            "target_time_utc": (origin + timedelta(hours=24)).isoformat(),
            "location_ids": [area_id],
        }
        result_state = forecast_agent_node(state, registry, settings)
        result = result_state.get("forecast_summary", {})
        if result.get("status") == "failed":
            st.session_state["area_forecast_refresh"] = {
                "location_id": area_id,
                "status": "failed",
                "reason": result.get("reason", "Forecast agent failed"),
            }
            st.cache_data.clear()
            return
        result_state = alert_agent_node(result_state, settings)
        report_agent_node(result_state, settings)
        st.session_state["area_forecast_refresh"] = {
            "location_id": area_id,
            "available_count": result["available_count"],
            "forecast_count": result["forecast_count"],
            "status": (
                "complete"
                if result["available_count"] >= result["forecast_count"] - 1
                else "partial"
            ),
        }
        st.cache_data.clear()
    except Exception as exc:
        st.session_state["area_forecast_refresh"] = {
            "location_id": area_id,
            "status": "failed",
            "reason": f"{type(exc).__name__}: {exc}",
        }


st.sidebar.markdown("# AgentWeather")
st.sidebar.caption("Karachi · 24-hour weather outlook")
st.sidebar.selectbox(
    "Karachi area",
    options=[item.location_id for item in registry.locations],
    format_func=lambda area_id: next(
        item.name for item in registry.locations if item.location_id == area_id
    ),
    key="area_id",
    on_change=_refresh_selected_area_forecast,
)
st.sidebar.caption("Weather by Open-Meteo · air quality by CAMS Global via Open-Meteo")
st.sidebar.caption("Selecting an area fetches and saves a fresh forecast for that area.")
if st.sidebar.button("Refresh selected area now", use_container_width=True):
    _refresh_selected_area_forecast()
st.sidebar.caption("AQI uses a CAMS global model grid; it is not a station reading.")
refresh = st.session_state.get("area_forecast_refresh")
if refresh and refresh.get("location_id") == st.session_state["area_id"]:
    if refresh.get("status") == "complete":
        st.sidebar.success(
            f"Fresh forecast saved · {refresh['available_count']}/{refresh['forecast_count']} metrics"
        )
    elif refresh.get("status") == "partial":
        st.sidebar.warning(
            f"Forecast saved · {refresh['available_count']}/{refresh['forecast_count']} metrics; review source status."
        )
    else:
        st.sidebar.error(f"Forecast refresh failed · {refresh.get('reason', 'unknown error')}")

pages = {
    "Forecast": [
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "overview.py"),
            title="Overview",
            icon=":material/home:",
            help="Current 24-hour forecast summary, freshness, alerts, and the latest grounded report.",
        ),
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "forecasts.py"),
            title="Forecasts",
            icon=":material/partly_cloudy_day:",
            help="Inspect the selected area’s forecast points, historical context, and source lineage.",
        ),
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "reports.py"),
            title="Weather report",
            icon=":material/description:",
            help="Read deterministic summaries built only from persisted forecast and alert records.",
        ),
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "alerts.py"),
            title="Alerts",
            icon=":material/notifications:",
            help="Review source-cited deterministic alert rules and their forecast basis.",
        ),
    ],
    "Operations": [
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "agents.py"),
            title="Agent activity",
            icon=":material/account_tree:",
            help="Inspect supervisor and agent runs, completion state, and safe failure summaries.",
        ),
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "eda.py"),
            title="EDA & explanations",
            icon=":material/analytics:",
            help="Explore historical source coverage, missingness, model comparisons, and feature importance.",
        ),
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "drift.py"),
            title="Drift & models",
            icon=":material/model_training:",
            help="Review PSI checks, model registry versions, promotion evidence, and retraining safeguards.",
        ),
        st.Page(
            str(PROJECT_ROOT / "dashboard" / "app_pages" / "health.py"),
            title="System health",
            icon=":material/monitoring:",
            help="Check local storage, source availability, freshness, and the project’s remaining external gates.",
        ),
    ],
}
page = st.navigation(pages, position="sidebar")
page.run()
