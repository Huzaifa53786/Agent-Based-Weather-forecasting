from decimal import Decimal, ROUND_DOWN
import math

import numpy as np
import pandas as pd


# EPA's current PM2.5 concentration and AQI breakpoint intervals.
PM25_BREAKPOINTS = [
    (0.0, 9.0, 0, 50),
    (9.1, 35.4, 51, 100),
    (35.5, 55.4, 101, 150),
    (55.5, 125.4, 151, 200),
    (125.5, 225.4, 201, 300),
    (225.5, 325.4, 301, 500),
]


def pm25_to_aqi(concentration_ug_m3):
    """Convert a PM2.5 concentration in µg/m³ to an integer EPA AQI."""
    if concentration_ug_m3 is None or pd.isna(concentration_ug_m3):
        return None

    concentration = float(concentration_ug_m3)
    if not math.isfinite(concentration) or concentration < 0:
        return None

    # EPA truncates PM2.5 concentration to one decimal place before conversion.
    concentration = float(
        Decimal(str(concentration)).quantize(
            Decimal("0.1"),
            rounding=ROUND_DOWN,
        )
    )

    for c_low, c_high, i_low, i_high in PM25_BREAKPOINTS:
        if c_low <= concentration <= c_high:
            raw_index = (
                (i_high - i_low)
                / (c_high - c_low)
                * (concentration - c_low)
                + i_low
            )
            return int(math.floor(raw_index + 0.5))

    # Extend the final hazardous interval for values above 325.4 µg/m³.
    c_low, c_high, i_low, i_high = PM25_BREAKPOINTS[-1]
    raw_index = (
        (i_high - i_low)
        / (c_high - c_low)
        * (concentration - c_low)
        + i_low
    )
    return int(math.floor(raw_index + 0.5))


def aqi_category(aqi):
    """Return the EPA category name for an integer AQI."""
    if aqi is None or pd.isna(aqi):
        return None
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Moderate"
    if aqi <= 150:
        return "Unhealthy for Sensitive Groups"
    if aqi <= 200:
        return "Unhealthy"
    if aqi <= 300:
        return "Very Unhealthy"
    return "Hazardous"


def _hourly_pm25_series(values):
    """Normalize a PM2.5 Series to nonnegative UTC hourly values."""
    if not isinstance(values, pd.Series):
        raise TypeError("PM2.5 input must be a pandas Series with a datetime index.")
    if not isinstance(values.index, pd.DatetimeIndex):
        raise TypeError("PM2.5 input must have a DatetimeIndex.")

    series = values.copy()
    series.index = pd.to_datetime(series.index, utc=True).floor("h")
    series = pd.to_numeric(series, errors="coerce").astype(float)
    series = series.where(series >= 0)

    # If duplicate samples exist within an hour, aggregate available values.
    return series.groupby(level=0).mean().sort_index()


def pm25_nowcast(hourly_pm25, as_of=None):
    """
    Compute the EPA-style 12-hour weighted PM2.5 NowCast concentration.

    Returns None when fewer than two of the latest three hourly values are valid.
    """
    series = _hourly_pm25_series(hourly_pm25)
    if series.empty:
        return None

    if as_of is None:
        as_of_time = series.index.max()
    else:
        as_of_time = pd.Timestamp(as_of)
        if as_of_time.tzinfo is None:
            as_of_time = as_of_time.tz_localize("UTC")
        else:
            as_of_time = as_of_time.tz_convert("UTC")
        as_of_time = as_of_time.floor("h")

    hours = pd.date_range(end=as_of_time, periods=12, freq="h")
    window = series.reindex(hours)

    if window.iloc[-3:].notna().sum() < 2:
        return None

    valid = window.dropna()
    if valid.empty:
        return None

    maximum = float(valid.max())
    minimum = float(valid.min())

    if maximum <= 0:
        weight = 1.0
    else:
        weight = max(0.5, 1.0 - (maximum - minimum) / maximum)

    ages = (as_of_time - valid.index).total_seconds() / 3600.0
    weights = np.power(weight, ages)
    return float(np.sum(valid.to_numpy() * weights) / np.sum(weights))


def forecast_24h_aqi(hourly_history, hourly_pm25_forecast, min_valid_hours=24):
    """
    Convert rolling 24-hour PM2.5 averages to forecast AQI.

    Missing hours are preserved. With the default min_valid_hours=24, an AQI
    estimate is returned only when the entire rolling 24-hour window is valid.
    """
    if not 1 <= min_valid_hours <= 24:
        raise ValueError("min_valid_hours must be between 1 and 24.")

    history = _hourly_pm25_series(hourly_history)
    forecast = _hourly_pm25_series(hourly_pm25_forecast)

    combined = pd.concat([history, forecast]).sort_index()
    combined = combined[~combined.index.duplicated(keep="last")]

    rows = []
    for forecast_time in forecast.index:
        window_hours = pd.date_range(end=forecast_time, periods=24, freq="h")
        window = combined.reindex(window_hours)
        valid_count = int(window.notna().sum())

        if valid_count < min_valid_hours:
            mean_pm25 = None
            aqi = None
            category = None
        else:
            mean_pm25 = float(window.mean())
            aqi = pm25_to_aqi(mean_pm25)
            category = aqi_category(aqi)

        rows.append(
            {
                "timestamp_utc": forecast_time,
                "pm25_24h_mean_ug_m3": mean_pm25,
                "valid_hours_in_window": valid_count,
                "aqi_estimate": aqi,
                "aqi_category": category,
            }
        )

    return pd.DataFrame(rows).set_index("timestamp_utc")