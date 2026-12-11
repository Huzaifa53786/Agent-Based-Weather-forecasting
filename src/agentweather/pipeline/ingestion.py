"""Bounded, replay-safe Open-Meteo data ingestion."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from agentweather.config import LocationConfig, LocationRegistry
from agentweather.domain import Location, SourceQuery
from agentweather.errors import SourceFetchError
from agentweather.sources.open_meteo import OpenMeteoWeatherAdapter
from agentweather.sources.open_meteo_air_quality import OpenMeteoAirQualityAdapter
from agentweather.storage.sqlite import persist_source_values, record_event

ARCHIVE_VARIABLES = (
    "temperature_c",
    "relative_humidity_pct",
    "precipitation_mm",
    "wind_speed_m_s",
    "wind_direction_deg",
)
HISTORICAL_FORECAST_VARIABLES = ("precipitation_probability_pct", "uv_index")
FORECAST_VARIABLES = (
    *ARCHIVE_VARIABLES,
    *HISTORICAL_FORECAST_VARIABLES,
)
AIR_QUALITY_FORECAST_VARIABLES = (
    "aqi",
    "aqi_pm2_5",
    "aqi_pm10",
    "aqi_no2",
    "aqi_ozone",
    "aqi_so2",
    "aqi_co",
    "uv_index_cams",
)


def _location(registry: LocationRegistry, item: LocationConfig) -> Location:
    return Location(
        location_id=item.location_id,
        name=item.name,
        latitude=item.latitude,
        longitude=item.longitude,
        timezone=registry.city.timezone,
    )


def _chunks(
    start: datetime, end: datetime, chunk_days: int = 30
) -> Iterator[tuple[datetime, datetime]]:
    cursor = start
    while cursor < end:
        next_cursor = min(cursor + timedelta(days=chunk_days), end)
        yield cursor, next_cursor
        cursor = next_cursor


def backfill_weather(
    registry: LocationRegistry,
    database_path: Path,
    start_utc: datetime,
    end_utc: datetime,
    *,
    request_delay_seconds: float = 0.2,
) -> dict[str, object]:
    """Backfill historical weather in small UTC windows; continue on partial failure."""
    if start_utc.tzinfo is None or end_utc.tzinfo is None or start_utc >= end_utc:
        raise ValueError("Backfill timestamps must be timezone-aware and start before end")
    if (start_utc.minute, start_utc.second, start_utc.microsecond) != (0, 0, 0):
        raise ValueError("Backfill start must align to a UTC hour")
    if (end_utc.minute, end_utc.second, end_utc.microsecond) != (0, 0, 0):
        raise ValueError("Backfill end must align to a UTC hour")
    if end_utc - start_utc > timedelta(days=366 * 5):
        raise ValueError("Weather backfill cannot exceed five years")
    start_utc, end_utc = start_utc.astimezone(UTC), end_utc.astimezone(UTC)
    run_id = str(uuid4())
    successes = 0
    stored_rows = 0
    errors: list[dict[str, str]] = []
    products = (
        (OpenMeteoWeatherAdapter("archive", archive_model="era5"), ARCHIVE_VARIABLES),
        (
            OpenMeteoWeatherAdapter("historical_forecast"),
            HISTORICAL_FORECAST_VARIABLES,
        ),
    )
    for configured in registry.locations:
        location = _location(registry, configured)
        for adapter, variables in products:
            for chunk_start, chunk_end in _chunks(start_utc, end_utc):
                query = SourceQuery(location, chunk_start, chunk_end, variables)
                try:
                    rows = adapter.fetch(query)
                    stored_rows += persist_source_values(database_path, rows)
                    successes += 1
                except (SourceFetchError, ValueError) as exc:
                    errors.append(
                        {
                            "location_id": location.location_id,
                            "product": adapter.kind,
                            "start_utc": chunk_start.isoformat(),
                            "error": str(exc),
                        }
                    )
                time.sleep(max(0.0, request_delay_seconds))
    summary: dict[str, object] = {
        "run_id": run_id,
        "start_utc": start_utc.isoformat(),
        "end_utc_exclusive": end_utc.isoformat(),
        "requests_succeeded": successes,
        "stored_record_count": stored_rows,
        "error_count": len(errors),
        "errors": errors,
        "data_status": "partial" if errors else ("complete" if stored_rows else "empty"),
        "attribution": "Weather data by Open-Meteo.com (CC BY 4.0 attribution)",
    }
    record_event(
        database_path,
        "ingestion",
        str(summary["data_status"]),
        summary,
        run_id=run_id,
    )
    return summary


def ingest_live_forecast(
    registry: LocationRegistry,
    database_path: Path,
    origin_utc: datetime,
    *,
    location_ids: tuple[str, ...] | None = None,
) -> dict[str, object]:
    """Persist 48 hours of provider forecast inputs for a future 24-hour point."""
    if origin_utc.tzinfo is None:
        raise ValueError("origin_utc must be timezone-aware")
    origin_utc = origin_utc.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    end = origin_utc + timedelta(hours=49)
    run_id = str(uuid4())
    fetched = 0
    errors = []
    adapter = OpenMeteoWeatherAdapter("forecast")
    configured_locations = registry.locations
    if location_ids is not None:
        requested = set(location_ids)
        available = {item.location_id for item in registry.locations}
        unknown = requested - available
        if unknown:
            raise ValueError(f"Unknown location IDs: {', '.join(sorted(unknown))}")
        configured_locations = tuple(
            item for item in registry.locations if item.location_id in requested
        )
        if not configured_locations:
            raise ValueError("At least one location ID is required for forecast ingestion")
    for configured in configured_locations:
        location = _location(registry, configured)
        query = SourceQuery(location, origin_utc, end, FORECAST_VARIABLES)
        try:
            values = adapter.fetch(query)
            fetched += persist_source_values(database_path, values)
        except (SourceFetchError, ValueError) as exc:
            if isinstance(exc, SourceFetchError) and "unexpected unit for uv_index" in str(exc):
                errors.append(
                    {
                        "location_id": location.location_id,
                        "variable": "uv_index",
                        "error": str(exc),
                    }
                )
                core_variables = tuple(
                    variable for variable in FORECAST_VARIABLES if variable != "uv_index"
                )
                core_query = SourceQuery(location, origin_utc, end, core_variables)
                try:
                    values = adapter.fetch(core_query)
                    fetched += persist_source_values(database_path, values)
                except (SourceFetchError, ValueError) as retry_exc:
                    errors.append(
                        {
                            "location_id": location.location_id,
                            "variable": "core_weather",
                            "error": str(retry_exc),
                        }
                    )
            else:
                errors.append({"location_id": location.location_id, "error": str(exc)})
    summary: dict[str, object] = {
        "run_id": run_id,
        "origin_utc": origin_utc.isoformat(),
        "target_utc": (origin_utc + timedelta(hours=24)).isoformat(),
        "stored_record_count": fetched,
        "error_count": len(errors),
        "errors": errors,
        "status": "partial" if errors else ("complete" if fetched else "empty"),
        "source_id": "open_meteo",
        "source_product": "open_meteo_forecast_best_match",
        "attribution": "Weather data by Open-Meteo.com",
    }
    record_event(
        database_path,
        "ingestion_forecast",
        str(summary["status"]),
        summary,
        run_id=run_id,
    )
    return summary


def ingest_live_air_quality_forecast(
    registry: LocationRegistry,
    database_path: Path,
    origin_utc: datetime,
    *,
    location_ids: tuple[str, ...] | None = None,
) -> dict[str, object]:
    """Persist CAMS grid U.S. AQI sub-indices and a UV fallback forecast."""
    if origin_utc.tzinfo is None or origin_utc.utcoffset() is None:
        raise ValueError("origin_utc must be timezone-aware")
    origin_utc = origin_utc.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    end = origin_utc + timedelta(hours=49)
    configured_locations = registry.locations
    if location_ids is not None:
        requested = set(location_ids)
        available = {item.location_id for item in registry.locations}
        unknown = requested - available
        if unknown:
            raise ValueError(f"Unknown location IDs: {', '.join(sorted(unknown))}")
        configured_locations = tuple(
            item for item in registry.locations if item.location_id in requested
        )
        if not configured_locations:
            raise ValueError("At least one location ID is required for air-quality ingestion")

    adapter = OpenMeteoAirQualityAdapter()
    stored = 0
    errors: list[dict[str, str]] = []
    run_id = str(uuid4())
    for configured in configured_locations:
        location = _location(registry, configured)
        query = SourceQuery(location, origin_utc, end, AIR_QUALITY_FORECAST_VARIABLES)
        try:
            stored += persist_source_values(database_path, adapter.fetch(query))
        except (SourceFetchError, ValueError) as exc:
            errors.append({"location_id": location.location_id, "error": str(exc)})

    summary: dict[str, object] = {
        "run_id": run_id,
        "source_id": "open_meteo",
        "source_product": "open_meteo_cams_global_air_quality_forecast",
        "location_count": len(configured_locations),
        "stored_record_count": stored,
        "error_count": len(errors),
        "errors": errors,
        "status": "partial" if errors else ("complete" if stored else "empty"),
        "aqi_semantics": "modeled area-grid U.S. AQI; not a station observation",
        "attribution": "Air quality data from CAMS Global via Open-Meteo.com",
    }
    record_event(
        database_path,
        "ingestion_air_quality",
        str(summary["status"]),
        summary,
        run_id=run_id,
    )
    return summary
