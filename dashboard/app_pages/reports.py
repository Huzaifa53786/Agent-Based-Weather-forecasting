from __future__ import annotations

import streamlit as st
from components import karachi_time, page_header, selected_location
from data import events

settings = st.session_state.agentweather_settings
page_header("Weather report", "Deterministic summaries built from persisted forecast facts")
area_id = selected_location()
reports = events(str(settings.database_path), "report", 100)
if not reports:
    st.info(
        "No report record is available yet. Changing the selected area fetches a forecast and saves a deterministic report."
    )
    st.code(
        "uv run agentweather workflow --run-type hourly --confirm-open-meteo-noncommercial-use",
        language="powershell",
    )
    st.stop()

area_reports = []
for event in reports:
    payload = event["payload"]
    sections = [
        section for section in payload.get("sections", []) if section.get("location_id") == area_id
    ]
    if sections:
        area_reports.append((event, payload, sections))
if not area_reports:
    st.info("No report section exists for the selected area.")
    st.stop()

event, report, sections = area_reports[0]
st.markdown(f"## {report.get('headline', 'Weather report')}")
st.write(report.get("summary", "No summary is available."))
st.caption(
    f"Generated {karachi_time(report.get('report_time_utc'))} · "
    f"Mode: {report.get('generation_mode', 'unknown')} · "
    f"Workflow status: {event.get('status', 'unknown')}"
)
for section in sections:
    st.subheader(section.get("location_name", area_id))
    st.write(section.get("text", "No validated forecast values are available."))
st.info(report.get("aqi_note", "AQI status not reported."))
st.caption(
    "The report contains no generated advice. It preserves the values and source states from the forecast ledger."
)

with st.expander("Report record references"):
    st.write(f"Report event: {event['event_id']}")
    st.write(f"Target UTC: {report.get('target_time_utc', 'Unavailable')}")
    st.write(f"Forecast record references: {sections[0].get('forecast_ids', [])}")
