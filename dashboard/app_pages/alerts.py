from __future__ import annotations

import pandas as pd
import streamlit as st
from components import alert_is_current, karachi_time, page_header, selected_location
from data import events, forecasts

settings = st.session_state.agentweather_settings
registry = st.session_state.agentweather_registry
area_id = selected_location()
area = next(item for item in registry.locations if item.location_id == area_id)
page_header("Alerts", f"Deterministic rules for {area.name}")
condition_rows = forecasts(str(settings.database_path), area_id)
current_forecast_ids = {row["forecast_id"] for row in condition_rows}

alert_events = [
    item
    for item in events(str(settings.database_path), "alert", 500)
    if item.get("location_id") == area_id
    and item.get("status") == "active"
    and alert_is_current(item)
    and item.get("payload", {}).get("forecast_id") in current_forecast_ids
]
evaluation_events = [
    item
    for item in events(str(settings.database_path), "alert_evaluation", 500)
    if item.get("location_id") == area_id
    and item.get("payload", {}).get("forecast_id") in current_forecast_ids
]
latest_evaluations = {}
for item in evaluation_events:
    latest_evaluations.setdefault(item["payload"].get("rule_id"), item)

summary_columns = st.columns(3)
summary_columns[0].metric("Active notices", len(alert_events))
summary_columns[1].metric("Rules evaluated", len(latest_evaluations))
summary_columns[2].metric(
    "Unavailable checks",
    sum(item["status"] == "unavailable" for item in latest_evaluations.values()),
)

if not alert_events:
    if latest_evaluations:
        st.info("No configured threshold is crossed by the selected forecast.")
    else:
        st.info("No threshold checks are stored yet. Refresh this area to evaluate its forecast.")
    st.warning(
        "These are informational, model-based notices—not official warnings or a safety clearance."
    )
else:
    rows = []
    for event in alert_events:
        payload = event["payload"]
        rows.append(
            {
                "Severity": payload.get("severity"),
                "Metric": payload.get("metric"),
                "Forecast value": payload.get("value"),
                "Threshold": f"{payload.get('operator')} {payload.get('threshold')} {payload.get('unit')}",
                "Audience": payload.get("audience"),
                "Target time": karachi_time(payload.get("target_time_utc")),
                "Source offset (min)": payload.get("source_offset_minutes"),
                "Rule": payload.get("rule_id"),
                "Source": payload.get("source_reference"),
            }
        )
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        use_container_width=True,
        alt="Active alerts with forecast values, threshold sources, audiences, and target times.",
    )
    for event in alert_events:
        payload = event["payload"]
        with st.expander(
            f"{payload.get('severity')} · {payload.get('metric')} · {event['event_id'][:8]}"
        ):
            st.write(payload.get("explanation", "No explanation stored."))
            st.markdown(
                f"Source rule: [{payload.get('source_reference')}]({payload.get('source_reference')})"
            )
            st.write(f"Forecast record: {payload.get('forecast_id')}")

st.subheader("Threshold checks for this forecast")
if latest_evaluations:
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Metric": item["payload"].get("metric"),
                    "Forecast value": item["payload"].get("value"),
                    "Rule": item["payload"].get("rule_id"),
                    "Threshold": (
                        f"{item['payload'].get('operator')} "
                        f"{item['payload'].get('threshold')} {item['payload'].get('unit')}"
                    ),
                    "Result": item["status"].replace("_", " ").title(),
                    "Target (PKT)": karachi_time(item["payload"].get("target_time_utc")),
                    "Source offset (min)": item["payload"].get("source_offset_minutes"),
                }
                for item in latest_evaluations.values()
            ]
        ),
        hide_index=True,
        use_container_width=True,
        alt="Configured AQI and UV thresholds, values checked, and trigger status for the latest forecast.",
    )
else:
    st.info("Threshold results will appear after the selected area is refreshed.")

st.subheader("Latest forecast conditions · not an alert assessment")
if condition_rows:
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Metric": row["metric"],
                    "Forecast": row.get("value"),
                    "Unit": row["unit"],
                    "Status": row["status"].replace("_", " ").title(),
                    "Target (PKT)": karachi_time(row.get("target_time_utc")),
                }
                for row in condition_rows
            ]
        ),
        hide_index=True,
        use_container_width=True,
        alt="Forecast ledger values and source status. These values are not evaluated against alert thresholds.",
    )
else:
    st.info("Forecast conditions will appear after a forecast run for this area.")
