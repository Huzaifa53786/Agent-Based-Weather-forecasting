from pathlib import Path
import os
import tomllib

import hopsworks
import joblib
import numpy as np
import pandas as pd
from dotenv import load_dotenv
from statsmodels.tsa.statespace.sarimax import SARIMAX, SARIMAXResults


ROOT = Path(__file__).resolve().parents[2]
FEATURE_GROUP_NAME = "karachi_hourly_features"
FEATURE_GROUP_VERSION = 1

FEATURE_COLUMNS = [
    "T2M",
    "RH2M",
    "WS10M",
    "WD10M_sin",
    "WD10M_cos",
    "PRECTOTCORR",
    "PS",
]

RF_COLUMNS = [
    "WS10M",
    "WD10M_sin",
    "WD10M_cos",
    "PRECTOTCORR",
]


def _registered_file(registry, name, version, suffix):
    model = registry.get_model(name=name, version=version)
    if model is None:
        raise RuntimeError(f"Model not found in Hopsworks: {name}, version {version}")

    downloaded_path = Path(model.download())

    if downloaded_path.is_file() and downloaded_path.suffix.lower() == suffix:
        return downloaded_path

    files = sorted(downloaded_path.rglob(f"*{suffix}"))
    if not files:
        raise FileNotFoundError(
            f"No {suffix} file found in the downloaded model: {name}"
        )

    return files[0]


def _rain_probabilities(classifier, x, horizon):
    probabilities_by_horizon = classifier.predict_proba(x)
    result = np.zeros(horizon, dtype=np.float32)

    for index, probabilities in enumerate(probabilities_by_horizon):
        classes = np.asarray(classifier.classes_[index])
        positive_class = np.flatnonzero(classes == 1)

        if len(positive_class):
            result[index] = probabilities[0, positive_class[0]]

    return result


def _wind_degrees(sin_values, cos_values):
    return (np.degrees(np.arctan2(sin_values, cos_values)) + 360) % 360


def _read_history(project):
    feature_group = project.get_feature_store().get_feature_group(
        name=FEATURE_GROUP_NAME,
        version=FEATURE_GROUP_VERSION,
    )
    history = feature_group.read()

    # Hopsworks normalized feature names to lowercase during ingestion.
    history.columns = [str(column).lower() for column in history.columns]
    history = history.rename(
        columns={
            "t2m": "T2M",
            "rh2m": "RH2M",
            "ws10m": "WS10M",
            "wd10m_sin": "WD10M_sin",
            "wd10m_cos": "WD10M_cos",
            "prectotcorr": "PRECTOTCORR",
            "ps": "PS",
        }
    )

    if "timestamp_utc" not in history.columns:
        raise ValueError("Feature Group is missing timestamp_utc")

    history["timestamp_utc"] = pd.to_datetime(
        history["timestamp_utc"],
        utc=True,
        errors="coerce",
    )
    history = (
        history.dropna(subset=["timestamp_utc"])
        .sort_values("timestamp_utc")
        .drop_duplicates("timestamp_utc", keep="last")
        .reset_index(drop=True)
    )

    return history


def _latest_complete_weather_window(history, feature_columns, input_hours):
    feature_values = history[feature_columns].apply(
        pd.to_numeric,
        errors="coerce",
    ).to_numpy(dtype=np.float32)
    timestamp_deltas = history["timestamp_utc"].diff()
    one_hour = pd.Timedelta(hours=1)

    for end_index in range(len(history) - 1, input_hours - 2, -1):
        start_index = end_index - input_hours + 1
        window_deltas = timestamp_deltas.iloc[start_index + 1 : end_index + 1]
        if len(window_deltas) != input_hours - 1:
            continue
        if not window_deltas.eq(one_hour).all():
            continue

        values = feature_values[start_index : end_index + 1]
        if not np.isfinite(values).all():
            continue

        return history.iloc[start_index : end_index + 1].copy(), values

    raise ValueError(
        f"No continuous, fully observed input window of {input_hours} hours "
        "exists in the Hopsworks Feature Group."
    )


def _replay_sarimax_to_origin(result, history, target, origin, train_end_utc):
    """Rebuild a saved SARIMAX state at the selected forecast origin.

    The registered results were saved after test evaluation had advanced their
    state through the end of the test period. Refilter the original training
    year with the saved parameters, then replay observations up to this origin
    in daily chunks so forecasts use the same timestamp as the RF input.
    """
    values = pd.to_numeric(history[target], errors="coerce").to_numpy(dtype=float)
    series = pd.Series(values, index=pd.DatetimeIndex(history["timestamp_utc"]))
    series = series[~series.index.duplicated(keep="last")].sort_index()

    hourly_index = pd.date_range(
        start=series.index.min(),
        end=series.index.max(),
        freq="h",
    )
    series = series.reindex(hourly_index).interpolate(
        method="time",
        limit=3,
        limit_direction="both",
        limit_area="inside",
    )

    train_end = pd.Timestamp(train_end_utc)
    if train_end.tzinfo is None:
        train_end = train_end.tz_localize("UTC")
    else:
        train_end = train_end.tz_convert("UTC")

    history_hours = 365 * 24
    train_start = train_end - pd.Timedelta(hours=history_hours - 1)
    training_series = series.loc[train_start:train_end]
    if len(training_series) != history_hours or training_series.isna().any():
        raise ValueError(
            f"Cannot restore {target} SARIMAX state: the configured training "
            "year is incomplete or contains unfilled gaps."
        )
    if origin < train_end or origin not in series.index:
        raise ValueError(
            f"Cannot restore {target} SARIMAX state at origin {origin}."
        )

    model = SARIMAX(
        training_series,
        order=result.model.order,
        seasonal_order=result.model.seasonal_order,
        trend=result.model.trend,
        enforce_stationarity=result.model.enforce_stationarity,
        enforce_invertibility=result.model.enforce_invertibility,
    )
    restored = model.filter(
        np.asarray(result.params, dtype=float),
        low_memory=False,
    )

    replay = series.loc[train_end + pd.Timedelta(hours=1) : origin]
    for offset in range(0, len(replay), 24):
        restored = restored.extend(replay.iloc[offset : offset + 24])

    return restored


def generate_latest_weather_forecast():
    load_dotenv(ROOT / ".env")

    project_name = (os.getenv("HOPSWORKS_PROJECT_NAME") or "").strip()
    api_key = (os.getenv("HOPSWORKS_API_KEY") or "").strip()

    if not project_name or not api_key:
        raise RuntimeError(
            "Set HOPSWORKS_PROJECT_NAME and HOPSWORKS_API_KEY in .env"
        )

    project = hopsworks.login(
        project=project_name,
        api_key_value=api_key,
        engine="python",
    )
    registry = project.get_model_registry()

    rf_path = _registered_file(
        registry,
        "karachi_random_forest_weather",
        1,
        ".joblib",
    )
    rf_bundle = joblib.load(rf_path)

    t2m_path = _registered_file(registry, "karachi_sarimax_t2m", 1, ".pkl")
    rh2m_path = _registered_file(registry, "karachi_sarimax_rh2m", 1, ".pkl")
    sarimax_t2m = SARIMAXResults.load(str(t2m_path))
    sarimax_rh2m = SARIMAXResults.load(str(rh2m_path))

    feature_columns = list(rf_bundle["feature_columns"])
    if feature_columns != FEATURE_COLUMNS:
        raise ValueError(
            f"RF feature order mismatch. Artifact expects {feature_columns}"
        )

    input_hours = int(rf_bundle["input_window_hours"])
    horizon = int(rf_bundle["horizon_hours"])
    rain_threshold = float(rf_bundle["rain_threshold_mm"])

    if input_hours != 48 or horizon != 24:
        raise ValueError(
            f"Expected a 48-hour input and 24-hour horizon; "
            f"artifact has {input_hours} and {horizon}"
        )

    history = _read_history(project)
    required = ["timestamp_utc", *feature_columns]
    missing = [column for column in required if column not in history.columns]
    if missing:
        raise ValueError(f"Feature Group is missing required columns: {missing}")

    latest_feature_group_timestamp = history["timestamp_utc"].iloc[-1]
    recent, values = _latest_complete_weather_window(
        history,
        feature_columns,
        input_hours,
    )
    origin = recent["timestamp_utc"].iloc[-1]

    with (ROOT / "config" / "project.toml").open("rb") as file:
        project_config = tomllib.load(file)
    train_end_utc = project_config["modeling"]["train_end_utc"]
    sarimax_t2m = _replay_sarimax_to_origin(
        sarimax_t2m, history, "T2M", origin, train_end_utc
    )
    sarimax_rh2m = _replay_sarimax_to_origin(
        sarimax_rh2m, history, "RH2M", origin, train_end_utc
    )

    x = values.reshape(1, -1)

    scaled_prediction = rf_bundle["regressor"].predict(x)
    rf_prediction = rf_bundle["target_scaler"].inverse_transform(
        scaled_prediction
    )
    rf_prediction = rf_prediction.reshape(horizon, len(feature_columns))

    rain_prediction = _rain_probabilities(
        rf_bundle["rain_classifier"],
        x,
        horizon,
    )

    t2m_prediction = np.asarray(
        sarimax_t2m.forecast(steps=horizon),
        dtype=float,
    ).reshape(-1)

    rh2m_prediction = np.clip(
        np.asarray(sarimax_rh2m.forecast(steps=horizon), dtype=float).reshape(-1),
        0,
        100,
    )

    column_index = {
        name: index for index, name in enumerate(feature_columns)
    }

    # Start with the persistence baseline; replace only horizons selected
    # for SARIMAX or Random Forest in reports/model_selection.md.
    forecast_values = np.repeat(values[-1][None, :], horizon, axis=0)
    model_t2m = []
    model_rh2m = []
    model_ws10m = []
    model_wd10m = []
    model_precip = []
    model_ps = []
    model_rain = []

    for index, hour in enumerate(range(1, horizon + 1)):
        if hour <= 23:
            forecast_values[index, column_index["T2M"]] = t2m_prediction[index]
            model_t2m.append("sarimax")
        else:
            model_t2m.append("persistence")

        if 2 <= hour <= 23:
            forecast_values[index, column_index["RH2M"]] = rh2m_prediction[index]
            model_rh2m.append("sarimax")
        else:
            model_rh2m.append("persistence")

        if hour >= 2:
            for column in RF_COLUMNS:
                forecast_values[index, column_index[column]] = rf_prediction[
                    index, column_index[column]
                ]

            model_ws10m.append("random_forest")
            model_wd10m.append("random_forest")
            model_precip.append("random_forest")
            model_rain.append("random_forest")
            model_ps.append("persistence")
        else:
            model_ws10m.append("persistence")
            model_wd10m.append("persistence")
            model_precip.append("persistence")
            model_rain.append("persistence")
            model_ps.append("persistence")

    rain_probability = rain_prediction.copy()
    rain_probability[0] = float(
        values[-1, column_index["PRECTOTCORR"]] > rain_threshold
    )

    forecast_times = pd.date_range(
        start=origin + pd.Timedelta(hours=1),
        periods=horizon,
        freq="h",
    )
    generated_at = pd.Timestamp.now(tz="UTC")

    if forecast_times[-1] < generated_at:
        window_status = "historical_window"
    elif forecast_times[0] <= generated_at:
        window_status = "window_in_progress"
    else:
        window_status = "future_window"

    forecast = pd.DataFrame(
        {
            "timestamp_utc": forecast_times,
            "timestamp_local": forecast_times.tz_convert("Asia/Karachi"),
            "city": "Karachi",
            "forecast_origin_utc": origin,
            "latest_feature_group_timestamp_utc": latest_feature_group_timestamp,
            "latest_complete_window_lag_hours": (
                latest_feature_group_timestamp - origin
            ).total_seconds() / 3600,
            "forecast_generated_utc": generated_at,
            "source_age_hours": (generated_at - origin).total_seconds() / 3600,
            "forecast_window_status": window_status,
            "T2M": forecast_values[:, column_index["T2M"]],
            "RH2M": forecast_values[:, column_index["RH2M"]],
            "WS10M": forecast_values[:, column_index["WS10M"]],
            "WD10M": _wind_degrees(
                forecast_values[:, column_index["WD10M_sin"]],
                forecast_values[:, column_index["WD10M_cos"]],
            ),
            "PRECTOTCORR": forecast_values[:, column_index["PRECTOTCORR"]],
            "PS": forecast_values[:, column_index["PS"]],
            "rain_event_probability": rain_probability,
            "rain_event_threshold_mm": rain_threshold,
            "selected_model_T2M": model_t2m,
            "selected_model_RH2M": model_rh2m,
            "selected_model_WS10M": model_ws10m,
            "selected_model_WD10M": model_wd10m,
            "selected_model_PRECTOTCORR": model_precip,
            "selected_model_PS": model_ps,
            "selected_model_rain": model_rain,
        }
    )

    return forecast


if __name__ == "__main__":
    forecast = generate_latest_weather_forecast()
    output_path = ROOT / "reports" / "weather_forecast_latest.csv"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    forecast.to_csv(output_path, index=False)

    print(f"Saved forecast to: {output_path}")
    print(f"Origin: {forecast['forecast_origin_utc'].iloc[0]}")
    print(
        "Latest complete-window lag hours: "
        f"{forecast['latest_complete_window_lag_hours'].iloc[0]:.1f}"
    )
    print(f"Window status: {forecast['forecast_window_status'].iloc[0]}")
    print(f"Rows: {len(forecast)}")
    print(
        forecast[
            [
                "timestamp_utc",
                "T2M",
                "RH2M",
                "WS10M",
                "WD10M",
                "PRECTOTCORR",
                "PS",
                "rain_event_probability",
            ]
        ].head(3).to_string(index=False)
    )
