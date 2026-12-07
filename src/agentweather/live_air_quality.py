from pathlib import Path
import os
import tomllib

import pandas as pd
import requests
from dotenv import dotenv_values

from agentweather.aqi import (
    aqi_category,
    forecast_24h_aqi,
    pm25_nowcast,
    pm25_to_aqi,
)


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "project.toml"
API_URL = "https://api.openaq.org/v3/sensors/{sensor_id}/hours"


def _get_api_key():
    key = (dotenv_values(ROOT / ".env").get("OPENAQ_API_KEY") or "").strip()

    if not key:
        try:
            import streamlit as st

            key = (st.secrets.get("OPENAQ_API_KEY") or "").strip()
        except Exception:
            key = ""

    if not key:
        key = (os.getenv("OPENAQ_API_KEY") or "").strip()

    if not key:
        raise RuntimeError(
            "OPENAQ_API_KEY is missing. Set it in the root .env file "
            "or in Streamlit app secrets."
        )

    return key


def _is_flagged(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return True
    return str(value).strip().lower() in {"true", "1", "yes"}


def fetch_live_air_quality():
    """Return the latest station AQI summary and a 24-hour AQI estimate."""
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)

    project = config["project"]
    source = config["sources"]["air_quality"]
    aqi_config = config["aqi"]

    sensor_id = int(source["sensor_id"])
    location_id = int(source["location_id"])
    api_key = _get_api_key()

    now = pd.Timestamp.now(tz="UTC")
    start = now - pd.Timedelta(hours=48)

    params = {
        "datetime_from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "datetime_to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "limit": 100,
        "page": 1,
    }
    headers = {"X-API-Key": api_key}

    try:
        response = requests.get(
            API_URL.format(sensor_id=sensor_id),
            headers=headers,
            params=params,
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise RuntimeError(f"OpenAQ request failed: {exc}") from exc

    records = []

    for row in payload.get("results", []):
        period = row.get("period") or {}
        start_time = (period.get("datetimeFrom") or {}).get("utc")
        end_time = (period.get("datetimeTo") or {}).get("utc")
        parameter = row.get("parameter") or {}
        coverage = row.get("coverage") or {}
        flag_info = row.get("flagInfo") or {}

        if not start_time or not end_time:
            continue
        if str(parameter.get("name", "")).lower() != "pm25":
            continue

        try:
            value = float(row["value"])
            coverage_percent = float(coverage["percentComplete"])
        except (KeyError, TypeError, ValueError):
            continue

        if value < 0 or coverage_percent < 100.0:
            continue
        if _is_flagged(flag_info.get("hasFlags")):
            continue

        records.append(
            {
                "period_start_utc": pd.to_datetime(start_time, utc=True),
                "period_end_utc": pd.to_datetime(end_time, utc=True),
                "pm25_ug_m3": value,
                "coverage_percent": coverage_percent,
            }
        )

    if not records:
        raise RuntimeError(
            "OpenAQ returned no complete, unflagged PM2.5 hours "
            "for this sensor in the last 48 hours."
        )

    data = pd.DataFrame(records).sort_values("period_start_utc")
    data = data.drop_duplicates("period_start_utc", keep="last")

    hourly_pm25 = pd.Series(
        data["pm25_ug_m3"].to_numpy(dtype=float),
        index=pd.DatetimeIndex(data["period_start_utc"]),
        name="PM25_ug_m3",
    )
    hourly_pm25 = hourly_pm25.groupby(level=0).mean().sort_index()

    latest = data.sort_values("period_end_utc").iloc[-1]
    latest_period_start = latest["period_start_utc"]
    latest_available = latest["period_end_utc"]
    latest_value = float(latest["pm25_ug_m3"])

    data_age_hours = max(
        0.0,
        (now - latest_available).total_seconds() / 3600.0,
    )
    fresh = data_age_hours <= float(aqi_config["max_input_age_hours"])

    nowcast_pm25 = pm25_nowcast(
        hourly_pm25,
        as_of=latest_period_start,
    )
    nowcast_aqi = pm25_to_aqi(nowcast_pm25)

    if not fresh:
        current_status = "stale_input"
    elif nowcast_pm25 is None:
        current_status = "insufficient_recent_hours"
    else:
        current_status = "fresh"

    current = {
        "city": project["city"],
        "scope": source["scope"],
        "sensor_id": sensor_id,
        "location_id": location_id,
        "latest_period_start_utc": latest_period_start,
        "latest_available_utc": latest_available,
        "data_age_hours": round(data_age_hours, 2),
        "status": current_status,
        "usable_as_current": current_status == "fresh",
        "latest_pm25_ug_m3": latest_value,
        "last_available_nowcast_pm25_ug_m3": nowcast_pm25,
        "last_available_aqi_estimate": nowcast_aqi,
        "last_available_aqi_category": aqi_category(nowcast_aqi),
        "aqi_standard": aqi_config["standard"],
        "method": aqi_config["current_method"],
    }

    horizon = int(config["forecast"]["horizon_hours"])
    future_times = pd.date_range(
        start=latest_period_start + pd.Timedelta(hours=1),
        periods=horizon,
        freq="h",
    )
    pm25_forecast = pd.Series(
        latest_value,
        index=future_times,
        name="PM25_ug_m3",
    )

    forecast = forecast_24h_aqi(
        hourly_pm25,
        pm25_forecast,
        min_valid_hours=int(aqi_config["forecast_min_valid_hours_per_24h"]),
    ).reset_index()

    if not fresh:
        forecast["status"] = "stale_input"
    else:
        forecast["status"] = forecast["aqi_estimate"].notna().map(
            {True: "available", False: "insufficient_24h_coverage"}
        )

    forecast["pm25_forecast_ug_m3"] = latest_value
    forecast["city"] = project["city"]
    forecast["scope"] = source["scope"]
    forecast["sensor_id"] = sensor_id
    forecast["location_id"] = location_id
    forecast["forecast_model"] = "naive_last_value"
    forecast["forecast_method"] = aqi_config["forecast_method"]
    forecast["aqi_standard"] = aqi_config["standard"]

    return current, forecast