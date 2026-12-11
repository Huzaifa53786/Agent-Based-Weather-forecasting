"""Versioned PSI checks and conservative drift retraining safeguards."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from agentweather.pipeline.ingestion import FORECAST_VARIABLES
from agentweather.storage.sqlite import list_events, read_weather_rows, record_event

MIN_REFERENCE_SAMPLES = 500
MIN_LIVE_SAMPLES = 100
PSI_TRIGGER = 0.20
MODEL_ERROR_MULTIPLIER = 1.25
MIN_MATURED_SAMPLES = 100
RETRAIN_COOLDOWN = timedelta(hours=24)
RETRAIN_MAX_DAILY = 1


@dataclass(frozen=True, slots=True)
class RetrainDecision:
    requested: bool
    reason: str
    safeguards: Mapping[str, bool]


def should_retrain(
    *,
    confirmed_drift: bool,
    matured_count: int,
    last_triggered_at_utc: datetime | None,
    runs_today: int,
    training_active: bool,
    automatic_enabled: bool,
    reference_available: bool,
) -> RetrainDecision:
    """Apply the approved cooldown, daily cap, sample, run, and enablement gates."""
    now = datetime.now(UTC)
    cooldown_ok = last_triggered_at_utc is None or now - last_triggered_at_utc >= RETRAIN_COOLDOWN
    checks = {
        "confirmed_drift": confirmed_drift,
        "minimum_matured_samples": matured_count >= MIN_MATURED_SAMPLES,
        "cooldown_elapsed": cooldown_ok,
        "daily_cap_available": runs_today < RETRAIN_MAX_DAILY,
        "no_training_run_active": not training_active,
        "automatic_retraining_enabled": automatic_enabled,
        "validation_reference_available": reference_available,
    }
    requested = all(checks.values())
    failed = [key for key, passed in checks.items() if not passed]
    return RetrainDecision(
        requested=requested,
        reason="All safeguards passed" if requested else "Suppressed: " + ", ".join(failed),
        safeguards=checks,
    )


def check_data_drift(database_path: Path, *, now_utc: datetime | None = None) -> dict[str, object]:
    """Compare recent non-forecast weather records with a fixed prior window."""
    now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    reference_start = now - timedelta(days=187)
    rows = read_weather_rows(
        database_path,
        start_utc=reference_start,
        variables=FORECAST_VARIABLES,
    )
    frame = pd.DataFrame(
        rows,
        columns=["event_time_utc", "value", "variable", "semantics"],
    )
    feature_events: list[dict[str, object]] = []
    if frame.empty:
        result: dict[str, object] = {
            "status": "insufficient_data",
            "reason": "No weather records are stored.",
            "features": feature_events,
        }
        record_event(database_path, "data_drift", "insufficient_data", result)
        return result
    frame["event_time_utc"] = pd.to_datetime(frame["event_time_utc"], utc=True)
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    # Provider forecast trajectories are not observations and do not count as
    # matured live evidence for retraining.
    frame = frame[frame["semantics"].isin({"reanalysis", "historical_forecast"})]
    reference_end = now - timedelta(days=7)
    live_start = now - timedelta(days=7)
    prior = list_events(database_path, event_type="data_drift", limit=500)
    prior_scores: dict[str, float] = {}
    prior_cutoff = pd.Timestamp(now - timedelta(days=2))
    for event in prior:
        if pd.to_datetime(event["occurred_at_utc"], utc=True) < prior_cutoff:
            continue
        for feature in event["payload"].get("features", []):
            if (
                feature.get("status") in {"drift_pending", "drift_confirmed"}
                and float(feature.get("psi", 0.0)) >= PSI_TRIGGER
            ):
                prior_scores[str(feature["feature"])] = float(feature["psi"])
    for variable in FORECAST_VARIABLES:
        selected = frame[frame["variable"] == variable]
        reference = (
            selected.loc[
                selected["event_time_utc"].between(reference_start, reference_end), "value"
            ]
            .dropna()
            .to_numpy(dtype=float)
        )
        live = (
            selected.loc[selected["event_time_utc"] >= live_start, "value"]
            .dropna()
            .to_numpy(dtype=float)
        )
        if len(reference) < MIN_REFERENCE_SAMPLES or len(live) < MIN_LIVE_SAMPLES:
            feature_events.append(
                {
                    "feature": variable,
                    "status": "insufficient_samples",
                    "reference_count": int(len(reference)),
                    "live_count": int(len(live)),
                    "required_reference": MIN_REFERENCE_SAMPLES,
                    "required_live": MIN_LIVE_SAMPLES,
                }
            )
            continue
        score = _population_stability_index(reference, live)
        confirmed = score >= PSI_TRIGGER and variable in prior_scores
        feature_events.append(
            {
                "feature": variable,
                "status": "drift_confirmed"
                if confirmed
                else ("drift_pending" if score >= PSI_TRIGGER else "stable"),
                "psi": round(score, 6),
                "threshold": PSI_TRIGGER,
                "reference_count": int(len(reference)),
                "live_count": int(len(live)),
                "window_start_utc": live_start.isoformat(),
                "window_end_utc": now.isoformat(),
                "previous_drift_check": variable in prior_scores,
            }
        )
    confirmed_features = [
        event["feature"] for event in feature_events if event["status"] == "drift_confirmed"
    ]
    state = (
        "drift_detected"
        if confirmed_features
        else (
            "insufficient_samples"
            if all(event["status"] == "insufficient_samples" for event in feature_events)
            else "checked"
        )
    )
    result = {
        "status": state,
        "psi_method": "fixed reference quantile bins",
        "reference_window_start_utc": reference_start.isoformat(),
        "reference_window_end_utc": reference_end.isoformat(),
        "live_window_start_utc": live_start.isoformat(),
        "live_window_end_utc": now.isoformat(),
        "confirmed_drift_features": confirmed_features,
        "model_error_status": "unavailable_until_independent_observation_labels_are_ingested",
        "model_error_note": (
            "Current persisted weather targets are reanalysis or historical forecast products, "
            "not independent station observations; they cannot activate error-triggered training."
        ),
        "features": feature_events,
        "thresholds_status": (
            "Initial engineering heuristics; calibrate before production enablement."
        ),
    }
    record_event(database_path, "data_drift", state, result)
    return result


def _population_stability_index(reference: np.ndarray, live: np.ndarray) -> float:
    bins = np.unique(np.quantile(reference, np.linspace(0, 1, 11)))
    if len(bins) < 3:
        low, high = float(np.min(reference)), float(np.max(reference))
        if low == high:
            low -= 0.5
            high += 0.5
        bins = np.linspace(low, high, 3)
    bins[0] = -np.inf
    bins[-1] = np.inf
    reference_counts, _ = np.histogram(reference, bins=bins)
    live_counts, _ = np.histogram(live, bins=bins)
    ref_share = np.clip(reference_counts / max(len(reference), 1), 1e-6, 1)
    live_share = np.clip(live_counts / max(len(live), 1), 1e-6, 1)
    return float(np.sum((live_share - ref_share) * np.log(live_share / ref_share)))


def _last_retrain_event(path: Path) -> datetime | None:
    event = next(
        (item for item in list_events(path, event_type="retraining", limit=500)),
        None,
    )
    if not event:
        return None
    return datetime.fromisoformat(event["occurred_at_utc"].replace("Z", "+00:00"))


def decision_for_database(
    path: Path,
    *,
    confirmed_drift: bool,
    matured_count: int = 0,
    automatic_enabled: bool = False,
    reference_available: bool = False,
    training_active: bool = False,
) -> RetrainDecision:
    """Collect persisted cooldown/daily-cap state and evaluate retraining gates."""
    now = datetime.now(UTC)
    today = now.date()
    runs_today = sum(
        event["status"] == "requested"
        and datetime.fromisoformat(event["occurred_at_utc"].replace("Z", "+00:00")).date() == today
        for event in list_events(path, event_type="retraining", limit=500)
    )
    decision = should_retrain(
        confirmed_drift=confirmed_drift,
        matured_count=matured_count,
        last_triggered_at_utc=_last_retrain_event(path),
        runs_today=runs_today,
        training_active=training_active,
        automatic_enabled=automatic_enabled,
        reference_available=reference_available,
    )
    record_event(
        path,
        "retraining" if decision.requested else "retraining_decision",
        "requested" if decision.requested else "suppressed",
        asdict(decision),
    )
    return decision
