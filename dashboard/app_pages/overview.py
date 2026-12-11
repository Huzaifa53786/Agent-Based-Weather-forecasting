from __future__ import annotations

import streamlit as st
from components import alert_is_current, freshness, metric_grid, page_header, selected_location
from data import events, forecasts

settings = st.session_state.agentweather_settings
registry = st.session_state.agentweather_registry
area_id = selected_location()
area = next(item for item in registry.locations if item.location_id == area_id)
page_header("Karachi Weather", f"24-hour point forecast for {area.name}")

records = forecasts(str(settings.database_path), area_id)
state, freshness_text = freshness(records)
if state == "stale":
    st.warning(f"Stale forecast data · {freshness_text}")
elif state == "unavailable":
    st.info("No forecast has been recorded for this area yet.")
else:
    st.success(f"Forecast data is current · {freshness_text}")

if records:
    target_time = records[0].get("target_time_utc")
    st.subheader(f"Forecast target · {target_time}")
    st.caption(
        "Each card is one point 24 hours after its origin. Provider forecasts and trained-model forecasts are labeled separately."
    )
    metric_grid(records)
else:
    st.markdown("### Forecast metrics")
    st.caption(
        "Temperature, precipitation, rain probability, humidity, UV, wind, and AQI will appear here after a data run."
    )
    st.code(
        "uv run agentweather workflow --run-type hourly --confirm-open-meteo-noncommercial-use",
        language="powershell",
    )

left, right = st.columns([1, 1])
with left:
    st.subheader("Alerts")
    alerts = [
        item
        for item in events(str(settings.database_path), "alert", 25)
        if item.get("location_id") == area_id
        and item.get("status") == "active"
        and alert_is_current(item)
    ]
    if alerts:
        for item in alerts:
            payload = item["payload"]
            st.warning(
                f"{payload.get('severity', 'Alert')} · {payload.get('metric')} "
                f"{payload.get('operator')} {payload.get('threshold')} {payload.get('unit')}"
            )
            st.caption(f"Rule {payload.get('rule_id')} · {payload.get('source_reference')}")
    else:
        st.info(
            "No active alert records. No approved threshold rules are configured, so this is not a safety clearance."
        )

with right:
    st.subheader("Latest report")
    reports = events(str(settings.database_path), "report", 100)
    report_event = next(
        (
            item
            for item in reports
            if any(
                section.get("location_id") == area_id
                for section in item.get("payload", {}).get("sections", [])
            )
        ),
        None,
    )
    if report_event:
        report = report_event["payload"]
        st.markdown(f"**{report.get('headline', 'Weather report')}**")
        st.write(report.get("summary", "No report summary is available."))
        st.caption(f"Generation mode: {report.get('generation_mode', 'unknown')}")
    else:
        st.info("A report for this area will be saved when you select it in the sidebar.")

st.divider()
st.caption(
    "Source resolution follows the returned Open-Meteo grid coordinates. AQI remains unavailable until licensed pollutant histories and station mapping are approved."
)
