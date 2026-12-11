from __future__ import annotations

import pandas as pd
import streamlit as st
from components import (
    METRIC_LABELS,
    karachi_time,
    metric_grid,
    page_header,
    selected_location,
    source_chart,
)
from data import forecasts, weather

settings = st.session_state.agentweather_settings
registry = st.session_state.agentweather_registry
area_id = selected_location()
area = next(item for item in registry.locations if item.location_id == area_id)
page_header("Forecasts", f"Source context and forecast ledger for {area.name}")

records = forecasts(str(settings.database_path), area_id)
if records:
    origin = records[0].get("origin_time_utc")
    target = records[0].get("target_time_utc")
    st.markdown(f"**Origin:** {karachi_time(origin)}  ·  **Target:** {karachi_time(target)}")
    st.caption(f"UTC origin: {origin} · UTC target: {target}")
    metric_grid(records)
else:
    st.info(
        "No forecast points are stored for this area yet. Change the area in the sidebar to fetch it."
    )

st.subheader("Historical source context")
metric = st.selectbox(
    "Metric for historical context",
    options=["temperature_c", *(key for key in METRIC_LABELS if key != "temperature_c")],
    format_func=lambda key: METRIC_LABELS[key],
    key="forecast_context_metric",
)
frame = weather(str(settings.database_path), area_id, metric)
source_chart(frame, variable=metric)

st.subheader("Data lineage")
lineage = []
for row in records:
    provenance = row.get("provenance", {})
    lineage.append(
        {
            "Metric": METRIC_LABELS.get(row["metric"], row["metric"]),
            "Status": row["status"].replace("_", " ").title(),
            "Source": row.get("source_id") or "Unavailable",
            "Source product": provenance.get("source_product", "Unavailable"),
            "Semantics": provenance.get(
                "semantics", "model estimate" if row.get("model_version") else "Unavailable"
            ),
            "Grid latitude": provenance.get("grid_latitude"),
            "Grid longitude": provenance.get("grid_longitude"),
            "Source valid time (UTC)": provenance.get("source_time_utc"),
            "Source offset (minutes)": provenance.get("target_offset_minutes"),
            "Model version": row.get("model_version") or "—",
            "Created (UTC)": row.get("created_at_utc"),
            "Reason": row.get("reason") or "",
        }
    )
st.dataframe(
    pd.DataFrame(lineage),
    hide_index=True,
    use_container_width=True,
    alt="Forecast source, target time, model version, grid coordinates, and unavailable reasons by metric.",
)
st.caption(
    "Historical charts are separate from the one-point +24-hour forecast. Weather and AQI values are gridded model forecasts, not station observations. AQI also records its pollutant-specific sub-indices, selected grid coordinates, and CAMS source-time offset."
)
