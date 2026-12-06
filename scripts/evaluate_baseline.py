from pathlib import Path
import tomllib

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
DATA_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"
OUTPUT_PATH = ROOT / "reports" / "baseline_metrics.csv"


def metric_row(split_name, horizon, target, actual, predicted, kind="continuous"):
    """Calculate metrics for one target and one forecast horizon."""
    valid = np.isfinite(actual) & np.isfinite(predicted)
    actual = actual[valid]
    predicted = predicted[valid]

    row = {
        "split": split_name,
        "horizon_hours": horizon,
        "target": target,
        "n": len(actual),
        "mae": np.nan,
        "rmse": np.nan,
        "brier_score": np.nan,
    }

    if len(actual) == 0:
        return row

    if kind == "wind_direction":
        # Wind direction is circular: 359° and 1° are only 2° apart.
        errors = np.abs((predicted - actual + 180) % 360 - 180)
    elif kind == "rain_event":
        # The baseline uses the previous hour's event (0 or 1) as its probability.
        row["brier_score"] = float(np.mean((predicted - actual) ** 2))
        return row
    else:
        errors = predicted - actual

    row["mae"] = float(np.mean(np.abs(errors)))
    row["rmse"] = float(np.sqrt(np.mean(errors**2)))
    return row


def main():
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)

    data = pd.read_csv(DATA_PATH)
    required_columns = {
        "timestamp_utc",
        "PM25_ug_m3",
        "pm25_observed",
        "PRECTOTCORR",
    }
    missing_columns = required_columns.difference(data.columns)
    if missing_columns:
        raise ValueError(f"Dataset is missing columns: {sorted(missing_columns)}")

    data["_timestamp"] = pd.to_datetime(
        data["timestamp_utc"], utc=True, errors="coerce"
    )
    data = (
        data.dropna(subset=["_timestamp"])
        .sort_values("_timestamp")
        .drop_duplicates("_timestamp")
        .reset_index(drop=True)
    )

    horizon_hours = int(config["forecast"]["horizon_hours"])
    weather_targets = config["modeling"]["weather_targets"]
    rain_threshold = float(
        config["forecast"]["rain_probability_event_threshold_mm"]
    )

    modeling = config["modeling"]
    splits = {
        "validation": (
            pd.Timestamp(modeling["validation_start_utc"]),
            pd.Timestamp(modeling["validation_end_utc"]),
        ),
        "test": (
            pd.Timestamp(modeling["test_start_utc"]),
            pd.Timestamp(modeling["test_end_utc"]),
        ),
    }

    timestamps = data["_timestamp"].array.asi8
    split_masks = {
        name: (
            (data["_timestamp"] >= start)
            & (data["_timestamp"] <= end)
        ).to_numpy()
        for name, (start, end) in splits.items()
    }

    rows = []
    row_count = len(data)

    for horizon in range(1, horizon_hours + 1):
        target_indices = np.arange(horizon, row_count)
        origin_indices = target_indices - horizon

        # Confirm the rows really are exactly the requested number of hours apart.
        expected_ns = pd.Timedelta(hours=horizon).value
        hourly_aligned = (
            timestamps[target_indices] - timestamps[origin_indices]
        ) == expected_ns

        for split_name, target_in_split in split_masks.items():
            valid_origin_target = (
                hourly_aligned & target_in_split[target_indices]
            )

            for target in weather_targets:
                if target not in data.columns:
                    raise ValueError(f"Weather target not found: {target}")

                values = pd.to_numeric(data[target], errors="coerce").to_numpy(
                    dtype=float
                )
                actual = values[target_indices]
                predicted = values[origin_indices]

                kind = "wind_direction" if target == "WD10M" else "continuous"
                rows.append(
                    metric_row(
                        split_name,
                        horizon,
                        target,
                        actual[valid_origin_target],
                        predicted[valid_origin_target],
                        kind,
                    )
                )

            # Persistence probability for rain: repeat the last observed
            # hour's rain/no-rain event.
            rain = pd.to_numeric(
                data["PRECTOTCORR"], errors="coerce"
            ).to_numpy(dtype=float)
            rain_valid = (
                valid_origin_target
                & np.isfinite(rain[target_indices])
                & np.isfinite(rain[origin_indices])
            )
            actual_rain_event = (
                rain[target_indices[rain_valid]] > rain_threshold
            ).astype(float)
            predicted_rain_event = (
                rain[origin_indices[rain_valid]] > rain_threshold
            ).astype(float)
            rows.append(
                metric_row(
                    split_name,
                    horizon,
                    "rain_event_probability",
                    actual_rain_event,
                    predicted_rain_event,
                    "rain_event",
                )
            )

            # PM2.5 is scored only when both the forecast origin and target
            # have an observed station measurement. No gap filling is done.
            pm25 = pd.to_numeric(
                data["PM25_ug_m3"], errors="coerce"
            ).to_numpy(dtype=float)
            observed = data["pm25_observed"].fillna(0).to_numpy() == 1
            pm_valid = (
                valid_origin_target
                & observed[target_indices]
                & observed[origin_indices]
                & np.isfinite(pm25[target_indices])
                & np.isfinite(pm25[origin_indices])
            )
            rows.append(
                metric_row(
                    split_name,
                    horizon,
                    "PM25_ug_m3_station_level",
                    pm25[target_indices[pm_valid]],
                    pm25[origin_indices[pm_valid]],
                )
            )

    metrics = pd.DataFrame(rows)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(OUTPUT_PATH, index=False)

    print(f"Saved all horizon metrics to: {OUTPUT_PATH}")
    print("Showing required horizon checks: 1 hour and 24 hours")
    required = metrics[metrics["horizon_hours"].isin([1, horizon_hours])]
    print(required.to_string(index=False, float_format=lambda value: f"{value:.3f}"))


if __name__ == "__main__":
    main()