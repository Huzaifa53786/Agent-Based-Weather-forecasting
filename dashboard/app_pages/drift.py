from __future__ import annotations

import pandas as pd
import streamlit as st
from components import page_header
from data import events, models

settings = st.session_state.agentweather_settings
page_header("Drift & models", "Data-shift diagnostics, model versions, and retraining decisions")

model_rows = models(str(settings.database_path))
if model_rows:
    active = [item for item in model_rows if item["status"] == "active"]
    st.subheader("Active registry models")
    if active:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Target": item["target"],
                        "Model version": item["model_version"],
                        "Family": item["algorithm"],
                        "Validation MAE": item["evaluation"]
                        .get("validation_selected", {})
                        .get("mae"),
                        "Naive MAE": item["evaluation"]
                        .get("validation_naive_baseline", {})
                        .get("mae"),
                        "Promoted (UTC)": item["promoted_at_utc"],
                    }
                    for item in active
                ]
            ),
            hide_index=True,
            use_container_width=True,
            alt="Currently active weather models with validation results and promotion time.",
        )
    else:
        st.info("No trained candidate has passed the baseline and active-model promotion gate yet.")
else:
    st.info(
        "The local model registry is empty. Historical reanalysis data is available for experimental weather-model comparisons; those scores do not measure independent station accuracy."
    )
    st.code("uv run agentweather train --target temperature_c", language="powershell")

drift = events(str(settings.database_path), "data_drift", 50)
st.subheader("Data drift")
if drift:
    for event in drift[:5]:
        payload = event["payload"]
        st.markdown(f"**{event['status'].replace('_', ' ').title()}** · {event['occurred_at_utc']}")
        st.caption(
            f"PSI method: {payload.get('psi_method', 'unavailable')} · "
            f"Confirmed features: {payload.get('confirmed_drift_features', [])}"
        )
        feature_rows = payload.get("features", [])
        if feature_rows:
            st.dataframe(
                pd.DataFrame(feature_rows),
                hide_index=True,
                use_container_width=True,
                alt="Feature drift scores with reference and recent sample counts and thresholds.",
            )
else:
    st.info("No drift check has been recorded.")

st.subheader("Training and retraining decisions")
training = events(str(settings.database_path), "training", 50)
decisions = events(str(settings.database_path), "retraining_decision", 50)
if training:
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Status": item["status"],
                    "Time (UTC)": item["occurred_at_utc"],
                    "Run ID": item.get("run_id"),
                    "Target": item["payload"].get("target"),
                    "Model": item["payload"].get("model_version"),
                    "Reason": item["payload"].get("reason", ""),
                }
                for item in training
            ]
        ),
        hide_index=True,
        use_container_width=True,
        alt="Recent candidate training outcomes, model versions, and non-promotion reasons.",
    )
else:
    st.info("No candidate training run exists yet.")
if decisions:
    for event in decisions[:5]:
        st.caption(f"Retraining gate · {event['status']} · {event['payload'].get('reason')}")

st.warning(
    "Automatic drift training remains disabled until independent observation labels are available and the initial PSI and error thresholds are calibrated."
)
