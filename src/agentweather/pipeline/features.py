"""Leakage-safe 24-hour target and feature construction."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pandas as pd
from pandas import Timestamp

from agentweather.pipeline.ingestion import FORECAST_VARIABLES
from agentweather.storage.sqlite import read_weather_rows

FEATURE_SCHEMA_VERSION = "weather-lags-v2-circular-wind"
LAG_HOURS = (1, 3, 6, 24)
ROLLING_HOURS = (3, 6, 24)
TARGETS = {
    "temperature_c": ("°C", "Weather", "linear"),
    "precipitation_mm": ("mm", "Weather", "nonnegative"),
    "precipitation_probability_pct": ("%", "Weather", "percentage"),
    "relative_humidity_pct": ("%", "Weather", "percentage"),
    "uv_index": ("index", "Weather", "nonnegative"),
    "wind_speed_m_s": ("m/s", "Weather", "nonnegative"),
    "wind_direction_deg": ("°", "Weather", "circular"),
    "aqi": ("AQI", "Air quality", "gated"),
}


def load_weather_frame(
    database_path: Path,
    *,
    location_id: str | None = None,
    start_utc: datetime | None = None,
    include_forecasts: bool = True,
) -> pd.DataFrame:
    """Pivot safe persisted source rows into a location-hour-variable frame."""
    rows = read_weather_rows(
        database_path,
        location_id=location_id,
        start_utc=start_utc,
        variables=FORECAST_VARIABLES,
    )
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows)
    if not include_forecasts:
        frame = frame[frame["semantics"].isin(["reanalysis", "historical_forecast"])]
    if frame.empty:
        return pd.DataFrame()
    frame["event_time_utc"] = pd.to_datetime(frame["event_time_utc"], utc=True)
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    # A forecast row is preferred for the current view; historical training
    # records remain the selected source for the time range they cover.
    frame["_priority"] = (
        frame["semantics"].map({"forecast": 3, "historical_forecast": 2, "reanalysis": 1}).fillna(0)
    )
    frame = frame.sort_values(["_priority", "fetched_at_utc"])
    frame = frame.drop_duplicates(["location_id", "event_time_utc", "variable"], keep="last")
    values = frame.pivot(
        index=["location_id", "event_time_utc"], columns="variable", values="value"
    ).reset_index()
    values.columns.name = None
    return values.sort_values(["location_id", "event_time_utc"]).reset_index(drop=True)


def build_supervised_dataset(
    frame: pd.DataFrame,
    locations: tuple[Any, ...],
    *,
    target: str,
    horizon_hours: int = 24,
) -> pd.DataFrame:
    """Build one cross-location training table from exact hourly 24h joins.

    Candidate features only use the origin row and its past. Target values are
    joined at the exact requested UTC horizon; gaps never get bridged.
    """
    if target not in TARGETS:
        raise ValueError(f"Unsupported target: {target}")
    if target == "aqi":
        raise ValueError(
            "AQI training is disabled until an approved, complete station source exists"
        )
    if horizon_hours != 24:
        raise ValueError("This project only supports an exact 24-hour forecast horizon")
    if frame.empty:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    config = {location.location_id: location for location in locations}
    for location_id, group in frame.groupby("location_id", sort=True):
        group = group.sort_values("event_time_utc").set_index("event_time_utc")
        group = group[~group.index.duplicated(keep="last")]
        indexed = group.reindex(
            pd.date_range(
                group.index.min(), group.index.max(), freq="h", tz="UTC", name="event_time_utc"
            )
        )
        target_series = (
            indexed[target] if target in indexed else pd.Series(index=indexed.index, dtype=float)
        )
        future_target = target_series.shift(-horizon_hours)
        for origin in indexed.index:
            target_index = origin + pd.Timedelta(hours=horizon_hours)
            if target_index not in indexed.index:
                continue
            target_value = future_target.loc[origin]
            if pd.isna(target_value):
                continue
            config_location = config.get(location_id)
            if config_location is None:
                continue
            sample: dict[str, Any] = {
                "location_id": location_id,
                "latitude": config_location.latitude,
                "longitude": config_location.longitude,
                "origin_time_utc": origin.isoformat(),
                "target_time_utc": target_index.isoformat(),
                "target": float(target_value),
                "baseline": float(indexed.loc[origin, target])
                if pd.notna(indexed.loc[origin, target])
                else float("nan"),
            }
            _append_weather_features(sample, indexed, origin)
            sample["hour_sin"] = _cyclical(origin.hour, 24)
            sample["hour_cos"] = _cyclical(origin.hour, 24, cosine=True)
            sample["day_of_year_sin"] = _cyclical(origin.dayofyear, 366)
            sample["day_of_year_cos"] = _cyclical(origin.dayofyear, 366, cosine=True)
            rows.append(sample)
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values(["target_time_utc", "location_id"]).reset_index(drop=True)


def build_origin_features(
    frame: pd.DataFrame,
    locations: tuple[Any, ...],
    origin_utc: datetime,
) -> pd.DataFrame:
    """Build the shared model input row for the same exact origin across sites."""
    if origin_utc.tzinfo is None:
        raise ValueError("origin_utc must be timezone-aware")
    origin = pd.Timestamp(origin_utc.astimezone(UTC))
    result: list[dict[str, Any]] = []
    for location in locations:
        group = frame[frame["location_id"] == location.location_id].copy()
        if group.empty:
            continue
        group["event_time_utc"] = pd.to_datetime(group["event_time_utc"], utc=True)
        group = group.sort_values("event_time_utc").set_index("event_time_utc")
        group = group[~group.index.duplicated(keep="last")]
        if origin not in group.index:
            continue
        group = group.reindex(
            pd.date_range(
                min(group.index.min(), origin - pd.Timedelta(hours=max(LAG_HOURS))),
                origin,
                freq="h",
                tz="UTC",
                name="event_time_utc",
            )
        )
        if origin not in group.index:
            continue
        sample: dict[str, Any] = {
            "location_id": location.location_id,
            "latitude": location.latitude,
            "longitude": location.longitude,
            "origin_time_utc": origin.isoformat(),
        }
        _append_weather_features(sample, group, origin)
        sample["hour_sin"] = _cyclical(origin.hour, 24)
        sample["hour_cos"] = _cyclical(origin.hour, 24, cosine=True)
        sample["day_of_year_sin"] = _cyclical(origin.dayofyear, 366)
        sample["day_of_year_cos"] = _cyclical(origin.dayofyear, 366, cosine=True)
        result.append(sample)
    return pd.DataFrame(result)


def _number(value: object) -> float:
    return float(cast(Any, value)) if pd.notna(value) else float("nan")


def _append_weather_features(
    sample: dict[str, Any], indexed: pd.DataFrame, origin: pd.Timestamp
) -> None:
    """Append current, lagged, and rolling inputs with circular wind encoding."""
    for variable in FORECAST_VARIABLES:
        series = (
            indexed[variable]
            if variable in indexed
            else pd.Series(index=indexed.index, dtype=float)
        )
        _add_feature_value(sample, variable, "current", _number(series.loc[origin]))
        for lag in LAG_HOURS:
            past = origin - pd.Timedelta(hours=lag)
            value = _number(series.loc[past]) if past in indexed.index else float("nan")
            _add_feature_value(sample, variable, f"lag_{lag}h", value)
        for window in ROLLING_HOURS:
            prior = (
                indexed.loc[:origin].tail(window)[variable]
                if variable in indexed
                else pd.Series(dtype=float)
            )
            if variable == "wind_direction_deg":
                degrees = [float(value) for value in prior.dropna()]
                if degrees:
                    radians = [math.radians(value % 360) for value in degrees]
                    sin_value = sum(math.sin(value) for value in radians) / len(radians)
                    cos_value = sum(math.cos(value) for value in radians) / len(radians)
                else:
                    sin_value = cos_value = float("nan")
                sample[f"wind_direction_sin_mean_{window}h"] = sin_value
                sample[f"wind_direction_cos_mean_{window}h"] = cos_value
            else:
                sample[f"{variable}_mean_{window}h"] = (
                    float(prior.mean()) if prior.notna().any() else float("nan")
                )


def _add_feature_value(sample: dict[str, Any], variable: str, suffix: str, value: float) -> None:
    if variable == "wind_direction_deg":
        if math.isfinite(value):
            angle = math.radians(value % 360)
            sample[f"wind_direction_sin_{suffix}"] = math.sin(angle)
            sample[f"wind_direction_cos_{suffix}"] = math.cos(angle)
        else:
            sample[f"wind_direction_sin_{suffix}"] = float("nan")
            sample[f"wind_direction_cos_{suffix}"] = float("nan")
    else:
        sample[f"{variable}_{suffix}"] = value


def _cyclical(value: int, period: int, *, cosine: bool = False) -> float:
    angle = 2 * math.pi * value / period
    return math.cos(angle) if cosine else math.sin(angle)


def target_freshness(database_path: Path) -> datetime | None:
    """Return the newest persisted weather event in UTC for status displays."""
    frame = load_weather_frame(database_path)
    if frame.empty:
        return None
    value = pd.to_datetime(frame["event_time_utc"], utc=True).max()
    return Timestamp(value).to_pydatetime().astimezone(UTC)
