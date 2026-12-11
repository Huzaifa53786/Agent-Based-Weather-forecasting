"""Command-line entry points for local project operations."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from agentweather import __version__
from agentweather.config import ProjectSettings, load_location_registry
from agentweather.domain import Location, SourceQuery
from agentweather.errors import SourceFetchError
from agentweather.sources.open_meteo import OpenMeteoWeatherAdapter
from agentweather.sources.openaq import (
    OpenAQCatalogAdapter,
    OpenAQHTTPError,
    OpenAQSensorHistoryProbe,
)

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
        product = (
            "open_meteo_forecast_best_match" if args.kind == "forecast" else "open_meteo_era5_land"
        )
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
        results = []
        try:
            for location in registry.locations:
                candidates = adapter.find_nearby_locations(
                    location,
                    radius_m=args.radius_m,
                    country_code=registry.city.country_code,
                )
                results.append(
                    {
                        "target_location_id": location.location_id,
                        "target_location_name": location.name,
                        "requested_coordinates": [location.latitude, location.longitude],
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
                    "results": results,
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

        adapter = OpenAQSensorHistoryProbe(settings.openaq_api_key)
        results = []
        errors = []
        authorization_failed = False
        for area_id, location_id in args.candidate:
            candidate_error_start = len(errors)
            sensor_discovery_failed = False
            try:
                sensors = adapter.list_pm25_sensors(location_id)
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

            sensor_results = []
            if not authorization_failed and not sensor_discovery_failed:
                for sensor in sensors:
                    try:
                        coverage = adapter.probe_hourly_coverage(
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

            results.append(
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
                    "results": results,
                    "errors": errors,
                },
                indent=2,
                sort_keys=True,
            )
        )
        successful_discoveries = sum(
            result["sensor_discovery_status"] == "complete" for result in results
        )
        return 1 if authorization_failed or not successful_discoveries else 0
    return 2
