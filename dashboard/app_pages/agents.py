from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from components import karachi_time, page_header
from data import events

settings = st.session_state.agentweather_settings
page_header("Agent activity", "Checkpointed workflow runs and safe operational summaries")
workflows = events(str(settings.database_path), "workflow", 100)
if not workflows:
    st.info("No workflow runs are stored yet.")
    st.code(
        "uv run agentweather workflow --run-type hourly --confirm-open-meteo-noncommercial-use",
        language="powershell",
    )
else:
    rows = [
        {
            "Run ID": item.get("run_id"),
            "Status": item.get("status"),
            "Time (PKT)": karachi_time(item.get("occurred_at_utc")),
            "Type": item["payload"].get("run_type"),
            "Forecast points": item["payload"].get("forecast_count"),
            "Alerts": item["payload"].get("alert_count"),
        }
        for item in workflows
    ]
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        use_container_width=True,
        alt="Recent workflow runs, their local time, status, forecasts, and alerts.",
    )
    for item in workflows[:10]:
        with st.expander(
            f"{item['payload'].get('run_type', 'Run')} · {item['status']} · {item['event_id'][:8]}"
        ):
            st.json(item["payload"].get("agent_status", {}))
            st.caption(f"Run ID: {item.get('run_id')} · Event ID: {item['event_id']}")

st.subheader("Recent agent events")
agent_events = [
    item
    for item in events(str(settings.database_path), limit=300)
    if item["event_type"].startswith("agent_") or item["event_type"] == "supervisor"
]
if agent_events:
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Component": item["event_type"],
                    "Status": item["status"],
                    "Time (PKT)": karachi_time(item["occurred_at_utc"]),
                    "Run ID": item.get("run_id"),
                    "Summary": json.dumps(item["payload"], sort_keys=True)[:240],
                }
                for item in agent_events
            ]
        ),
        hide_index=True,
        use_container_width=True,
        alt="Recent deterministic agent and supervisor activity with status and concise summaries.",
    )
else:
    st.info("No individual agent events have been recorded.")
