"""Cached, read-only dashboard queries."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from agentweather.storage.sqlite import (  # noqa: E402
    database_summary,
    latest_forecasts,
    list_events,
    list_models,
    read_weather_rows,
)


@st.cache_data(ttl="1m")
def summary(database_path: str) -> dict:
    return database_summary(Path(database_path))


@st.cache_data(ttl="1m")
def forecasts(database_path: str, location_id: str | None = None) -> list[dict]:
    return latest_forecasts(Path(database_path), location_id=location_id)


@st.cache_data(ttl="1m")
def events(database_path: str, event_type: str | None = None, limit: int = 100) -> list[dict]:
    return list_events(Path(database_path), event_type=event_type, limit=limit)


@st.cache_data(ttl="1m")
def models(database_path: str) -> list[dict]:
    return list_models(Path(database_path))


@st.cache_data(ttl="1m")
def weather(database_path: str, location_id: str, variable: str) -> pd.DataFrame:
    rows = read_weather_rows(Path(database_path), location_id=location_id, variables=(variable,))
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows)
    frame["event_time_utc"] = pd.to_datetime(frame["event_time_utc"], utc=True)
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame["source_metadata"] = frame["source_metadata_json"].map(json.loads)
    return frame.sort_values("event_time_utc")
