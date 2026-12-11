"""Shared, accessible weather-dashboard elements."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import streamlit as st

KARACHI_TZ = ZoneInfo("Asia/Karachi")
METRIC_LABELS = {
    "aqi": "AQI · U.S. EPA method",
    "temperature_c": "Air temperature",
    "precipitation_mm": "Precipitation amount",
    "precipitation_probability_pct": "Rain probability",
    "relative_humidity_pct": "Relative humidity",
    "uv_index": "UV Index",
    "wind_speed_m_s": "Wind speed",
    "wind_direction_deg": "Wind direction",
}


def karachi_time(value: str | datetime | None) -> str:
    if not value:
        return "Unavailable"
    parsed = (
        datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(KARACHI_TZ).strftime("%d %b %Y, %I:%M %p PKT")


def selected_location() -> str:
    return st.session_state.get("area_id", "clifton_beach")


def alert_is_current(event: dict) -> bool:
    payload = event.get("payload", {})
    target = payload.get("target_time_utc")
    if not target:
        return False
    parsed = datetime.fromisoformat(target.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC) > datetime.now(UTC)


def page_header(title: str, subtitle: str) -> None:
    st.title(title, anchor=False)
    st.caption(subtitle)


def metric_grid(records: list[dict]) -> None:
    by_metric = {row["metric"]: row for row in records}
    for row_start in range(0, len(METRIC_LABELS), 4):
        columns = st.columns(4)
        items = list(METRIC_LABELS.items())[row_start : row_start + 4]
        for column, (metric, label) in zip(columns, items, strict=False):
            row = by_metric.get(metric)
            with column:
                with st.container(border=True):
                    st.markdown(f"**{label}**")
                    if row is None or row.get("value") is None:
                        st.metric(label, "—")
                        reason = (
                            row.get("reason")
                            if row
                            else "No forecast record exists for this metric."
                        )
                        st.caption(str(reason))
                        continue
                    value = float(row["value"])
                    value_text = _format_value(metric, value)
                    st.metric(label, value_text)
                    status = str(row.get("status", "unknown")).replace("_", " ").title()
                    model = row.get("model_version")
                    source = row.get("source_id") or "source unavailable"
                    source_product = row.get("provenance", {}).get("source_product", "")
                    if "cams_global" in source_product:
                        source = "CAMS Global grid via Open-Meteo"
                    st.caption(f"{status} · {source}" + (f" · {model}" if model else ""))
                    if metric == "aqi" and source_product:
                        st.caption("Area-grid estimate · not a station reading")
                    source_offset = row.get("provenance", {}).get("target_offset_minutes")
                    if source_offset:
                        st.caption(f"Nearest source step: {source_offset:+} min from target")
                    st.caption(f"Target: {karachi_time(row.get('target_time_utc'))}")


def freshness(records: list[dict]) -> tuple[str, str]:
    if not records:
        return "unavailable", "No forecast run has been recorded."
    newest = max(row["created_at_utc"] for row in records)
    parsed = datetime.fromisoformat(newest.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    age_seconds = max(0, (datetime.now(UTC) - parsed.astimezone(UTC)).total_seconds())
    if age_seconds > 2 * 3600:
        return (
            "stale",
            f"Last forecast record: {karachi_time(newest)} · {age_seconds / 3600:.1f} hours ago.",
        )
    return "fresh", f"Updated {karachi_time(newest)} · UTC {parsed.astimezone(UTC).isoformat()}"


def source_chart(frame: pd.DataFrame, *, variable: str) -> None:
    if frame.empty:
        st.info("No source history is available for this metric yet.")
        return
    historical = frame[frame["semantics"].isin(["reanalysis", "historical_forecast"])]
    if historical.empty:
        st.info("Only forecast input data exists; there is no historical context to chart.")
        return
    chart = historical[["event_time_utc", "value"]].rename(
        columns={"event_time_utc": "Time (UTC)", "value": variable}
    )
    chart = chart.dropna(subset=[variable]).sort_values("Time (UTC)")
    chart["Time (UTC)"] = chart["Time (UTC)"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if variable == "wind_direction_deg":
        radians = np.deg2rad(chart[variable].astype(float) % 360)
        chart["Wind direction sin"] = np.sin(radians)
        chart["Wind direction cos"] = np.cos(radians)
        series = [
            {
                "type": "line",
                "name": component,
                "encode": {"x": "Time (UTC)", "y": component},
                "showSymbol": False,
            }
            for component in ("Wind direction sin", "Wind direction cos")
        ]
        y_axis_name = "Circular components"
    else:
        series = [
            {"type": "line", "encode": {"x": "Time (UTC)", "y": variable}, "showSymbol": False}
        ]
        y_axis_name = variable
    options = {
        "dataset": {"source": chart.to_dict(orient="records")},
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 56, "right": 24, "top": 32, "bottom": 58},
        "xAxis": {"type": "time", "name": "Time (UTC)", "nameLocation": "middle", "nameGap": 34},
        "yAxis": {"type": "value", "name": y_axis_name},
        "series": series,
    }
    st.echarts_chart(
        options,
        height=320,
        alt=f"Historical {METRIC_LABELS.get(variable, variable)} values from source products; this is not the 24-hour forecast.",
    )
    st.caption(
        "Historical source values are reanalysis or historical forecast products, not station observations."
    )
    with st.expander("View chart data"):
        st.dataframe(
            historical[
                ["event_time_utc", "value", "unit", "semantics", "source_product"]
            ].sort_values("event_time_utc", ascending=False),
            hide_index=True,
            use_container_width=True,
            alt="Underlying timestamped source values, units, semantics, and product names for the chart.",
        )


def _format_value(metric: str, value: float) -> str:
    if metric == "aqi":
        return f"{round(value)} · {_aqi_category(value)}"
    if metric == "uv_index":
        return f"{value:.1f} · {_uv_category(value)}"
    if metric == "wind_direction_deg":
        compass = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
        return f"{value:.0f}° {compass[round(value / 45) % 8]}"
    if metric in {"relative_humidity_pct", "precipitation_probability_pct"}:
        return f"{value:.0f}%"
    if metric == "temperature_c":
        return f"{value:.1f} °C"
    if metric == "precipitation_mm":
        return f"{value:.1f} mm"
    if metric == "wind_speed_m_s":
        return f"{value:.1f} m/s"
    return f"{value:.1f} {'' if metric == 'uv_index' else 'AQI'}".strip()


def _aqi_category(value: float) -> str:
    index = round(value)
    if index <= 50:
        return "Good"
    if index <= 100:
        return "Moderate"
    if index <= 150:
        return "Unhealthy for sensitive groups"
    if index <= 200:
        return "Unhealthy"
    if index <= 300:
        return "Very unhealthy"
    return "Hazardous"


def _uv_category(value: float) -> str:
    if value < 3:
        return "Low"
    if value < 6:
        return "Moderate"
    if value < 8:
        return "High"
    if value < 11:
        return "Very high"
    return "Extreme"
