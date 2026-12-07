from pathlib import Path
import sys
import tomllib

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentweather.aqi import (  # noqa: E402
    aqi_category,
    forecast_24h_aqi,
    pm25_nowcast,
    pm25_to_aqi,
)


CONFIG_PATH = ROOT / "config" / "project.toml"
OPENAQ_PATH = ROOT / "data" / "raw" / "openaq_karachi_pm25_hourly.csv"
CURRENT_PATH = ROOT / "reports" / "air_quality_current.csv"
FORECAST_PATH = ROOT / "reports" / "air_quality_forecast.csv"


def flags_are_true(flags):
    """Parse OpenAQ flags whether pandas read them as bools or strings."""
    if pd.api.types.is_bool_dtype(flags):
        return flags.fillna(True)

    return (
        flags.astype("string")
        .str.strip()
        .str.lower()
        .isin(["true", "1", "yes"])
    )


def main():
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)

    project = config["project"]
    source = config["sources"]["air_quality"]
    aqi_config = config["aqi"]

    data = pd.read_csv(OPENAQ_PATH)
    data = data[
        (data["parameter"].astype(str).str.lower() == "pm25")
        & (data["sensor_id"] == int(source["sensor_id"]))
        & (data["location_id"] == int(source["location_id"]))
    ].copy()

    if data.empty:
        raise ValueError("No PM2.5 rows found for the configured OpenAQ sensor.")

    data["_period_start"] = pd.to_datetime(
        data["period_start_utc"], utc=True, errors="coerce"
    )
    data["_period_end"] = pd.to_datetime(
        data["period_end_utc"], utc=True, errors="coerce"
    )
    data["value"] = pd.to_numeric(data["value"], errors="coerce")
    data["coverage_percent"] = pd.to_numeric(
        data["coverage_percent"], errors="coerce"
    )

    flagged = flags_are_true(data["has_flags"])
    valid = (
        data["_period_start"].notna()
        & data["_period_end"].notna()
        & data["value"].notna()
        & (data["value"] >= 0)
        & data["coverage_percent"].ge(100.0)
        & ~flagged
    )
    clean = data.loc[valid].sort_values("_period_start").copy()

    if clean.empty:
        raise ValueError("No unflagged, complete PM2.5 hourly records remain.")

    pm25 = pd.Series(
        clean["value"].to_numpy(dtype=float),
        index=pd.DatetimeIndex(clean["_period_start"]),
        name="PM25_ug_m3",
    )
    pm25 = pm25.groupby(level=0).mean().sort_index()

    latest_row = clean.sort_values("_period_end").iloc[-1]
    latest_period_start = pd.Timestamp(latest_row["_period_start"])
    latest_available = pd.Timestamp(latest_row["_period_end"])
    latest_value = float(latest_row["value"])

    now_utc = pd.Timestamp.now(tz="UTC")
    data_age_hours = max(
        0.0,
        (now_utc - latest_available).total_seconds() / 3600.0,
    )
    max_age_hours = float(aqi_config["max_input_age_hours"])
    fresh = data_age_hours <= max_age_hours

    nowcast_pm25 = pm25_nowcast(
        pm25,
        as_of=latest_period_start,
    )
    nowcast_aqi = pm25_to_aqi(nowcast_pm25)
    nowcast_category = aqi_category(nowcast_aqi)

    if not fresh:
        current_status = "stale_input"
    elif nowcast_pm25 is None:
        current_status = "insufficient_recent_hours"
    else:
        current_status = "fresh"

    current_row = {
        "city": project["city"],
        "scope": source["scope"],
        "sensor_id": int(source["sensor_id"]),
        "location_id": int(source["location_id"]),
        "latest_period_start_utc": latest_period_start.isoformat(),
        "latest_available_utc": latest_available.isoformat(),
        "data_age_hours": round(data_age_hours, 2),
        "status": current_status,
        "usable_as_current": bool(fresh and nowcast_pm25 is not None),
        "last_available_nowcast_pm25_ug_m3": nowcast_pm25,
        "last_available_aqi_estimate": nowcast_aqi,
        "last_available_aqi_category": nowcast_category,
        "aqi_standard": aqi_config["standard"],
        "method": aqi_config["current_method"],
    }

    CURRENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([current_row]).to_csv(CURRENT_PATH, index=False)

    forecast_hours = int(config["forecast"]["horizon_hours"])
    future_times = pd.date_range(
        start=latest_period_start + pd.Timedelta(hours=1),
        periods=forecast_hours,
        freq="h",
    )

    if fresh:
        # Sparse station history supports persistence as the transparent PM2.5 baseline.
        pm25_forecast = pd.Series(
            latest_value,
            index=future_times,
            name="PM25_ug_m3",
        )
        forecast = forecast_24h_aqi(
            pm25,
            pm25_forecast,
            min_valid_hours=int(
                aqi_config["forecast_min_valid_hours_per_24h"]
            ),
        ).reset_index()

        forecast["pm25_forecast_ug_m3"] = latest_value
        forecast["status"] = np.where(
            forecast["aqi_estimate"].notna(),
            "available",
            "insufficient_24h_coverage",
        )
    else:
        forecast = pd.DataFrame(
            {
                "timestamp_utc": future_times,
                "pm25_24h_mean_ug_m3": np.nan,
                "valid_hours_in_window": 0,
                "aqi_estimate": np.nan,
                "aqi_category": None,
                "pm25_forecast_ug_m3": np.nan,
                "status": "stale_input",
            }
        )

    forecast["city"] = project["city"]
    forecast["scope"] = source["scope"]
    forecast["sensor_id"] = int(source["sensor_id"])
    forecast["location_id"] = int(source["location_id"])
    forecast["forecast_model"] = "naive_last_value"
    forecast["forecast_method"] = aqi_config["forecast_method"]
    forecast["aqi_standard"] = aqi_config["standard"]

    FORECAST_PATH.parent.mkdir(parents=True, exist_ok=True)
    forecast.to_csv(FORECAST_PATH, index=False)

    print(f"Saved current station AQI snapshot to: {CURRENT_PATH}")
    print(pd.DataFrame([current_row]).to_string(index=False))
    print(f"Saved PM2.5/AQI forecast to: {FORECAST_PATH}")
    print("Forecast preview:")
    print(
        forecast[
            [
                "timestamp_utc",
                "pm25_forecast_ug_m3",
                "pm25_24h_mean_ug_m3",
                "valid_hours_in_window",
                "aqi_estimate",
                "aqi_category",
                "status",
            ]
        ].head(3).to_string(index=False)
    )
    print("Final forecast hour:")
    print(forecast.tail(1).to_string(index=False))


if __name__ == "__main__":
    main()