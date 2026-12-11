"""Streamlit entry point for the public, read-only AgentWeather dashboard."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
for import_path in (PROJECT_ROOT, PROJECT_ROOT / "src"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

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
st.sidebar.markdown("# AgentWeather")
st.sidebar.caption("Karachi · 24-hour weather outlook")
st.sidebar.selectbox(
    "Karachi area",
    options=[item.location_id for item in registry.locations],
    format_func=lambda area_id: next(
        item.name for item in registry.locations if item.location_id == area_id
    ),
    key="area_id",
)
st.sidebar.caption("Weather source: Open-Meteo · attribution required")
st.sidebar.caption("AQI is unavailable until its station source and mapping are approved.")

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
