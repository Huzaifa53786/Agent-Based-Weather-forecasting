from pathlib import Path
import tomllib
import gc
import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
DATA_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"
METRICS_PATH = ROOT / "reports" / "sarimax_validation_daily.csv"

SARIMAX_HISTORY_DAYS = 365
SARIMAX_MAXITER = 50

WEATHER_TARGETS = [
    "T2M",
    "RH2M",
    "WS10M",
    "WD10M",
    "PRECTOTCORR",
    "PS",
]

MODEL_SERIES = [
    "T2M",
    "RH2M",
    "WS10M",
    "WD10M_sin",
    "WD10M_cos",
    "PRECTOTCORR",
    "PS",
    "rain_event",
]


def wind_degrees(sin_values, cos_values):
    return (np.degrees(np.arctan2(sin_values, cos_values)) + 360) % 360


def add_regression_metric(rows, model, horizon, target, actual, predicted, circular=False):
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
            "split": "validation",
            "model": model,
            "horizon_hours": horizon,
            "target": target,
            "n": len(actual),
            "mae": mae,
            "rmse": rmse,
            "brier_score": np.nan,
        }
    )


def add_brier_metric(rows, model, horizon, actual, probability):
    valid = np.isfinite(actual) & np.isfinite(probability)
    actual = actual[valid]
    probability = probability[valid]

    brier = float(np.mean((probability - actual) ** 2)) if len(actual) else np.nan
    rows.append(
        {
            "split": "validation",
            "model": model,
            "horizon_hours": horizon,
            "target": "rain_event_probability",
            "n": len(actual),
            "mae": np.nan,
            "rmse": np.nan,
            "brier_score": brier,
        }
    )


def main():
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)

    modeling = config["modeling"]
    horizon = int(config["forecast"]["horizon_hours"])
    eval_stride = int(modeling["evaluation_origin_stride_hours"])
    rain_threshold = float(
        config["forecast"]["rain_probability_event_threshold_mm"]
    )

    if horizon != 24 or eval_stride != 24:
        raise ValueError("This SARIMAX script expects a 24-hour horizon and daily origins.")

    data = pd.read_csv(DATA_PATH)
    data["_timestamp"] = pd.to_datetime(
        data["timestamp_utc"], utc=True, errors="coerce"
    )
    data = (
        data.dropna(subset=["_timestamp"])
        .sort_values("_timestamp")
        .drop_duplicates("_timestamp")
        .set_index("_timestamp")
    )

    # Reindex hourly so SARIMAX sees a regular time series.
    hourly_index = pd.date_range(
        start=data.index.min(),
        end=data.index.max(),
        freq="h",
    )
    data = data.reindex(hourly_index)
    data.index.name = "timestamp_utc"

    raw_weather = data[WEATHER_TARGETS].apply(
        pd.to_numeric, errors="coerce"
    ).to_numpy(dtype=float)
    raw_precip = pd.to_numeric(
        data["PRECTOTCORR"], errors="coerce"
    ).to_numpy(dtype=float)

    model_series = {}
    for name in [
        "T2M",
        "RH2M",
        "WS10M",
        "WD10M_sin",
        "WD10M_cos",
        "PRECTOTCORR",
        "PS",
    ]:
        model_series[name] = pd.to_numeric(
            data[name], errors="coerce"
        ).astype(float)

    # Fill only short weather gaps (up to 3 consecutive hours) for SARIMAX state
    # updates. Metrics below always use the original, observed values.
    for name in model_series:
        model_series[name] = model_series[name].interpolate(
            method="time",
            limit=3,
            limit_direction="both",
            limit_area="inside",
        )

    model_series["rain_event"] = (
        model_series["PRECTOTCORR"] > rain_threshold
    ).astype(float)

    train_end = pd.Timestamp(modeling["train_end_utc"])
    if train_end not in data.index:
        raise ValueError(f"Training end timestamp is missing: {train_end}")

    train_end_idx = data.index.get_loc(train_end)
    history_hours = SARIMAX_HISTORY_DAYS * 24
    train_start_idx = train_end_idx - history_hours + 1
    if train_start_idx < 0:
        raise ValueError("Not enough history for the SARIMAX training window.")

    validation_start = pd.Timestamp(modeling["validation_start_utc"])
    validation_end = pd.Timestamp(modeling["validation_end_utc"])

    if validation_start not in data.index or validation_end not in data.index:
        raise ValueError(
            "Validation start or end timestamp is missing from the hourly index."
        )

    start_idx = data.index.get_loc(validation_start)
    end_idx = data.index.get_loc(validation_end)
    validation_hours = end_idx - start_idx + 1

    if validation_hours % horizon:
        raise ValueError("Validation duration must be a whole number of 24-hour blocks.")

    block_starts = range(start_idx, end_idx + 1, horizon)
    predictions = {name: [] for name in MODEL_SERIES}
    actual_blocks = []
    origin_blocks = []

    # Store the observed validation targets and forecast-origin values once.
    for target_start_idx in block_starts:
        target_indices = np.arange(target_start_idx, target_start_idx + horizon)
        origin_idx = target_start_idx - 1
        actual_blocks.append(raw_weather[target_indices])
        origin_blocks.append(raw_weather[origin_idx])

    # Fit one series, run its validation forecasts, then release its result
    # before fitting the next series.
    for name in MODEL_SERIES:
        training_series = model_series[name].iloc[
            train_start_idx : train_end_idx + 1
        ]

        if training_series.isna().any():
            raise ValueError(
                f"{name} still has missing values in the SARIMAX training window."
            )

        model = SARIMAX(
            training_series,
            order=(1, 0, 0),
            seasonal_order=(1, 0, 0, 24),
            trend="c",
            enforce_stationarity=False,
            enforce_invertibility=False,
        )
        result = model.fit(
            disp=False,
            maxiter=SARIMAX_MAXITER,
            low_memory=False,
        )

        fit_info = getattr(result, "mle_retvals", {}) or {}
        converged = fit_info.get("converged", "unknown")
        print(
            f"Fitted {name}: observations={len(training_series)}, "
            f"converged={converged}"
        )
        if converged is False:
            print(f"Warning: treat the {name} SARIMAX scores as diagnostic only.")

        for target_start_idx in block_starts:
            target_indices = np.arange(target_start_idx, target_start_idx + horizon)

            forecast_values = np.asarray(
                result.forecast(steps=horizon), dtype=float
            ).reshape(-1)

            if name == "RH2M":
                forecast_values = np.clip(forecast_values, 0, 100)
            elif name in {"WS10M", "PRECTOTCORR"}:
                forecast_values = np.maximum(forecast_values, 0)
            elif name == "rain_event":
                forecast_values = np.clip(forecast_values, 0, 1)

            predictions[name].append(forecast_values)

            new_observations = model_series[name].iloc[target_indices]
            result = result.extend(new_observations)

        del result, model
        gc.collect()

    predictions = {
        name: np.stack(blocks)
        for name, blocks in predictions.items()
    }
    actual = np.stack(actual_blocks)
    origins = np.stack(origin_blocks)

    target_index = {name: i for i, name in enumerate(WEATHER_TARGETS)}
    rows = []

    for horizon_index in range(horizon):
        forecast_hour = horizon_index + 1

        for target in WEATHER_TARGETS:
            actual_values = actual[:, horizon_index, target_index[target]]
            persistence_values = origins[:, target_index[target]]

            if target == "WD10M":
                sarimax_values = wind_degrees(
                    predictions["WD10M_sin"][:, horizon_index],
                    predictions["WD10M_cos"][:, horizon_index],
                )
                add_regression_metric(
                    rows, "sarimax", forecast_hour, target,
                    actual_values, sarimax_values, circular=True
                )
                add_regression_metric(
                    rows, "persistence", forecast_hour, target,
                    actual_values, persistence_values, circular=True
                )
            else:
                sarimax_values = predictions[target][:, horizon_index]
                add_regression_metric(
                    rows, "sarimax", forecast_hour, target,
                    actual_values, sarimax_values
                )
                add_regression_metric(
                    rows, "persistence", forecast_hour, target,
                    actual_values, persistence_values
                )

        precip_index = target_index["PRECTOTCORR"]
        actual_precip = actual[:, horizon_index, precip_index]
        origin_precip = origins[:, precip_index]

        actual_event = np.where(
            np.isfinite(actual_precip),
            (actual_precip > rain_threshold).astype(float),
            np.nan,
        )
        persistence_event = np.where(
            np.isfinite(origin_precip),
            (origin_precip > rain_threshold).astype(float),
            np.nan,
        )

        add_brier_metric(
            rows,
            "sarimax",
            forecast_hour,
            actual_event,
            predictions["rain_event"][:, horizon_index],
        )
        add_brier_metric(
            rows,
            "persistence",
            forecast_hour,
            actual_event,
            persistence_event,
        )

    metrics = pd.DataFrame(rows)
    METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(METRICS_PATH, index=False)

    print(f"Validation daily forecast windows: {len(actual_blocks)}")
    print(f"Saved metrics to: {METRICS_PATH}")
    print("Showing matched persistence and SARIMAX scores at horizons 1 and 24.")
    shown = metrics[metrics["horizon_hours"].isin([1, horizon])]
    print(shown.to_string(index=False, float_format=lambda value: f"{value:.3f}"))


if __name__ == "__main__":
    main()