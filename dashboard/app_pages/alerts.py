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

alert_events = [
    item
    for item in events(str(settings.database_path), "alert", 500)
    if item.get("location_id") == area_id
    and item.get("status") == "active"
    and alert_is_current(item)
]
if not alert_events:
    st.info("No active alert records exist for this area.")
    st.warning(
        "No approved threshold rules are configured. This does not mean that conditions are safe."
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

st.subheader("Latest forecast conditions · not an alert assessment")
condition_rows = forecasts(str(settings.database_path), area_id)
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
