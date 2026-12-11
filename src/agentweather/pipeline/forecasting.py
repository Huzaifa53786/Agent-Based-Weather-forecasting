"""Build and persist one provenance-rich forecast point at t+24 hours."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from agentweather.config import LocationRegistry
from agentweather.models.prediction import predict_active_models
from agentweather.pipeline.features import FEATURE_SCHEMA_VERSION
from agentweather.pipeline.ingestion import (
    AIR_QUALITY_FORECAST_VARIABLES,
    ingest_live_air_quality_forecast,
    ingest_live_forecast,
)
from agentweather.storage.sqlite import (
    insert_forecast_rows,
    read_weather_rows,
    record_event,
)

OUTPUTS: dict[str, str] = {
    "aqi": "AQI",
    "temperature_c": "°C",
    "precipitation_mm": "mm",
    "precipitation_probability_pct": "%",
    "relative_humidity_pct": "%",
    "uv_index": "index",
    "wind_speed_m_s": "m/s",
    "wind_direction_deg": "°",
}
WEATHER_MODEL_TARGETS = tuple(metric for metric in OUTPUTS if metric != "aqi")


def run_forecast_agent(
    registry: LocationRegistry,
    database_path: Path,
    *,
    origin_utc: datetime | None = None,
    run_id: str | None = None,
    fetch_live: bool = True,
    location_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Fetch if requested and write exactly one forecast point per metric/site."""
    origin = (
        (origin_utc or datetime.now(UTC)).astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    )
    target_time = origin + timedelta(hours=24)
    run = run_id or str(uuid4())
    ingestion = None
    air_quality_ingestion = None
    if fetch_live:
        ingestion = ingest_live_forecast(
            registry,
            database_path,
            origin,
            location_ids=location_ids,
        )
        air_quality_ingestion = ingest_live_air_quality_forecast(
            registry,
            database_path,
            origin,
            location_ids=location_ids,
        )
    model_predictions = predict_active_models(
        registry,
        database_path,
        origin,
        location_ids=location_ids,
    )
    selected_locations = registry.locations
    if location_ids is not None:
        selected_ids = set(location_ids)
        unknown = selected_ids - {item.location_id for item in registry.locations}
        if unknown:
            raise ValueError(f"Unknown location IDs: {', '.join(sorted(unknown))}")
        selected_locations = tuple(
            item for item in registry.locations if item.location_id in selected_ids
        )
        if not selected_locations:
            raise ValueError("At least one location ID is required for forecast generation")
    source_rows = read_weather_rows(
        database_path,
        location_id=selected_locations[0].location_id if len(selected_locations) == 1 else None,
        start_utc=target_time,
        variables=WEATHER_MODEL_TARGETS,
    )
    air_quality_rows = read_weather_rows(
        database_path,
        location_id=selected_locations[0].location_id if len(selected_locations) == 1 else None,
        start_utc=target_time - timedelta(hours=3),
        variables=AIR_QUALITY_FORECAST_VARIABLES,
    )
    direct_predictions: dict[str, dict[str, dict[str, Any]]] = {}
    for row in source_rows:
        if row["semantics"] != "forecast" or row["event_time_utc"] != target_time.isoformat():
            continue
        if row["variable"] not in WEATHER_MODEL_TARGETS or row["value"] is None:
            continue
        direct_predictions.setdefault(row["location_id"], {})[row["variable"]] = row

    air_quality_predictions: dict[str, dict[str, dict[str, Any]]] = {}
    air_quality_metric_by_variable = {"aqi": "aqi", "uv_index_cams": "uv_index"}
    for row in air_quality_rows:
        if row["semantics"] != "forecast" or row["quality_status"] != "valid":
            continue
        metric = air_quality_metric_by_variable.get(row["variable"])
        if metric is None or row["value"] is None:
            continue
        source_time = datetime.fromisoformat(row["event_time_utc"].replace("Z", "+00:00"))
        if abs(source_time - target_time) > timedelta(hours=2):
            continue
        existing = air_quality_predictions.setdefault(row["location_id"], {}).get(metric)
        if existing is not None:
            existing_time = datetime.fromisoformat(
                existing["event_time_utc"].replace("Z", "+00:00")
            )
            if abs(existing_time - target_time) <= abs(source_time - target_time):
                continue
        air_quality_predictions[row["location_id"]][metric] = row

    created = datetime.now(UTC).isoformat()
    forecast_rows: list[dict[str, Any]] = []
    for location in selected_locations:
        for metric, unit in OUTPUTS.items():
            result: dict[str, Any]
            model_record = model_predictions.get(metric, {})
            if metric == "aqi":
                source_row = air_quality_predictions.get(location.location_id, {}).get("aqi")
                if source_row is None:
                    result = {
                        "status": "unavailable",
                        "reason": (
                            "No valid Open-Meteo/CAMS U.S. AQI forecast is available "
                            "near the target time."
                        ),
                    }
                else:
                    result = {
                        "status": "provider_forecast",
                        "value": float(source_row["value"]),
                        "source_id": source_row["source_id"],
                        "provenance": _air_quality_provenance(source_row, target_time),
                    }
            elif model_record.get(
                "status"
            ) == "available" and location.location_id in model_record.get("predictions", {}):
                result = {
                    "status": "experimental_model_forecast",
                    "value": model_record["predictions"][location.location_id],
                    "source_id": "agentweather",
                    "model_version": model_record["model_version"],
                    "provenance": {
                        "source_product": model_record["source_product"],
                        "feature_schema_version": FEATURE_SCHEMA_VERSION,
                        "training_label_source": model_record["training_label_source"],
                        "training_label_semantics": "reanalysis",
                        "validation_interpretation": (
                            "Experimental: evaluated against ERA5 reanalysis labels; "
                            "independent station-observation validation is required."
                        ),
                    },
                }
            elif (
                location.location_id in direct_predictions
                and metric in direct_predictions[location.location_id]
            ):
                source_row = direct_predictions[location.location_id][metric]
                result = {
                    "status": "provider_forecast",
                    "value": float(source_row["value"]),
                    "source_id": source_row["source_id"],
                    "model_version": None,
                    "provenance": {
                        "source_product": source_row["source_product"],
                        "semantics": source_row["semantics"],
                        "grid_latitude": source_row["grid_latitude"],
                        "grid_longitude": source_row["grid_longitude"],
                        "fetched_at_utc": source_row["fetched_at_utc"],
                        "source_metadata": json.loads(source_row["source_metadata_json"]),
                    },
                }
            elif (
                metric == "uv_index"
                and location.location_id in air_quality_predictions
                and "uv_index" in air_quality_predictions[location.location_id]
            ):
                source_row = air_quality_predictions[location.location_id]["uv_index"]
                result = {
                    "status": "provider_forecast",
                    "value": float(source_row["value"]),
                    "source_id": source_row["source_id"],
                    "provenance": _air_quality_provenance(source_row, target_time),
                }
            else:
                result = {
                    "status": "unavailable",
                    "reason": model_record.get(
                        "reason",
                        "No active trained model or provider forecast exists for this target time.",
                    ),
                }
            forecast_rows.append(
                {
                    "run_id": run,
                    "location_id": location.location_id,
                    "origin_time_utc": origin.isoformat(),
                    "target_time_utc": target_time.isoformat(),
                    "metric": metric,
                    "value": result.get("value"),
                    "unit": unit,
                    "status": result["status"],
                    "reason": result.get("reason"),
                    "source_id": result.get("source_id"),
                    "model_version": result.get("model_version"),
                    "provenance": result.get("provenance", {}),
                    "created_at_utc": created,
                }
            )
    insert_forecast_rows(database_path, forecast_rows)
    result = {
        "run_id": run,
        "origin_time_utc": origin.isoformat(),
        "target_time_utc": target_time.isoformat(),
        "location_count": len(selected_locations),
        "forecast_count": len(forecast_rows),
        "available_count": sum(row["value"] is not None for row in forecast_rows),
        "unavailable_count": sum(row["value"] is None for row in forecast_rows),
        "source_fallback_count": sum(row["status"] == "provider_forecast" for row in forecast_rows),
        "model_forecast_count": sum(
            row["status"] == "experimental_model_forecast" for row in forecast_rows
        ),
        "aqi_status": "unavailable",
        "ingestion": ingestion,
        "air_quality_ingestion": air_quality_ingestion,
    }
    result["aqi_status"] = next(row["status"] for row in forecast_rows if row["metric"] == "aqi")
    record_event(database_path, "forecast", "partial", result, run_id=run)
    return result


def _air_quality_provenance(source_row: dict[str, Any], target_time: datetime) -> dict[str, Any]:
    metadata = json.loads(source_row["source_metadata_json"])
    subindices = metadata.pop("aqi_subindices_json", None)
    if subindices:
        metadata["aqi_pollutant_subindices"] = json.loads(subindices)
    source_time = datetime.fromisoformat(source_row["event_time_utc"].replace("Z", "+00:00"))
    return {
        "source_product": source_row["source_product"],
        "semantics": source_row["semantics"],
        "grid_latitude": source_row["grid_latitude"],
        "grid_longitude": source_row["grid_longitude"],
        "source_time_utc": source_time.isoformat(),
        "target_offset_minutes": round((source_time - target_time).total_seconds() / 60),
        "source_metadata": metadata,
    }
