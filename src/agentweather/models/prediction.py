"""Load trusted locally registered artifacts and predict exact +24h points."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from agentweather.config import LocationRegistry
from agentweather.pipeline.features import (
    FEATURE_SCHEMA_VERSION,
    LAG_HOURS,
    build_origin_features,
    load_weather_frame,
)
from agentweather.storage.sqlite import active_model


def angle_delta(actual: np.ndarray, predicted: np.ndarray) -> np.ndarray:
    """Shortest signed angular difference in degrees."""
    return (predicted - actual + 180) % 360 - 180


def predict_active_models(
    registry: LocationRegistry,
    database_path: Path,
    origin_utc: Any,
    *,
    location_ids: tuple[str, ...] | None = None,
) -> dict[str, dict[str, Any]]:
    """Predict all metrics with active local artifacts; report missing artifacts safely."""
    origin = pd.Timestamp(origin_utc)
    if origin.tzinfo is None:
        origin = origin.tz_localize("UTC")
    start_utc = (origin - pd.Timedelta(hours=max(LAG_HOURS))).to_pydatetime()
    selected_ids = tuple(location_ids or ())
    frame = load_weather_frame(
        database_path,
        location_id=selected_ids[0] if len(selected_ids) == 1 else None,
        start_utc=start_utc,
    )
    features = build_origin_features(frame, registry.locations, origin.to_pydatetime())
    if selected_ids:
        features = features[features["location_id"].isin(selected_ids)].reset_index(drop=True)
    predictions: dict[str, dict[str, Any]] = {}
    if features.empty:
        return predictions
    for target in (
        "temperature_c",
        "precipitation_mm",
        "relative_humidity_pct",
        "wind_speed_m_s",
        "wind_direction_deg",
    ):
        model = active_model(database_path, target=target)
        if model is None:
            continue
        artifact_path = Path(model["artifact_path"])
        artifact_root = (database_path.parent / "models").resolve()
        resolved_artifact = artifact_path.resolve()
        if (
            resolved_artifact.suffix != ".joblib"
            or artifact_root not in resolved_artifact.parents
            or not resolved_artifact.is_file()
        ):
            continue
        try:
            values = _predict_artifact(features, resolved_artifact)
        except (ValueError, OSError, KeyError, ImportError) as exc:
            predictions[target] = {
                "status": "unavailable",
                "reason": f"Registered model artifact could not be loaded: {type(exc).__name__}",
                "model_version": model["model_version"],
            }
            continue
        predictions[target] = {
            "status": "available",
            "model_version": model["model_version"],
            "predictions": values,
            "source_id": "agentweather",
            "source_product": model["algorithm"],
            "training_label_source": model["feature_schema"].get(
                "training_label_source", "unknown"
            ),
            "feature_schema_version": model["feature_schema"].get("version", "unknown"),
        }
    return predictions


def _predict_artifact(features: pd.DataFrame, artifact_path: Path) -> dict[str, float]:
    # Registry artifacts are generated locally by this project. Do not load an
    # artifact from an external path or from a public upload.
    import joblib

    artifact = joblib.load(artifact_path)
    if artifact.get("feature_schema_version") != FEATURE_SCHEMA_VERSION:
        raise ValueError("Unsupported feature schema version")
    location_ids = artifact["location_ids"]
    matrix = _design_matrix(features, artifact["feature_columns"], location_ids)
    raw = np.asarray(artifact["estimator"].predict(matrix))
    target = artifact["target"]
    if target == "wind_direction_deg":
        values = (np.rad2deg(np.arctan2(raw[:, 0], raw[:, 1])) + 360) % 360
    else:
        values = _clip_output(raw.astype(float), target)
    return {
        str(location_id): float(value)
        for location_id, value in zip(features["location_id"], values, strict=True)
    }


def _design_matrix(
    dataset: pd.DataFrame,
    feature_columns: list[str],
    location_ids: list[str],
) -> pd.DataFrame:
    numeric = dataset.reindex(columns=feature_columns).apply(pd.to_numeric, errors="coerce")
    location_columns = pd.get_dummies(dataset["location_id"], prefix="location", dtype=float)
    expected_location_columns = [f"location_{location_id}" for location_id in location_ids]
    for column in expected_location_columns:
        if column not in location_columns:
            location_columns[column] = 0.0
    matrix = pd.concat([numeric, location_columns], axis=1)
    expected = [*feature_columns, *expected_location_columns]
    return matrix.reindex(columns=expected, fill_value=0.0).replace([np.inf, -np.inf], np.nan)


def _clip_output(values: np.ndarray, target: str) -> np.ndarray:
    if target in {"relative_humidity_pct", "precipitation_probability_pct"}:
        return np.clip(values, 0, 100)
    if target in {"precipitation_mm", "wind_speed_m_s", "uv_index"}:
        return np.clip(values, 0, None)
    return values
