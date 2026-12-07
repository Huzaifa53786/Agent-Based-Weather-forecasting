import pandas as pd
import requests
from agentweather.live_air_quality import fetch_live_air_quality


API_URL = "https://api.open-meteo.com/v1/forecast"
LATITUDE = 24.86414
LONGITUDE = 67.07087

CURRENT_FIELDS = [
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "wind_speed_10m",
    "wind_direction_10m",
    "surface_pressure",
]

HOURLY_FIELDS = CURRENT_FIELDS


def fetch_live_weather(horizon_hours=24):
    """Return current conditions and the next N hourly forecast rows."""
    if horizon_hours < 1:
        raise ValueError("horizon_hours must be at least 1")

    params = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "current": ",".join(CURRENT_FIELDS),
        "hourly": ",".join(HOURLY_FIELDS),
        # Include the current hour, then select the next 24 full hourly rows.
        "forecast_hours": horizon_hours + 1,
        "timezone": "UTC",
        "temperature_unit": "celsius",
        "wind_speed_unit": "ms",
        "precipitation_unit": "mm",
    }

    try:
        response = requests.get(API_URL, params=params, timeout=20)
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise RuntimeError(f"Live weather request failed: {exc}") from exc

    current = payload.get("current", {})
    hourly = payload.get("hourly", {})

    missing_current = [field for field in CURRENT_FIELDS if field not in current]
    missing_hourly = [field for field in ["time", *HOURLY_FIELDS] if field not in hourly]

    if missing_current or missing_hourly:
        raise ValueError(
            f"Weather response is missing fields. "
            f"Current: {missing_current}; hourly: {missing_hourly}"
        )

    current_time = pd.to_datetime(current["time"], utc=True)
    current_hour = current_time.floor("h")

    forecast = pd.DataFrame(
        {
            "timestamp_utc": pd.to_datetime(hourly["time"], utc=True),
            "temperature_2m_c": hourly["temperature_2m"],
            "relative_humidity_2m_pct": hourly["relative_humidity_2m"],
            "precipitation_mm": hourly["precipitation"],
            "wind_speed_10m_ms": hourly["wind_speed_10m"],
            "wind_direction_10m_deg": hourly["wind_direction_10m"],
            "surface_pressure_hpa": hourly["surface_pressure"],
        }
    ).sort_values("timestamp_utc")

    # Exclude the current hour so these are 24 future hourly forecasts.
    forecast = forecast.loc[
        (forecast["timestamp_utc"] > current_hour)
        & (
            forecast["timestamp_utc"]
            <= current_hour + pd.Timedelta(hours=horizon_hours)
        )
    ].reset_index(drop=True)

    if len(forecast) != horizon_hours:
        raise ValueError(
            f"Expected {horizon_hours} future hourly rows; received {len(forecast)}."
        )

    forecast["city"] = "Karachi"
    forecast["weather_source"] = "Open-Meteo"

    current_conditions = {
        "city": "Karachi",
        "weather_source": "Open-Meteo",
        "timestamp_utc": current_time,
        "retrieved_at_utc": pd.Timestamp.now(tz="UTC"),
        "temperature_2m_c": float(current["temperature_2m"]),
        "relative_humidity_2m_pct": float(current["relative_humidity_2m"]),
        "precipitation_mm": float(current["precipitation"]),
        "wind_speed_10m_ms": float(current["wind_speed_10m"]),
        "wind_direction_10m_deg": float(current["wind_direction_10m"]),
        "surface_pressure_hpa": float(current["surface_pressure"]),
        "interval_seconds": int(current.get("interval", 3600)),
    }

    return current_conditions, forecast