"""Chronological model comparison, evaluation, and guarded promotion."""

from __future__ import annotations

import hashlib
import platform
import time
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.exceptions import ConvergenceWarning
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from agentweather.config import LocationRegistry
from agentweather.models.prediction import angle_delta
from agentweather.pipeline.features import (
    FEATURE_SCHEMA_VERSION,
    TARGETS,
    build_supervised_dataset,
    load_weather_frame,
)
from agentweather.storage.sqlite import (
    active_model,
    list_models,
    record_event,
    save_model_record,
)

RANDOM_SEED = 42
MINIMUM_ROWS = 300
MINIMUM_TIMESTEPS_PER_PARTITION = 24


def train_target(
    registry: LocationRegistry,
    database_path: Path,
    target: str,
    *,
    code_revision: str | None = None,
) -> dict[str, Any]:
    """Compare model families with a persistence baseline using time splits."""
    if target not in TARGETS:
        raise ValueError(f"Unsupported target: {target}")
    blocked_targets = {
        "aqi": "AQI source and station map are not approved",
        "uv_index": (
            "UV training labels are historical forecast products, not independent "
            "observations; an approved observation label source is required"
        ),
        "precipitation_probability_pct": (
            "Rain-probability labels are historical forecast products, not observed "
            "rainfall events; an approved observation source and event threshold are required"
        ),
    }
    if target in blocked_targets:
        result: dict[str, Any] = {
            "target": target,
            "status": "blocked",
            "reason": blocked_targets[target],
        }
        record_event(database_path, "training", "blocked", result)
        return result

    source_frame = load_weather_frame(database_path, include_forecasts=False)
    dataset = build_supervised_dataset(source_frame, registry.locations, target=target)
    dataset, rejected_rows = _valid_target_rows(dataset, target)
    if dataset.empty or len(dataset) < MINIMUM_ROWS:
        result = {
            "target": target,
            "status": "insufficient_data",
            "row_count": len(dataset),
            "minimum_rows": MINIMUM_ROWS,
            "rejected_target_rows": rejected_rows,
            "reason": "Need at least 300 valid, exact +24h target rows across locations.",
        }
        record_event(database_path, "training", "insufficient_data", result)
        return result

    train, validation, test = _temporal_split(dataset)
    if (
        min(
            train["target_time_utc"].nunique(),
            validation["target_time_utc"].nunique(),
            test["target_time_utc"].nunique(),
        )
        < MINIMUM_TIMESTEPS_PER_PARTITION
    ):
        result = {
            "target": target,
            "status": "insufficient_data",
            "row_count": len(dataset),
            "reason": "Each chronological partition needs at least 24 distinct target hours.",
        }
        record_event(database_path, "training", "insufficient_data", result)
        return result

    # Freeze feature availability using training rows only; validation and
    # protected-test coverage cannot shape the feature manifest.
    feature_columns = _feature_columns(train)
    location_ids = [location.location_id for location in registry.locations]
    x_train = _design_matrix(train, feature_columns, location_ids)
    x_validation = _design_matrix(validation, feature_columns, location_ids)
    x_test = _design_matrix(test, feature_columns, location_ids)
    y_train = _transform_target(train["target"].to_numpy(dtype=float), target)
    y_validation = validation["target"].to_numpy(dtype=float)
    y_test = test["target"].to_numpy(dtype=float)
    baseline_validation = validation["baseline"].to_numpy(dtype=float)
    valid_baseline = np.isfinite(baseline_validation)
    if valid_baseline.sum() < MINIMUM_TIMESTEPS_PER_PARTITION:
        result = {
            "target": target,
            "status": "ineligible",
            "row_count": len(dataset),
            "reason": "Not enough valid origin-time values for the naive persistence baseline.",
        }
        record_event(database_path, "training", "ineligible", result)
        return result

    baseline_score = _metrics(
        y_validation[valid_baseline], baseline_validation[valid_baseline], target
    )
    candidates: list[dict[str, Any]] = []
    for algorithm, estimator in _candidate_estimators():
        started = time.perf_counter()
        try:
            fit_warnings = _fit_model(estimator, x_train, y_train)
            raw_predictions = estimator.predict(x_validation)
            predictions = _inverse_target(raw_predictions, target)
            candidates.append(
                {
                    "algorithm": algorithm,
                    "estimator": estimator,
                    "predictions": predictions,
                    "validation": _metrics(y_validation, predictions, target),
                    "fit_seconds": round(time.perf_counter() - started, 3),
                    "fit_warnings": fit_warnings,
                }
            )
        except (ValueError, FloatingPointError) as exc:
            candidates.append({"algorithm": algorithm, "error": f"{type(exc).__name__}: {exc}"})
    successful = [candidate for candidate in candidates if "error" not in candidate]
    if not successful:
        result = {"target": target, "status": "failed", "candidates": candidates}
        record_event(database_path, "training", "failed", result)
        return result

    selected = min(successful, key=lambda candidate: candidate["validation"]["mae"])
    active = active_model(database_path, target=target)
    active_score: dict[str, float] | None = None
    active_model_error: str | None = None
    if active:
        active_path = Path(active["artifact_path"])
        try:
            _validate_local_artifact_path(active_path, database_path)
            import joblib

            artifact = joblib.load(active_path)
            active_features = _design_matrix(
                validation, artifact["feature_columns"], artifact["location_ids"]
            )
            active_prediction = _inverse_target(
                artifact["estimator"].predict(active_features), target
            )
            active_score = _metrics(y_validation, active_prediction, target)
        except (OSError, ValueError, KeyError, ImportError, TypeError) as exc:
            active_model_error = f"{type(exc).__name__}: active artifact unavailable"

    score_to_beat = baseline_score["mae"]
    if active_score is not None:
        score_to_beat = max(score_to_beat, active_score["mae"])
    eligible = selected["validation"]["mae"] < score_to_beat and (
        active is None or active_score is not None
    )
    model_version = f"{target}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
    artifact_dir = database_path.parent / "models"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = (artifact_dir / f"{model_version}.joblib").resolve()
    final_fit_rows = pd.concat([train, validation], ignore_index=True)
    final_estimator = _estimator_for(selected["algorithm"])
    final_fit_warnings = _fit_model(
        final_estimator,
        _design_matrix(final_fit_rows, feature_columns, location_ids),
        _transform_target(final_fit_rows["target"].to_numpy(dtype=float), target),
    )
    test_prediction = _inverse_target(final_estimator.predict(x_test), target)
    test_score = _metrics(y_test, test_prediction, target)
    permutation = _permutation_summary(
        selected["estimator"], x_validation, y_validation, target, feature_columns
    )

    # Promotion is decided by the predeclared validation gate only; the protected
    # final test scores are calculated after candidate selection.
    promote = eligible
    status = "active" if promote else "rejected"
    _save_artifact(
        artifact_path,
        {
            "model_version": model_version,
            "target": target,
            "algorithm": selected["algorithm"],
            "estimator": final_estimator,
            "feature_columns": feature_columns,
            "location_ids": location_ids,
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "seed": RANDOM_SEED,
            "python_version": platform.python_version(),
            "training_rows": len(final_fit_rows),
        },
    )
    all_rows = pd.util.hash_pandas_object(dataset, index=False).values.tobytes()
    dataset_version = hashlib.sha256(all_rows).hexdigest()
    now = datetime.now(UTC).isoformat()
    evaluation = {
        "dataset_version": dataset_version,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "training_label_source": "Open-Meteo ERA5 reanalysis",
        "training_label_semantics": "reanalysis",
        "validation_interpretation": (
            "Agreement with ERA5 reanalysis labels; not an independent "
            "station-observation accuracy estimate."
        ),
        "random_seed": RANDOM_SEED,
        "row_counts": {"train": len(train), "validation": len(validation), "test": len(test)},
        "time_ranges_utc": {
            "train_start": train["target_time_utc"].min(),
            "train_end": train["target_time_utc"].max(),
            "validation_start": validation["target_time_utc"].min(),
            "validation_end": validation["target_time_utc"].max(),
            "test_start": test["target_time_utc"].min(),
            "test_end": test["target_time_utc"].max(),
        },
        "rejected_target_rows": rejected_rows,
        "validation_naive_baseline": baseline_score,
        "validation_active_model": active_score,
        "active_model_comparison_error": active_model_error,
        "validation_selected": selected["validation"],
        "protected_test": test_score,
        "candidates": [
            {
                key: value
                for key, value in candidate.items()
                if key not in {"estimator", "predictions"}
            }
            for candidate in candidates
        ],
        "explainability": {
            "method": "permutation importance",
            "sample_size": permutation.pop("sample_size"),
            "limitations": (
                "Association on a validation sample; not causal. "
                "Correlated lags can split importance."
            ),
            "top_features": permutation,
        },
        "promotion_gate": {
            "rule": "Validation MAE must beat naive persistence and the active model if present.",
            "eligible": eligible,
            "action": "promoted" if promote else "rejected",
            "deployment_status": "experimental local candidate; external validation is required",
        },
        "fit_seconds": selected["fit_seconds"],
        "final_fit_warnings": final_fit_warnings,
    }
    record = {
        "model_version": model_version,
        "target": target,
        "algorithm": selected["algorithm"],
        "artifact_path": str(artifact_path),
        "feature_schema": {
            "version": FEATURE_SCHEMA_VERSION,
            "columns": feature_columns,
            "city_strategy": "single model across all five configured locations",
            "training_label_source": "Open-Meteo ERA5 reanalysis",
            "training_label_semantics": "reanalysis",
        },
        "evaluation": evaluation,
        "training_start_utc": str(train["target_time_utc"].min()),
        "training_end_utc": str(validation["target_time_utc"].max()),
        "code_revision": code_revision,
        "eligible": eligible,
        "promoted_at_utc": now if promote else None,
        "status": status,
        "created_at_utc": now,
        "promote": promote,
    }
    save_model_record(database_path, record)
    result = {
        "target": target,
        "status": status,
        "model_version": model_version,
        "algorithm": selected["algorithm"],
        "artifact_path": str(artifact_path),
        "eligible": eligible,
        "validation_naive_baseline": baseline_score,
        "validation_candidate": selected["validation"],
        "validation_active_model": active_score,
        "protected_test": test_score,
        "fit_seconds": selected["fit_seconds"],
        "dataset_version": dataset_version,
        "model_count": len(list_models(database_path, target=target)),
    }
    record_event(database_path, "training", status, result)
    return result


def _temporal_split(dataset: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    times = np.array(sorted(dataset["target_time_utc"].unique()))
    train_end = max(1, int(len(times) * 0.70))
    validation_end = max(train_end + 1, int(len(times) * 0.85))
    train_times = set(times[:train_end])
    validation_times = set(times[train_end:validation_end])
    test_times = set(times[validation_end:])
    if not test_times and len(times) >= 3:
        test_times = {times[-1]}
        validation_times = set(times[train_end:-1])
    return (
        dataset[dataset["target_time_utc"].isin(train_times)].copy(),
        dataset[dataset["target_time_utc"].isin(validation_times)].copy(),
        dataset[dataset["target_time_utc"].isin(test_times)].copy(),
    )


def _feature_columns(dataset: pd.DataFrame) -> list[str]:
    excluded = {"location_id", "origin_time_utc", "target_time_utc", "target", "baseline"}
    return [
        column
        for column in dataset.columns
        if column not in excluded and dataset[column].notna().any()
    ]


def _fit_model(estimator: Any, features: pd.DataFrame, target: np.ndarray) -> list[str]:
    """Fit while preserving concise convergence warnings in model provenance."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        warnings.simplefilter("always", UserWarning)
        estimator.fit(features, target)
    return [f"{item.category.__name__}: {item.message}" for item in caught]


def _validate_local_artifact_path(path: Path, database_path: Path) -> None:
    """Ensure registry artifacts remain inside this database's local models folder."""
    artifact_root = (database_path.parent / "models").resolve()
    resolved = path.resolve()
    if resolved.suffix != ".joblib" or artifact_root not in resolved.parents:
        raise ValueError("Registered model artifact path is outside the local artifact directory")
    if not resolved.is_file():
        raise OSError("Registered model artifact file does not exist")


def _design_matrix(
    dataset: pd.DataFrame, feature_columns: list[str], location_ids: list[str]
) -> pd.DataFrame:
    numeric = dataset[feature_columns].apply(pd.to_numeric, errors="coerce")
    location_columns = pd.get_dummies(dataset["location_id"], prefix="location", dtype=float)
    matrix = pd.concat([numeric, location_columns], axis=1)
    expected = [*feature_columns, *(f"location_{key}" for key in location_ids)]
    for column in expected:
        if column not in matrix:
            matrix[column] = 0.0
    return matrix.reindex(columns=expected, fill_value=0.0).replace([np.inf, -np.inf], np.nan)


def _candidate_estimators() -> list[tuple[str, Any]]:
    return [(name, _estimator_for(name)) for name in ("ridge", "hist_gradient_boosting", "mlp")]


def _estimator_for(name: str) -> Any:
    if name == "ridge":
        estimator = Ridge(alpha=1.0)
    elif name == "hist_gradient_boosting":
        estimator = HistGradientBoostingRegressor(
            max_iter=150,
            max_leaf_nodes=15,
            l2_regularization=1.0,
            early_stopping=True,
            random_state=RANDOM_SEED,
        )
    elif name == "mlp":
        estimator = MLPRegressor(
            hidden_layer_sizes=(32, 16),
            max_iter=150,
            early_stopping=True,
            random_state=RANDOM_SEED,
            n_iter_no_change=12,
        )
    else:
        raise ValueError(f"Unknown model family: {name}")
    if name == "hist_gradient_boosting":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True), estimator)
    return make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True), StandardScaler(), estimator
    )


def _transform_target(values: np.ndarray, target: str) -> np.ndarray:
    if target == "wind_direction_deg":
        radians = np.deg2rad(values % 360)
        return np.column_stack((np.sin(radians), np.cos(radians)))
    return values


def _inverse_target(values: np.ndarray, target: str) -> np.ndarray:
    predicted = np.asarray(values)
    if target == "wind_direction_deg":
        if predicted.ndim == 1 or predicted.shape[1] != 2:
            raise ValueError("Wind direction model must predict sine and cosine components")
        return (np.rad2deg(np.arctan2(predicted[:, 0], predicted[:, 1])) + 360) % 360
    return _clip_output(predicted.astype(float), target)


def _clip_output(values: np.ndarray, target: str) -> np.ndarray:
    if target in {"relative_humidity_pct", "precipitation_probability_pct"}:
        return np.clip(values, 0, 100)
    if target in {"precipitation_mm", "wind_speed_m_s", "uv_index"}:
        return np.clip(values, 0, None)
    return values


def _metrics(actual: np.ndarray, predicted: np.ndarray, target: str) -> dict[str, float]:
    if target == "wind_direction_deg":
        difference = angle_delta(actual, predicted)
        return {
            "mae": float(np.mean(np.abs(difference))),
            "rmse": float(np.sqrt(np.mean(np.square(difference)))),
        }
    return {
        "mae": float(mean_absolute_error(actual, predicted)),
        "rmse": float(np.sqrt(mean_squared_error(actual, predicted))),
        "r2": float(r2_score(actual, predicted)) if len(actual) > 1 else float("nan"),
    }


def _valid_target_rows(dataset: pd.DataFrame, target: str) -> tuple[pd.DataFrame, int]:
    if dataset.empty:
        return dataset, 0
    valid = dataset["target"].notna()
    if target in {"relative_humidity_pct", "precipitation_probability_pct"}:
        valid &= dataset["target"].between(0, 100)
    elif target in {"precipitation_mm", "wind_speed_m_s", "uv_index"}:
        valid &= dataset["target"] >= 0
    return dataset.loc[valid].reset_index(drop=True), int((~valid).sum())


def _permutation_summary(
    estimator: Any,
    x_validation: pd.DataFrame,
    y_validation: np.ndarray,
    target: str,
    feature_columns: list[str],
) -> dict[str, float | int]:
    sample_size = min(400, len(x_validation))
    sampled_x = x_validation.iloc[:sample_size]
    sampled_y = y_validation[:sample_size]
    try:
        scores = permutation_importance(
            estimator,
            sampled_x,
            _transform_target(sampled_y, target),
            n_repeats=3,
            random_state=RANDOM_SEED,
            scoring="r2",
        )
        names = list(sampled_x.columns)
        return {
            "sample_size": sample_size,
            **{
                names[index]: round(float(scores.importances_mean[index]), 6)
                for index in np.argsort(scores.importances_mean)[::-1][:10]
            },
        }
    except (ValueError, IndexError):
        return {"sample_size": sample_size}


def _save_artifact(path: Path, artifact: dict[str, Any]) -> None:
    import joblib

    joblib.dump(artifact, path, compress=3)
