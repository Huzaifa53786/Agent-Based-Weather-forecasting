from pathlib import Path
import tomllib

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.preprocessing import StandardScaler


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
DATA_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"
METRICS_PATH = ROOT / "reports" / "random_forest_final_metrics.csv"
MODEL_PATH = ROOT / "artifacts" / "random_forest_weather.joblib"

FEATURE_COLUMNS = [
    "T2M",
    "RH2M",
    "WS10M",
    "WD10M_sin",
    "WD10M_cos",
    "PRECTOTCORR",
    "PS",
]

SCALAR_TARGET_INDEX = {
    "T2M": 0,
    "RH2M": 1,
    "WS10M": 2,
    "PRECTOTCORR": 5,
    "PS": 6,
}


def make_windows(
    feature_values,
    event_values,
    timestamps_ns,
    input_hours,
    horizon_hours,
    stride_hours,
    start_ns=None,
    end_ns=None,
):
    """Build complete input and target windows at hourly forecast origins."""
    x_rows = []
    y_rows = []
    event_rows = []
    last_features = []
    last_events = []

    one_hour_ns = pd.Timedelta(hours=1).value
    row_count = len(feature_values)

    for origin in range(input_hours - 1, row_count - horizon_hours, stride_hours):
        input_start = origin - input_hours + 1
        target_end = origin + horizon_hours

        input_indices = np.arange(input_start, origin + 1)
        target_indices = np.arange(origin + 1, target_end + 1)
        full_indices = np.arange(input_start, target_end + 1)

        if start_ns is not None and timestamps_ns[target_indices[0]] < start_ns:
            continue
        if end_ns is not None and timestamps_ns[target_indices[-1]] > end_ns:
            continue

        # Reject windows that cross a missing or irregular timestamp.
        if not np.all(np.diff(timestamps_ns[full_indices]) == one_hour_ns):
            continue

        x = feature_values[input_indices]
        y = feature_values[target_indices]
        events = event_values[target_indices]
        last_event = event_values[origin]

        # Keep only fully observed weather windows. This does not fill gaps.
        if not np.isfinite(x).all() or not np.isfinite(y).all():
            continue
        if not np.isfinite(events).all() or not np.isfinite(last_event):
            continue

        x_rows.append(x.reshape(-1))
        y_rows.append(y)
        event_rows.append(events.astype(np.int8))
        last_features.append(feature_values[origin])
        last_events.append(last_event)

    if not x_rows:
        return None

    return {
        "X": np.asarray(x_rows, dtype=np.float32),
        "Y": np.asarray(y_rows, dtype=np.float32),
        "events": np.asarray(event_rows, dtype=np.int8),
        "last_features": np.asarray(last_features, dtype=np.float32),
        "last_events": np.asarray(last_events, dtype=np.float32),
    }


def wind_degrees(sin_values, cos_values):
    """Convert cyclic sine/cosine wind direction back to degrees."""
    return (np.degrees(np.arctan2(sin_values, cos_values)) + 360) % 360


def add_regression_metric(rows, split, model, horizon, target, actual, predicted, circular=False):
    valid = np.isfinite(actual) & np.isfinite(predicted)
    actual = actual[valid]
    predicted = predicted[valid]

    mae = np.nan
    rmse = np.nan
    if len(actual):
        if circular:
            errors = (predicted - actual + 180) % 360 - 180
        else:
            errors = predicted - actual
        mae = float(np.mean(np.abs(errors)))
        rmse = float(np.sqrt(np.mean(errors**2)))

    rows.append(
        {
            "split": split,
            "model": model,
            "horizon_hours": horizon,
            "target": target,
            "n": len(actual),
            "mae": mae,
            "rmse": rmse,
            "brier_score": np.nan,
        }
    )


def add_brier_metric(rows, split, model, horizon, actual, probability):
    valid = np.isfinite(actual) & np.isfinite(probability)
    actual = actual[valid]
    probability = probability[valid]

    brier = float(np.mean((probability - actual) ** 2)) if len(actual) else np.nan
    rows.append(
        {
            "split": split,
            "model": model,
            "horizon_hours": horizon,
            "target": "rain_event_probability",
            "n": len(actual),
            "mae": np.nan,
            "rmse": np.nan,
            "brier_score": brier,
        }
    )


def rain_probabilities(classifier, x):
    probability_by_horizon = classifier.predict_proba(x)
    result = np.zeros((len(x), len(probability_by_horizon)), dtype=np.float32)

    for horizon_index, probabilities in enumerate(probability_by_horizon):
        classes = np.asarray(classifier.classes_[horizon_index])
        positive_class = np.flatnonzero(classes == 1)
        if len(positive_class):
            result[:, horizon_index] = probabilities[:, positive_class[0]]

    return result


def evaluate_split(split_name, samples, regression_prediction, rain_prediction, weather_targets):
    rows = []
    horizon_hours = samples["Y"].shape[1]

    prediction = regression_prediction.reshape(
        -1, horizon_hours, len(FEATURE_COLUMNS)
    )
    actual = samples["Y"]
    persistence = np.repeat(
        samples["last_features"][:, None, :], horizon_hours, axis=1
    )
    persistence_rain = np.repeat(
        samples["last_events"][:, None], horizon_hours, axis=1
    )

    for h_index in range(horizon_hours):
        horizon = h_index + 1

        for target in weather_targets:
            if target == "WD10M":
                actual_direction = wind_degrees(
                    actual[:, h_index, 3], actual[:, h_index, 4]
                )
                predicted_direction = wind_degrees(
                    prediction[:, h_index, 3], prediction[:, h_index, 4]
                )
                persistence_direction = wind_degrees(
                    persistence[:, h_index, 3], persistence[:, h_index, 4]
                )

                add_regression_metric(
                    rows, split_name, "random_forest", horizon, target,
                    actual_direction, predicted_direction, circular=True
                )
                add_regression_metric(
                    rows, split_name, "persistence", horizon, target,
                    actual_direction, persistence_direction, circular=True
                )
            else:
                target_index = SCALAR_TARGET_INDEX[target]
                actual_values = actual[:, h_index, target_index]

                add_regression_metric(
                    rows, split_name, "random_forest", horizon, target,
                    actual_values, prediction[:, h_index, target_index]
                )
                add_regression_metric(
                    rows, split_name, "persistence", horizon, target,
                    actual_values, persistence[:, h_index, target_index]
                )

        actual_rain = samples["events"][:, h_index]
        add_brier_metric(
            rows, split_name, "random_forest", horizon,
            actual_rain, rain_prediction[:, h_index]
        )
        add_brier_metric(
            rows, split_name, "persistence", horizon,
            actual_rain, persistence_rain[:, h_index]
        )

    return rows


def main():
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)

    modeling = config["modeling"]
    forecast = config["forecast"]

    data = pd.read_csv(DATA_PATH)
    required_columns = {"timestamp_utc", "PRECTOTCORR", *FEATURE_COLUMNS}
    missing = required_columns.difference(data.columns)
    if missing:
        raise ValueError(f"Dataset is missing columns: {sorted(missing)}")

    data["_timestamp"] = pd.to_datetime(
        data["timestamp_utc"], utc=True, errors="coerce"
    )
    data = (
        data.dropna(subset=["_timestamp"])
        .sort_values("_timestamp")
        .drop_duplicates("_timestamp")
        .reset_index(drop=True)
    )

    feature_values = data[FEATURE_COLUMNS].apply(
        pd.to_numeric, errors="coerce"
    ).to_numpy(dtype=np.float32)

    precipitation = pd.to_numeric(
        data["PRECTOTCORR"], errors="coerce"
    ).to_numpy(dtype=np.float32)
    rain_threshold = float(forecast["rain_probability_event_threshold_mm"])
    event_values = np.where(
        np.isfinite(precipitation),
        (precipitation > rain_threshold).astype(np.float32),
        np.nan,
    )

    timestamps_ns = data["_timestamp"].astype("int64").to_numpy()
    input_hours = int(modeling["input_window_hours"])
    horizon_hours = int(forecast["horizon_hours"])
    train_end_ns = pd.Timestamp(modeling["train_end_utc"]).value
    training_stride = int(modeling["training_stride_hours"])
    evaluation_stride = int(modeling["evaluation_origin_stride_hours"])

    train = make_windows(
        feature_values,
        event_values,
        timestamps_ns,
        input_hours,
        horizon_hours,
        training_stride,
        end_ns=train_end_ns,
    )

    validation = make_windows(
        feature_values,
        event_values,
        timestamps_ns,
        input_hours,
        horizon_hours,
        evaluation_stride,
        start_ns=pd.Timestamp(modeling["validation_start_utc"]).value,
        end_ns=pd.Timestamp(modeling["validation_end_utc"]).value,
    )

    test = make_windows(
        feature_values,
        event_values,
        timestamps_ns,
        input_hours,
        horizon_hours,
        evaluation_stride,
        start_ns=pd.Timestamp(modeling["test_start_utc"]).value,
        end_ns=pd.Timestamp(modeling["test_end_utc"]).value,
    )

    if train is None or validation is None or test is None:
        raise ValueError("No complete windows found for train, validation, or test.")

    print(f"Training windows: {len(train['X'])}")
    print(f"Validation windows: {len(validation['X'])}")
    print(f"Test windows: {len(test['X'])}")
    print("Training uses six-hour-spaced origins; evaluation uses hourly origins.")
    print(
    f"Training origins every {training_stride}h; "
    f"evaluation origins every {evaluation_stride}h."
)

    seed = int(modeling["random_seed"])
    trees = int(modeling["rf_n_estimators"])
    min_leaf = int(modeling["rf_min_samples_leaf"])
    max_depth = int(modeling["rf_max_depth"])

    regressor = RandomForestRegressor(
        n_estimators=trees,
        min_samples_leaf=min_leaf,
        max_depth=max_depth,
        random_state=seed,
        n_jobs=-1,
    )
    classifier = RandomForestClassifier(
        n_estimators=trees,
        min_samples_leaf=min_leaf,
        max_depth=max_depth,
        random_state=seed,
        n_jobs=-1,
    )

    regression_targets_raw = train["Y"].reshape(len(train["Y"]), -1)
    target_scaler = StandardScaler()
    regression_targets_scaled = target_scaler.fit_transform(regression_targets_raw)
    regressor.fit(train["X"], regression_targets_scaled)
    classifier.fit(train["X"], train["events"])

    results = []
    for split_name, samples in (("validation", validation),("test", test),):
        reg_prediction_scaled = regressor.predict(samples["X"])
        reg_prediction = target_scaler.inverse_transform(reg_prediction_scaled)
        rain_prediction = rain_probabilities(classifier, samples["X"])
        results.extend(
            evaluate_split(
                split_name,
                samples,
                reg_prediction,
                rain_prediction,
                modeling["weather_targets"],
            )
        )

    metrics = pd.DataFrame(results)
    METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(METRICS_PATH, index=False)

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "regressor": regressor,
            "rain_classifier": classifier,
            "feature_columns": FEATURE_COLUMNS,
            "input_window_hours": input_hours,
            "horizon_hours": horizon_hours,
            "rain_threshold_mm": rain_threshold,
            "target_scaler": target_scaler,
        },
        MODEL_PATH,
    )

    print(f"Saved model to: {MODEL_PATH}")
    print(f"Saved metrics to: {METRICS_PATH}")
    print("Showing matched persistence and Random Forest scores at horizons 1 and 24.")
    shown = metrics[metrics["horizon_hours"].isin([1, horizon_hours])]
    print(shown.to_string(index=False, float_format=lambda value: f"{value:.3f}"))


if __name__ == "__main__":
    main()