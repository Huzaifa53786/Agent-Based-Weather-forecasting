from __future__ import annotations

import pandas as pd
import streamlit as st
from components import METRIC_LABELS, page_header, selected_location, source_chart
from data import events, models, weather

settings = st.session_state.agentweather_settings
page_header(
    "EDA & explanations",
    "Inspect source coverage and model evidence; feature importance is not causal.",
)
area_id = selected_location()
metric = st.selectbox(
    "Metric",
    options=[key for key in METRIC_LABELS if key != "aqi"],
    format_func=lambda key: METRIC_LABELS[key],
    key="eda_metric",
)
frame = weather(str(settings.database_path), area_id, metric)
if frame.empty:
    st.info("No persisted historical source rows are available for the selected metric.")
else:
    left, middle, right = st.columns(3)
    left.metric("Stored rows", f"{len(frame):,}")
    middle.metric("Missing values", f"{int(frame['value'].isna().sum()):,}")
    right.metric("Source products", str(frame["source_product"].nunique()))
    source_chart(frame, variable=metric)
    coverage = (
        frame.groupby(["source_product", "semantics"], dropna=False)
        .agg(
            rows=("value", "size"),
            missing=("value", lambda values: int(values.isna().sum())),
            first_utc=("event_time_utc", "min"),
            last_utc=("event_time_utc", "max"),
        )
        .reset_index()
    )
    st.dataframe(
        coverage,
        hide_index=True,
        use_container_width=True,
        alt="Stored record and missing value coverage by source product and data semantics.",
    )

st.subheader("Model-family comparisons")
selected_models = [item for item in models(str(settings.database_path)) if item["target"] == metric]
if not selected_models:
    st.info("No model runs are registered for this metric.")
else:
    score_rows = []
    for item in selected_models:
        evaluation = item["evaluation"]
        baseline = evaluation.get("validation_naive_baseline", {})
        candidate = evaluation.get("validation_selected", {})
        test = evaluation.get("protected_test", {})
        score_rows.append(
            {
                "Model version": item["model_version"],
                "Family": item["algorithm"],
                "Status": item["status"],
                "Validation MAE": candidate.get("mae"),
                "Naive MAE": baseline.get("mae"),
                "Protected test MAE": test.get("mae"),
                "Rows": evaluation.get("row_counts", {}),
                "Eligible": item["eligible"],
            }
        )
    st.info(
        "Eligible weather models are experimental local candidates trained and evaluated "
        "against ERA5 reanalysis labels. Their scores are not independent station-observation "
        "accuracy estimates. UV, rain probability, and AQI model training stay blocked "
        "until suitable observed labels and approvals are available."
    )
    st.dataframe(
        pd.DataFrame(score_rows),
        hide_index=True,
        use_container_width=True,
        alt="Chronological validation and protected test results compared with naive persistence.",
    )
    latest = selected_models[0]["evaluation"].get("explainability", {})
    st.markdown("**Permutation importance · latest registered run**")
    st.caption(latest.get("limitations", "No explanation limitation metadata is available."))
    important = latest.get("top_features", {})
    if important:
        importance_frame = pd.DataFrame(
            [{"Feature": key, "Importance": value} for key, value in important.items()]
        )
        st.dataframe(
            importance_frame,
            hide_index=True,
            use_container_width=True,
            alt="Validation-sample permutation importance by feature; values do not indicate causality.",
        )
    else:
        st.info("Feature importance is unavailable for this model run.")

st.subheader("Data quality")
drift_events = events(str(settings.database_path), "data_drift", 10)
if drift_events:
    st.caption(f"Recent data-quality and drift checks: {len(drift_events)}")
    st.write("Current drift and missingness diagnostics are available on Drift & Models.")
else:
    st.info("No data drift or quality check has been recorded.")
