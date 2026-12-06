from pathlib import Path
import tomllib

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
WEATHER_PATH = ROOT / "data" / "raw" / "nasa_power_karachi_hourly.csv"
AIR_PATH = ROOT / "data" / "raw" / "openaq_karachi_pm25_hourly.csv"
OUTPUT_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"


def main():
    with CONFIG_PATH.open("rb") as config_file:
        config = tomllib.load(config_file)

    weather_columns = config["sources"]["weather"]["parameters"]
    timezone_name = config["project"]["timezone"]
    rain_threshold = config["forecast"]["rain_probability_event_threshold_mm"]

    weather = pd.read_csv(WEATHER_PATH)
    air = pd.read_csv(AIR_PATH)

    weather["timestamp_utc"] = pd.to_datetime(
        weather["timestamp_utc"],
        utc=True,
    )
    air["period_start_utc"] = pd.to_datetime(
        air["period_start_utc"],
        utc=True,
    )

    missing_columns = set(weather_columns) - set(weather.columns)
    if missing_columns:
        raise ValueError(f"Weather CSV is missing columns: {sorted(missing_columns)}")

    for column in weather_columns:
        weather[column] = pd.to_numeric(weather[column], errors="coerce")
        weather[column] = weather[column].replace(-999, np.nan)

    air["value"] = pd.to_numeric(air["value"], errors="coerce")
    air = air.drop_duplicates(subset="period_start_utc", keep="last")

    air_for_join = air[
        ["period_start_utc", "value", "has_flags", "coverage_percent"]
    ].rename(
        columns={
            "value": "PM25_ug_m3",
            "has_flags": "pm25_has_flags",
            "coverage_percent": "pm25_coverage_percent",
        }
    )

    merged = weather.merge(
        air_for_join,
        left_on="timestamp_utc",
        right_on="period_start_utc",
        how="left",
        validate="one_to_one",
    )
    merged = merged.drop(columns=["period_start_utc"])
    merged = merged.sort_values("timestamp_utc").reset_index(drop=True)

    merged["timestamp_local"] = (
        merged["timestamp_utc"].dt.tz_convert(timezone_name).astype(str)
    )

    direction_radians = np.deg2rad(merged["WD10M"] % 360)
    merged["WD10M_sin"] = np.sin(direction_radians)
    merged["WD10M_cos"] = np.cos(direction_radians)

    valid_precipitation = merged["PRECTOTCORR"].notna()
    merged["rain_event_gt_0_1mm"] = np.nan
    merged.loc[valid_precipitation, "rain_event_gt_0_1mm"] = (
        merged.loc[valid_precipitation, "PRECTOTCORR"] > rain_threshold
    ).astype(int)

    merged["pm25_observed"] = merged["PM25_ug_m3"].notna().astype("int8")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(OUTPUT_PATH, index=False)

    source_pm25_count = int(air["value"].notna().sum())
    matched_pm25_count = int(merged["PM25_ug_m3"].notna().sum())
    missing_weather_rows = int(merged[weather_columns].isna().any(axis=1).sum())

    print(f"Saved {len(merged):,} hourly rows to {OUTPUT_PATH.relative_to(ROOT)}")
    print(f"UTC range: {merged['timestamp_utc'].min()} through {merged['timestamp_utc'].max()}")
    print(f"PM2.5 records in raw file: {source_pm25_count:,}")
    print(f"PM2.5 records matched to weather: {matched_pm25_count:,}")
    print(f"PM2.5 records outside the weather range: {source_pm25_count - matched_pm25_count:,}")
    print(f"Weather rows with at least one missing value: {missing_weather_rows:,}")


if __name__ == "__main__":
    main()