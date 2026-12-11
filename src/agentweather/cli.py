"""Command-line entry points for local project operations."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from agentweather import __version__
from agentweather.agents.workflow import run_workflow
from agentweather.config import ProjectSettings, load_location_registry
from agentweather.domain import Location, SourceQuery
from agentweather.drift.monitor import check_data_drift
from agentweather.errors import SourceFetchError
from agentweather.models.training import train_target
from agentweather.pipeline.forecasting import run_forecast_agent
from agentweather.pipeline.ingestion import backfill_weather
from agentweather.sources.open_meteo import OpenMeteoWeatherAdapter
from agentweather.sources.openaq import (
    OpenAQCatalogAdapter,
    OpenAQHTTPError,
    OpenAQSensorHistoryProbe,
)
from agentweather.storage.sqlite import database_summary, latest_forecasts, list_events, list_models

_FORECAST_VARIABLES = (
    "temperature_c",
    "relative_humidity_pct",
    "precipitation_mm",
    "precipitation_probability_pct",
    "wind_speed_m_s",
    "wind_direction_deg",
    "uv_index",
)
_ARCHIVE_VARIABLES = (
    "temperature_c",
    "relative_humidity_pct",
    "precipitation_mm",
    "wind_speed_m_s",
    "wind_direction_deg",
)


def _parse_utc_datetime(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use an ISO-8601 timestamp with a UTC offset") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("Timestamp must include a UTC offset, for example +00:00")
    return parsed.astimezone(UTC)


def _parse_search_radius(value: str) -> int:
    try:
        radius_m = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Search radius must be an integer in meters") from exc
    if not 1 <= radius_m <= 25_000:
        raise argparse.ArgumentTypeError("Search radius must be between 1 and 25000 meters")
    return radius_m


def _parse_candidate_location(value: str) -> tuple[str, int]:
    area_id, separator, location_id_text = value.partition("=")
    if not separator or not area_id.strip() or not location_id_text.isdecimal():
        raise argparse.ArgumentTypeError("Use AREA_ID=OPENAQ_LOCATION_ID")
    return area_id.strip(), int(location_id_text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentweather")
    parser.add_argument("--version", action="version", version=f"AgentWeather {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("config-check", help="validate local settings and approved locations")
    weather_parser = subparsers.add_parser(
        "weather-preview", help="fetch up to 48 hours and summarize one weather source response"
    )
    weather_parser.add_argument("--kind", choices=("forecast", "archive"), required=True)
    weather_parser.add_argument("--location-id", required=True)
    weather_parser.add_argument("--start", type=_parse_utc_datetime, required=True)
    weather_parser.add_argument("--end", type=_parse_utc_datetime, required=True)
    aqi_probe_parser = subparsers.add_parser(
        "aqi-source-probe",
        help="inspect nearby OpenAQ location, sensor, and license metadata",
    )
    aqi_probe_parser.add_argument(
        "--radius-m",
        type=_parse_search_radius,
        required=True,
        help="catalog search radius in meters; this is not a station approval threshold",
    )
    history_parser = subparsers.add_parser(
        "aqi-sensor-history-probe",
        help="summarize hourly PM2.5 coverage and gaps for selected OpenAQ locations",
    )
    history_parser.add_argument(
        "--candidate",
        action="append",
        type=_parse_candidate_location,
        required=True,
        metavar="AREA_ID=LOCATION_ID",
        help="provisional area and OpenAQ location ID; repeat for each candidate",
    )
    history_parser.add_argument("--start", type=_parse_utc_datetime, required=True)
    history_parser.add_argument("--end", type=_parse_utc_datetime, required=True)
    backfill_parser = subparsers.add_parser(
        "weather-backfill", help="backfill hourly weather with source and quality provenance"
    )
    backfill_parser.add_argument("--years", type=int, choices=range(1, 6))
    backfill_parser.add_argument("--start", type=_parse_utc_datetime)
    backfill_parser.add_argument("--end", type=_parse_utc_datetime)
    backfill_parser.add_argument(
        "--confirm-open-meteo-noncommercial-use",
        action="store_true",
        help="confirm this run complies with Open-Meteo's current non-commercial API terms",
    )
    forecast_parser = subparsers.add_parser(
        "forecast-run", help="fetch current weather forecasts and write the exact +24h point"
    )
    forecast_parser.add_argument("--confirm-open-meteo-noncommercial-use", action="store_true")
    workflow_parser = subparsers.add_parser(
        "workflow", help="run the local checkpointed hourly, daily, or recovery graph"
    )
    workflow_parser.add_argument(
        "--run-type",
        choices=("hourly", "daily", "drift_training", "manual_recovery"),
        required=True,
    )
    workflow_parser.add_argument("--at", type=_parse_utc_datetime)
    workflow_parser.add_argument("--confirm-open-meteo-noncommercial-use", action="store_true")
    train_parser = subparsers.add_parser(
        "train", help="compare candidate models with the naive baseline using chronological splits"
    )
    train_parser.add_argument(
        "--target",
        action="append",
        choices=(
            "temperature_c",
            "precipitation_mm",
            "precipitation_probability_pct",
            "relative_humidity_pct",
            "uv_index",
            "wind_speed_m_s",
            "wind_direction_deg",
            "aqi",
        ),
        help="target to train; repeat to select more than one; defaults to all outputs",
    )
    subparsers.add_parser("drift-check", help="evaluate configured feature-drift safeguards")
    subparsers.add_parser("status", help="summarize local data, model, and workflow state")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "config-check":
        try:
            settings = ProjectSettings.from_environment()
            registry = load_location_registry(settings.config_dir / "locations.toml")
        except ValueError as exc:
            print(f"Configuration error: {exc}")
            return 2
        print(
            f"Configuration valid: {registry.city.name} ({registry.city.timezone}), "
            f"{len(registry.locations)} approved locations, "
            f"weather backfill target {settings.weather_backfill_years} years, "
            f"AQI method {settings.aqi_standard} ({settings.aqi_method_version})."
        )
        return 0
    if args.command == "weather-preview":
        try:
            settings = ProjectSettings.from_environment()
            registry = load_location_registry(settings.config_dir / "locations.toml")
            location_config = next(
                location
                for location in registry.locations
                if location.location_id == args.location_id
            )
        except StopIteration:
            print(f"Configuration error: unknown location id {args.location_id!r}")
            return 2
        except ValueError as exc:
            print(f"Configuration error: {exc}")
            return 2

        if args.end <= args.start:
            print("Query error: --end must be later than --start")
            return 2
        if args.end - args.start > timedelta(hours=48):
            print("Query error: weather-preview is limited to a 48-hour window")
            return 2

        location = Location(
            location_id=location_config.location_id,
            name=location_config.name,
            latitude=location_config.latitude,
            longitude=location_config.longitude,
            timezone=registry.city.timezone,
        )
        variables = _FORECAST_VARIABLES if args.kind == "forecast" else _ARCHIVE_VARIABLES
        query = SourceQuery(
            location=location,
            start_utc=args.start,
            end_utc=args.end,
            variables=variables,
        )
        try:
            records = OpenMeteoWeatherAdapter(args.kind).fetch(query)
        except (SourceFetchError, ValueError) as exc:
            print(f"Weather source error: {exc}")
            return 1

        per_variable = {
            variable: sum(record.variable == variable for record in records)
            for variable in variables
        }
        missing_by_variable = {
            variable: sum(
                record.variable == variable and record.value is None for record in records
            )
            for variable in variables
        }
        product = "open_meteo_forecast_best_match" if args.kind == "forecast" else "open_meteo_era5"
        grid_latitude = next(
            (record.grid_latitude for record in records if record.grid_latitude is not None), None
        )
        grid_longitude = next(
            (record.grid_longitude for record in records if record.grid_longitude is not None), None
        )
        print(
            json.dumps(
                {
                    "source_id": "open_meteo",
                    "source_product": product,
                    "location_id": location.location_id,
                    "requested_coordinates": [location.latitude, location.longitude],
                    "returned_grid_coordinates": [grid_latitude, grid_longitude],
                    "start_utc": args.start.isoformat(),
                    "end_utc_exclusive": args.end.isoformat(),
                    "record_count": len(records),
                    "records_by_variable": per_variable,
                    "missing_by_variable": missing_by_variable,
                    "attribution": "Weather data by Open-Meteo.com",
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.command == "aqi-source-probe":
        try:
            settings = ProjectSettings.from_environment()
            registry = load_location_registry(settings.config_dir / "locations.toml")
        except ValueError as exc:
            print(f"Configuration error: {exc}")
            return 2
        if settings.openaq_api_key is None:
            print("OpenAQ source error: OPENAQ_API_KEY is not set")
            return 2

        adapter = OpenAQCatalogAdapter(settings.openaq_api_key)
        catalog_results: list[dict[str, Any]] = []
        try:
            for catalog_area in registry.locations:
                candidates = adapter.find_nearby_locations(
                    catalog_area,
                    radius_m=args.radius_m,
                    country_code=registry.city.country_code,
                )
                catalog_results.append(
                    {
                        "target_location_id": catalog_area.location_id,
                        "target_location_name": catalog_area.name,
                        "requested_coordinates": [catalog_area.latitude, catalog_area.longitude],
                        "candidate_locations": [asdict(candidate) for candidate in candidates],
                    }
                )
        except (SourceFetchError, ValueError) as exc:
            print(f"OpenAQ source error: {exc}")
            return 1

        print(
            json.dumps(
                {
                    "source_id": "openaq",
                    "search_radius_m": args.radius_m,
                    "station_approval_threshold_m": None,
                    "result_type": "catalog_candidates_only",
                    "results": catalog_results,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.command == "aqi-sensor-history-probe":
        if args.end <= args.start:
            print("Query error: --end must be later than --start")
            return 2
        if any(
            (value.minute, value.second, value.microsecond) != (0, 0, 0)
            for value in (args.start, args.end)
        ):
            print("Query error: --start and --end must align to whole UTC hours")
            return 2
        if args.end - args.start > timedelta(days=366 * 5):
            print("Query error: the requested history window cannot exceed five years")
            return 2
        location_ids = [location_id for _, location_id in args.candidate]
        if len(location_ids) != len(set(location_ids)):
            print("Query error: each OpenAQ location ID may be listed only once")
            return 2

        try:
            settings = ProjectSettings.from_environment()
            if settings.openaq_api_key is None:
                print("OpenAQ source error: OPENAQ_API_KEY is not set")
                return 2
        except ValueError as exc:
            print(f"Configuration error: {exc}")
            return 2

        history_adapter = OpenAQSensorHistoryProbe(settings.openaq_api_key)
        history_results: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        authorization_failed = False
        for area_id, location_id in args.candidate:
            candidate_error_start = len(errors)
            sensor_discovery_failed = False
            try:
                sensors = history_adapter.list_pm25_sensors(location_id)
            except SourceFetchError as exc:
                sensors = []
                sensor_discovery_failed = True
                errors.append(
                    {
                        "target_area_id": area_id,
                        "location_id": location_id,
                        "error": str(exc),
                    }
                )
                if isinstance(exc, OpenAQHTTPError) and exc.status_code in (401, 403):
                    authorization_failed = True

            sensor_results: list[dict[str, Any]] = []
            if not authorization_failed and not sensor_discovery_failed:
                for sensor in sensors:
                    try:
                        coverage = history_adapter.probe_hourly_coverage(
                            sensor,
                            start_utc=args.start,
                            end_utc=args.end,
                        )
                    except SourceFetchError as exc:
                        errors.append(
                            {
                                "target_area_id": area_id,
                                "location_id": location_id,
                                "sensor_id": sensor.sensor_id,
                                "error": str(exc),
                            }
                        )
                        if isinstance(exc, OpenAQHTTPError) and exc.status_code in (401, 403):
                            authorization_failed = True
                            break
                    else:
                        sensor_results.append(
                            {
                                "sensor": asdict(sensor),
                                "hourly_coverage": asdict(coverage),
                            }
                        )

            history_results.append(
                {
                    "target_area_id": area_id,
                    "location_id": location_id,
                    "status": ("partial" if len(errors) > candidate_error_start else "complete"),
                    "sensor_discovery_status": "failed" if sensor_discovery_failed else "complete",
                    "pm25_sensor_count": None if sensor_discovery_failed else len(sensors),
                    "sensors": sensor_results,
                }
            )
            if authorization_failed:
                break

        print(
            json.dumps(
                {
                    "source_id": "openaq",
                    "result_type": "hourly_coverage_summary_only",
                    "status": "partial" if errors else "complete",
                    "requested_start_utc": args.start.isoformat(),
                    "requested_end_utc_exclusive": args.end.isoformat(),
                    "raw_measurement_values_printed": False,
                    "results": history_results,
                    "errors": errors,
                },
                indent=2,
                sort_keys=True,
            )
        )
        successful_discoveries = sum(
            result["sensor_discovery_status"] == "complete" for result in history_results
        )
        return 1 if authorization_failed or not successful_discoveries else 0
    if args.command in {
        "weather-backfill",
        "forecast-run",
        "workflow",
        "train",
        "drift-check",
        "status",
    }:
        try:
            settings = ProjectSettings.from_environment()
            registry = load_location_registry(settings.config_dir / "locations.toml")
        except ValueError as exc:
            print(f"Configuration error: {exc}")
            return 2

        if args.command == "weather-backfill":
            if not args.confirm_open_meteo_noncommercial_use:
                print(
                    "Source gate: pass --confirm-open-meteo-noncommercial-use only after "
                    "confirming this use meets the provider's current terms."
                )
                return 2
            now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
            years = args.years or settings.weather_backfill_years
            start = args.start or now - timedelta(days=365 * years)
            end = args.end or now - timedelta(days=5)
            if args.end is not None and args.start is None:
                print("Query error: --start is required when --end is supplied")
                return 2
            if args.end is not None:
                end = args.end
            if end <= start:
                print("Query error: --end must be later than --start")
                return 2
            try:
                summary = backfill_weather(registry, settings.database_path, start, end)
            except ValueError as exc:
                print(f"Query error: {exc}")
                return 2
            print(json.dumps(summary, indent=2, sort_keys=True))
            return 1 if summary["data_status"] == "partial" else 0

        if args.command == "forecast-run":
            if not args.confirm_open_meteo_noncommercial_use:
                print(
                    "Source gate: pass --confirm-open-meteo-noncommercial-use only after "
                    "confirming this use meets the provider's current terms."
                )
                return 2
            try:
                result = run_forecast_agent(registry, settings.database_path)
            except (SourceFetchError, ValueError) as exc:
                print(f"Forecast source error: {exc}")
                return 1
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["available_count"] else 1

        if args.command == "workflow":
            if (
                args.run_type in {"hourly", "manual_recovery"}
                and not args.confirm_open_meteo_noncommercial_use
            ):
                print(
                    "Source gate: pass --confirm-open-meteo-noncommercial-use only after "
                    "confirming this use meets the provider's current terms."
                )
                return 2
            try:
                state = run_workflow(
                    registry,
                    settings,
                    run_type=args.run_type,
                    origin_utc=args.at,
                )
            except Exception as exc:
                print(f"Workflow error: {type(exc).__name__}: {exc}")
                return 1
            print(json.dumps(state, indent=2, sort_keys=True, default=str))
            return (
                1
                if any(value == "failed" for value in state.get("agent_status", {}).values())
                else 0
            )

        if args.command == "train":
            targets = args.target or [
                "temperature_c",
                "precipitation_mm",
                "precipitation_probability_pct",
                "relative_humidity_pct",
                "uv_index",
                "wind_speed_m_s",
                "wind_direction_deg",
                "aqi",
            ]
            results = [train_target(registry, settings.database_path, target) for target in targets]
            print(json.dumps({"results": results}, indent=2, sort_keys=True, default=str))
            return 1 if any(item["status"] == "failed" for item in results) else 0

        if args.command == "drift-check":
            print(json.dumps(check_data_drift(settings.database_path), indent=2, sort_keys=True))
            return 0

        if args.command == "status":
            result = {
                "database_path": str(settings.database_path),
                "database": database_summary(settings.database_path),
                "latest_forecasts": latest_forecasts(settings.database_path),
                "models": list_models(settings.database_path),
                "recent_events": list_events(settings.database_path, limit=30),
                "aqi_production_status": (
                    "modeled area forecast via Open-Meteo CAMS Global; "
                    "station-measured AQI remains unconfigured"
                ),
                "durable_hosted_storage_status": "not configured: local SQLite is development-only",
            }
            print(json.dumps(result, indent=2, sort_keys=True, default=str))
            return 0
    return 2
