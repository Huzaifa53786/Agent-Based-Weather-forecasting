from __future__ import annotations

import streamlit as st
from components import freshness, page_header
from data import events, forecasts, summary

settings = st.session_state.agentweather_settings
registry = st.session_state.agentweather_registry
page_header("System health", "Local service state, source freshness, and implementation gates")

database = summary(str(settings.database_path))
st.subheader("Local data store")
left, middle, right = st.columns(3)
left.metric("Weather rows", f"{database['weather_rows']:,}")
middle.metric("Areas with data", f"{database['locations']:,} / {len(registry.locations)}")
right.metric("Database mode", "Local SQLite")
st.caption(
    f"Weather coverage: {database.get('earliest_utc') or 'none'} → {database.get('latest_utc') or 'none'} · UTC"
)

st.subheader("Latest forecast freshness")
all_forecasts = forecasts(str(settings.database_path))
state, message = freshness(all_forecasts)
if state == "fresh":
    st.success(message)
elif state == "stale":
    st.warning(message)
else:
    st.info(message)

st.subheader("Recent operations")
for event_type in (
    "ingestion",
    "ingestion_forecast",
    "ingestion_air_quality",
    "workflow",
    "training",
    "report",
    "data_drift",
):
    records = events(str(settings.database_path), event_type, 1)
    status = records[0]["status"] if records else "not run"
    timestamp = records[0]["occurred_at_utc"] if records else "—"
    st.write(f"**{event_type.replace('_', ' ').title()}:** {status} · {timestamp}")

st.subheader("External gates")
gates = [
    (
        "AQI",
        "Area-level U.S. AQI forecast uses Open-Meteo's CAMS Global model grid; station-measured AQI is not configured.",
    ),
    (
        "Open-Meteo terms",
        "The free API is non-commercial and requires attribution; owner must verify current terms for the intended project use.",
    ),
    (
        "Hosted persistence",
        "Not configured. Local SQLite, local model files, and local checkpoints do not persist on GitHub hosted runners.",
    ),
    (
        "Public dashboard deployment",
        "Not deployed or verified. A read-only durable public data view still needs an approved hosting and storage design.",
    ),
    (
        "Drift-triggered training",
        "Disabled until independent observations provide matured labels and drift thresholds are calibrated.",
    ),
]
for title, detail in gates:
    st.markdown(f"**{title}:** {detail}")
st.caption("Configured locations: " + ", ".join(location.name for location in registry.locations))
