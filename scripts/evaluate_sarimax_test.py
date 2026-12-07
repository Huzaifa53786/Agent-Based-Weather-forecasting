from pathlib import Path
import gc
import tomllib

import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
DATA_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"
OUTPUT_PATH = ROOT / "reports" / "sarimax_selected_test.csv"

TARGETS = ["T2M", "RH2M"]
HISTORY_DAYS = 365
MAXITER = 50


def add_metric(rows, model_name, target, horizon, actual, predicted):
    valid = np.isfinite(actual) & np.isfinite(predicted)
    actual = actual[valid]
    predicted = predicted[valid]

    mae = np.nan
    rmse = np.nan
    if len(actual):
        errors = predicted - actual
        mae = float(np.mean(np.abs(errors)))
        rmse = float(np.sqrt(np.mean(errors**2)))

    rows.append(
        {
            "split": "test",
            "model": model_name,
            "target": target,
            "horizon_hours": horizon,
            "n": len(actual),
            "mae": mae,
            "rmse": rmse,
        }
    )


def main():
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)

    modeling = config["modeling"]
    horizon = int(config["forecast"]["horizon_hours"])
    if horizon != 24:
        raise ValueError("This script expects a 24-hour forecast horizon.")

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

    hourly_index = pd.date_range(
        start=data.index.min(),
        end=data.index.max(),
        freq="h",
    )
    data = data.reindex(hourly_index)
    data.index.name = "timestamp_utc"

    train_end = pd.Timestamp(modeling["train_end_utc"])
    val_start = pd.Timestamp(modeling["validation_start_utc"])
    val_end = pd.Timestamp(modeling["validation_end_utc"])
    test_start = pd.Timestamp(modeling["test_start_utc"])
    test_end = pd.Timestamp(modeling["test_end_utc"])

    needed = [train_end, val_start, val_end, test_start, test_end]
    if any(timestamp not in data.index for timestamp in needed):
        raise ValueError("A configured split boundary is missing from the hourly index.")

    train_end_idx = data.index.get_loc(train_end)
    val_start_idx = data.index.get_loc(val_start)
    val_end_idx = data.index.get_loc(val_end)
    test_start_idx = data.index.get_loc(test_start)
    test_end_idx = data.index.get_loc(test_end)

    if (val_end_idx - val_start_idx + 1) % horizon:
        raise ValueError("Validation period is not a whole number of 24-hour blocks.")
    if (test_end_idx - test_start_idx + 1) % horizon:
        raise ValueError("Test period is not a whole number of 24-hour blocks.")

    train_hours = HISTORY_DAYS * 24
    train_start_idx = train_end_idx - train_hours + 1
    if train_start_idx < 0:
        raise ValueError("Not enough history for the SARIMAX training window.")

    rows = []

    for target in TARGETS:
        observed = pd.to_numeric(data[target], errors="coerce").astype(float)

        # Fill only short weather gaps for model state updates.
        model_series = observed.interpolate(
            method="time",
            limit=3,
            limit_direction="both",
            limit_area="inside",
        )

        training_series = model_series.iloc[
            train_start_idx : train_end_idx + 1
        ]
        if training_series.isna().any():
            raise ValueError(
                f"{target} has unfilled gaps in its SARIMAX training window."
            )

        model = SARIMAX(
            training_series,
            order=(1, 0, 0),
            seasonal_order=(1, 0, 0, 24),
            trend="c",
            enforce_stationarity=False,
            enforce_invertibility=False,
        )
        result = model.fit(disp=False, maxiter=MAXITER, low_memory=False)

        fit_info = getattr(result, "mle_retvals", {}) or {}
        converged = fit_info.get("converged", False)
        print(f"Fitted {target}: converged={converged}")
        if not converged:
            raise RuntimeError(
                f"SARIMAX did not converge for {target}; do not report its test score."
            )

        # Advance through validation using actual observations; do not score or refit.
        for block_start in range(val_start_idx, val_end_idx + 1, horizon):
            target_indices = np.arange(block_start, block_start + horizon)
            result = result.extend(model_series.iloc[target_indices])

        test_predictions = []
        test_actuals = []
        test_origins = []

        # Forecast and update through the test period in 24-hour blocks.
        for block_start in range(test_start_idx, test_end_idx + 1, horizon):
            target_indices = np.arange(block_start, block_start + horizon)
            origin_idx = block_start - 1

            forecast = np.asarray(
                result.forecast(steps=horizon),
                dtype=float,
            ).reshape(-1)

            if target == "RH2M":
                forecast = np.clip(forecast, 0, 100)

            test_predictions.append(forecast)
            test_actuals.append(observed.iloc[target_indices].to_numpy(dtype=float))
            test_origins.append(float(observed.iloc[origin_idx]))

            result = result.extend(model_series.iloc[target_indices])

        predictions = np.stack(test_predictions)
        actual = np.stack(test_actuals)
        origins = np.asarray(test_origins, dtype=float)
        persistence = np.repeat(origins[:, None], horizon, axis=1)

        for horizon_index in range(horizon):
            forecast_hour = horizon_index + 1
            add_metric(
                rows,
                "sarimax",
                target,
                forecast_hour,
                actual[:, horizon_index],
                predictions[:, horizon_index],
            )
            add_metric(
                rows,
                "persistence",
                target,
                forecast_hour,
                actual[:, horizon_index],
                persistence[:, horizon_index],
            )

        for model_name, forecast_values in (
            ("sarimax", predictions),
            ("persistence", persistence),
        ):
            valid = np.isfinite(actual) & np.isfinite(forecast_values)
            pooled_mae = (
                float(np.mean(np.abs(forecast_values[valid] - actual[valid])))
                if valid.any()
                else np.nan
            )
            print(f"{target} pooled test MAE, {model_name}: {pooled_mae:.3f}")

        artifact_dir = OUTPUT_PATH.parent.parent / "artifacts"
        artifact_dir.mkdir(parents=True, exist_ok=True)
        model_path = artifact_dir / f"sarimax_{target.lower()}.pkl"
        result.save(str(model_path), remove_data=False)
        print(f"Saved {target} SARIMAX state to: {model_path}")
        gc.collect()

    metrics = pd.DataFrame(rows)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(OUTPUT_PATH, index=False)

    print(f"Saved test metrics to: {OUTPUT_PATH}")
    print("Showing matched persistence and SARIMAX results at hours 1 and 24.")
    shown = metrics[metrics["horizon_hours"].isin([1, horizon])]
    print(shown.to_string(index=False, float_format=lambda value: f"{value:.3f}"))


if __name__ == "__main__":
    main()