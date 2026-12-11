"""Read-only OpenAQ location and license catalog discovery."""

from __future__ import annotations

import json
import socket
import ssl
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from agentweather.config import LocationConfig
from agentweather.errors import SourceFetchError

_BASE_URL = "https://api.openaq.org/v3"
_PAGE_SIZE = 100
_MAX_PAGES = 100
_MAX_RESPONSE_BYTES = 5_000_000
_HISTORY_PAGE_SIZE = 1000
_MAX_HISTORY_PAGES = 50
_HISTORY_CHUNK_DAYS = 365
_MAX_HISTORY_DAYS = 366 * 5
_MIN_HISTORY_REQUEST_INTERVAL_SECONDS = 1.05
_TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503, 504}
_HTTP_RETRY_DELAYS_SECONDS = (1.0, 2.0)


class OpenAQHTTPError(SourceFetchError):
    """An OpenAQ HTTP failure with safe status and endpoint metadata."""

    def __init__(self, status_code: int, path: str) -> None:
        self.status_code = status_code
        self.path = path
        super().__init__(f"OpenAQ API returned HTTP {status_code} for {path}")


@dataclass(frozen=True, slots=True)
class OpenAQSensorSummary:
    """Sensor metadata advertised for one OpenAQ location."""

    sensor_id: int | None
    name: str | None
    parameter: str | None
    unit: str | None


@dataclass(frozen=True, slots=True)
class OpenAQLicenseSummary:
    """Catalog license permissions and source attribution metadata."""

    license_id: int
    name: str
    commercial_use_allowed: bool | None
    attribution_required: bool | None
    share_alike_required: bool | None
    modification_allowed: bool | None
    redistribution_allowed: bool | None
    source_url: str | None
    attribution_name: str | None
    attribution_url: str | None


@dataclass(frozen=True, slots=True)
class OpenAQLocationCandidate:
    """A nearby catalog entry; this record does not imply station approval."""

    target_location_id: str
    target_location_name: str
    location_id: int
    name: str | None
    locality: str | None
    provider: str | None
    owner: str | None
    latitude: float | None
    longitude: float | None
    distance_m: float | None
    sensors: tuple[OpenAQSensorSummary, ...]
    licenses: tuple[OpenAQLicenseSummary, ...]
    datetime_first_utc: str | None
    datetime_first_local: str | None
    datetime_last_utc: str | None
    datetime_last_local: str | None


@dataclass(frozen=True, slots=True)
class OpenAQSensorDescriptor:
    """PM2.5 sensor metadata returned for one OpenAQ location."""

    location_id: int
    sensor_id: int
    name: str | None
    parameter: str
    unit: str | None
    datetime_first_utc: str | None
    datetime_last_utc: str | None


@dataclass(frozen=True, slots=True)
class OpenAQMonthlyCoverage:
    """Hourly record coverage for one UTC calendar month."""

    month_utc: str
    expected_hours: int
    observed_hours: int
    missing_hours: int
    coverage_pct: float


@dataclass(frozen=True, slots=True)
class OpenAQHourlyCoverageReport:
    """Aggregated hourly coverage; measurement values are never retained."""

    location_id: int
    sensor_id: int
    sensor_name: str | None
    parameter: str
    unit: str | None
    sensor_first_reported_utc: str | None
    sensor_last_reported_utc: str | None
    requested_start_utc: str
    requested_end_utc_exclusive: str
    expected_hours: int
    returned_hour_records: int
    observed_hours: int
    missing_hours: int
    null_value_hours: int
    duplicate_hour_records: int
    flagged_hours: int
    coverage_pct: float
    missing_run_count: int
    longest_missing_run_hours: int
    first_observed_hour_utc: str | None
    last_observed_hour_utc: str | None
    subhour_samples_expected: int
    subhour_samples_observed: int
    subhour_sample_completeness_pct: float | None
    monthly_coverage: tuple[OpenAQMonthlyCoverage, ...]


class _OpenAQClient:
    """Authenticated JSON transport shared by metadata and history probes."""

    def __init__(self, api_key: str, *, timeout_seconds: float = 30.0) -> None:
        if not api_key.strip():
            raise ValueError("An OpenAQ API key is required")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        self._api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds

    def _get_json(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{_BASE_URL}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"
        request = Request(
            url,
            headers={"Accept": "application/json", "X-API-Key": self._api_key},
        )
        for attempt in range(len(_HTTP_RETRY_DELAYS_SECONDS) + 1):
            try:
                with urlopen(request, timeout=self.timeout_seconds) as response:
                    body = response.read(_MAX_RESPONSE_BYTES + 1)
                break
            except HTTPError as exc:
                if exc.code not in _TRANSIENT_HTTP_STATUSES or attempt == len(
                    _HTTP_RETRY_DELAYS_SECONDS
                ):
                    raise OpenAQHTTPError(exc.code, path) from None
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                exc.close()
                time.sleep(self._retry_delay(attempt, retry_after))
            except (TimeoutError, URLError, OSError) as exc:
                reason = exc.reason if isinstance(exc, URLError) else exc
                issue = self._network_issue(reason)
                raise SourceFetchError(f"OpenAQ API request to {path} failed: {issue}") from None

        if len(body) > _MAX_RESPONSE_BYTES:
            raise SourceFetchError("OpenAQ API response exceeded the configured size limit")
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise SourceFetchError("OpenAQ API returned invalid JSON") from None
        if not isinstance(payload, dict):
            raise SourceFetchError("OpenAQ API returned an invalid JSON object")
        return payload

    @staticmethod
    def _retry_delay(attempt: int, retry_after: str | None) -> float:
        if retry_after is not None:
            try:
                return min(max(float(retry_after), 0.0), 10.0)
            except ValueError:
                pass
        return _HTTP_RETRY_DELAYS_SECONDS[attempt]

    @staticmethod
    def _network_issue(reason: Any) -> str:
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return "timed out"
        if isinstance(reason, socket.gaierror):
            return "DNS lookup failed"
        if isinstance(reason, ssl.SSLError):
            return "TLS/SSL handshake failed"
        if isinstance(reason, ConnectionResetError):
            return "connection was reset"
        if isinstance(reason, ConnectionRefusedError):
            return "connection was refused"
        if isinstance(reason, str):
            normalized = reason.casefold()
            if "getaddrinfo" in normalized or "name resolution" in normalized:
                return "DNS lookup failed"
            if "timed out" in normalized or "timeout" in normalized:
                return "timed out"
            if "ssl" in normalized or "tls" in normalized:
                return "TLS/SSL handshake failed"
            if "refused" in normalized:
                return "connection was refused"
        return "connection error"

    @staticmethod
    def _require_object(value: Any, label: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise SourceFetchError(f"OpenAQ response contains an invalid {label} object")
        return value

    @staticmethod
    def _optional_text(value: Any) -> str | None:
        return value if isinstance(value, str) else None

    @staticmethod
    def _optional_int(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdecimal():
            return int(value)
        return None

    @staticmethod
    def _optional_float(value: Any) -> float | None:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    @staticmethod
    def _optional_bool(value: Any) -> bool | None:
        return value if isinstance(value, bool) else None

    @classmethod
    def _nested_text(cls, value: dict[str, Any], key: str) -> str | None:
        return cls._optional_text(value.get(key))


class OpenAQCatalogAdapter(_OpenAQClient):
    """Search OpenAQ location and license metadata without measurement calls."""

    def __init__(self, api_key: str, *, timeout_seconds: float = 30.0) -> None:
        super().__init__(api_key, timeout_seconds=timeout_seconds)
        self._license_cache: dict[int, OpenAQLicenseSummary] = {}

    def find_nearby_locations(
        self,
        target: LocationConfig,
        *,
        radius_m: int,
        country_code: str = "PK",
    ) -> list[OpenAQLocationCandidate]:
        """Return candidates inside an explicit catalog search radius in meters."""
        if not 1 <= radius_m <= 25_000:
            raise ValueError("radius_m must be between 1 and 25000")
        if len(country_code) != 2 or not country_code.isalpha():
            raise ValueError("country_code must be a two-letter ISO code")

        candidates: list[OpenAQLocationCandidate] = []
        page = 1
        while page <= _MAX_PAGES:
            payload = self._get_json(
                "/locations",
                {
                    "coordinates": f"{target.latitude:.4f},{target.longitude:.4f}",
                    "radius": str(radius_m),
                    "iso": country_code.upper(),
                    "limit": str(_PAGE_SIZE),
                    "page": str(page),
                },
            )
            results = payload.get("results")
            if not isinstance(results, list):
                raise SourceFetchError("OpenAQ location response has an invalid results field")

            for item in results:
                location = self._require_object(item, "location")
                candidates.append(self._parse_candidate(location, target))

            meta = payload.get("meta")
            meta = meta if isinstance(meta, dict) else {}
            found = self._optional_int(meta.get("found"))
            if (
                not results
                or len(results) < _PAGE_SIZE
                or (found is not None and page * _PAGE_SIZE >= found)
            ):
                break
            page += 1
        else:
            raise SourceFetchError("OpenAQ location search exceeded its pagination safety limit")

        return candidates

    def _parse_candidate(
        self, location: dict[str, Any], target: LocationConfig
    ) -> OpenAQLocationCandidate:
        location_id = self._optional_int(location.get("id"))
        if location_id is None:
            raise SourceFetchError("OpenAQ location response is missing a valid location ID")

        coordinates = location.get("coordinates")
        coordinates = coordinates if isinstance(coordinates, dict) else {}
        provider = location.get("provider")
        provider = provider if isinstance(provider, dict) else {}
        owner = location.get("owner")
        owner = owner if isinstance(owner, dict) else {}

        sensors_value = location.get("sensors")
        sensors: list[OpenAQSensorSummary] = []
        if isinstance(sensors_value, list):
            for sensor_value in sensors_value:
                sensor = self._require_object(sensor_value, "sensor")
                parameter = sensor.get("parameter")
                parameter = parameter if isinstance(parameter, dict) else {}
                sensors.append(
                    OpenAQSensorSummary(
                        sensor_id=self._optional_int(sensor.get("id")),
                        name=self._optional_text(sensor.get("name")),
                        parameter=self._optional_text(parameter.get("name")),
                        unit=self._optional_text(parameter.get("units")),
                    )
                )

        licenses_value = location.get("licenses")
        licenses: list[OpenAQLicenseSummary] = []
        if isinstance(licenses_value, list):
            for license_value in licenses_value:
                license_ref = self._require_object(license_value, "license")
                license_id = self._optional_int(license_ref.get("id"))
                if license_id is None:
                    raise SourceFetchError("OpenAQ location response has an invalid license ID")
                license_summary = self._get_license(license_id)
                attribution = license_ref.get("attribution")
                attribution = attribution if isinstance(attribution, dict) else {}
                licenses.append(
                    OpenAQLicenseSummary(
                        license_id=license_summary.license_id,
                        name=license_summary.name,
                        commercial_use_allowed=license_summary.commercial_use_allowed,
                        attribution_required=license_summary.attribution_required,
                        share_alike_required=license_summary.share_alike_required,
                        modification_allowed=license_summary.modification_allowed,
                        redistribution_allowed=license_summary.redistribution_allowed,
                        source_url=license_summary.source_url,
                        attribution_name=self._optional_text(attribution.get("name")),
                        attribution_url=self._optional_text(attribution.get("url")),
                    )
                )

        first = location.get("datetimeFirst")
        first = first if isinstance(first, dict) else {}
        last = location.get("datetimeLast")
        last = last if isinstance(last, dict) else {}

        return OpenAQLocationCandidate(
            target_location_id=target.location_id,
            target_location_name=target.name,
            location_id=location_id,
            name=self._optional_text(location.get("name")),
            locality=self._optional_text(location.get("locality")),
            provider=self._optional_text(provider.get("name")),
            owner=self._optional_text(owner.get("name")),
            latitude=self._optional_float(coordinates.get("latitude")),
            longitude=self._optional_float(coordinates.get("longitude")),
            distance_m=self._optional_float(location.get("distance")),
            sensors=tuple(sensors),
            licenses=tuple(licenses),
            datetime_first_utc=self._nested_text(first, "utc"),
            datetime_first_local=self._nested_text(first, "local"),
            datetime_last_utc=self._nested_text(last, "utc"),
            datetime_last_local=self._nested_text(last, "local"),
        )

    def _get_license(self, license_id: int) -> OpenAQLicenseSummary:
        if license_id in self._license_cache:
            return self._license_cache[license_id]

        payload = self._get_json(f"/licenses/{license_id}")
        results = payload.get("results")
        if not isinstance(results, list) or not results:
            raise SourceFetchError("OpenAQ license response contains no license details")
        license_data = self._require_object(results[0], "license")
        response_id = self._optional_int(license_data.get("id"))
        name = self._optional_text(license_data.get("name"))
        if response_id != license_id or name is None:
            raise SourceFetchError("OpenAQ license response has an invalid identity")

        summary = OpenAQLicenseSummary(
            license_id=license_id,
            name=name,
            commercial_use_allowed=self._optional_bool(license_data.get("commercialUseAllowed")),
            attribution_required=self._optional_bool(license_data.get("attributionRequired")),
            share_alike_required=self._optional_bool(license_data.get("shareAlikeRequired")),
            modification_allowed=self._optional_bool(license_data.get("modificationAllowed")),
            redistribution_allowed=self._optional_bool(license_data.get("redistributionAllowed")),
            source_url=self._optional_text(license_data.get("sourceUrl")),
            attribution_name=None,
            attribution_url=None,
        )
        self._license_cache[license_id] = summary
        return summary


class OpenAQSensorHistoryProbe(_OpenAQClient):
    """Summarize PM2.5 hourly coverage without retaining or printing values."""

    def __init__(self, api_key: str, *, timeout_seconds: float = 30.0) -> None:
        super().__init__(api_key, timeout_seconds=timeout_seconds)
        self._last_request_started = 0.0

    def list_pm25_sensors(self, location_id: int) -> list[OpenAQSensorDescriptor]:
        """Fetch sensor metadata for a location and return its PM2.5 sensors."""
        if location_id <= 0:
            raise ValueError("location_id must be a positive integer")
        payload = self._paced_get_json(f"/locations/{location_id}/sensors")
        results = payload.get("results")
        if not isinstance(results, list):
            raise SourceFetchError("OpenAQ sensor response has an invalid results field")

        sensors: list[OpenAQSensorDescriptor] = []
        seen_ids: set[int] = set()
        for sensor_value in results:
            sensor = self._require_object(sensor_value, "sensor")
            parameter = sensor.get("parameter")
            parameter = parameter if isinstance(parameter, dict) else {}
            parameter_name = self._optional_text(parameter.get("name"))
            normalized_parameter = (parameter_name or "").casefold().replace(".", "")
            if normalized_parameter != "pm25":
                continue

            sensor_id = self._optional_int(sensor.get("id"))
            if sensor_id is None:
                raise SourceFetchError("OpenAQ sensor response has an invalid sensor ID")
            if sensor_id in seen_ids:
                continue
            seen_ids.add(sensor_id)
            first = sensor.get("datetimeFirst")
            first = first if isinstance(first, dict) else {}
            last = sensor.get("datetimeLast")
            last = last if isinstance(last, dict) else {}
            sensors.append(
                OpenAQSensorDescriptor(
                    location_id=location_id,
                    sensor_id=sensor_id,
                    name=self._optional_text(sensor.get("name")),
                    parameter=parameter_name or "pm25",
                    unit=self._optional_text(parameter.get("units")),
                    datetime_first_utc=self._optional_text(first.get("utc")),
                    datetime_last_utc=self._optional_text(last.get("utc")),
                )
            )
        return sensors

    def probe_hourly_coverage(
        self,
        sensor: OpenAQSensorDescriptor,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> OpenAQHourlyCoverageReport:
        """Fetch hourly pages and return gap/coverage counts for a half-open interval."""
        start, end = self._validate_window(start_utc, end_utc)
        buckets: dict[datetime, dict[str, int | bool | None]] = {}
        returned_hour_records = 0
        duplicate_hour_records = 0
        cursor = start

        while cursor < end:
            year_end = datetime(cursor.year + 1, 1, 1, tzinfo=UTC)
            chunk_end = min(end, year_end, cursor + timedelta(days=_HISTORY_CHUNK_DAYS))
            page = 1
            while page <= _MAX_HISTORY_PAGES:
                payload = self._paced_get_json(
                    f"/sensors/{sensor.sensor_id}/hours",
                    {
                        "datetime_from": self._format_utc(cursor),
                        "datetime_to": self._format_utc(chunk_end),
                        "limit": str(_HISTORY_PAGE_SIZE),
                        "page": str(page),
                    },
                )
                results = payload.get("results")
                if not isinstance(results, list):
                    raise SourceFetchError("OpenAQ hourly response has an invalid results field")

                for result_value in results:
                    result = self._require_object(result_value, "hourly measurement")
                    period = result.get("period")
                    period = period if isinstance(period, dict) else {}
                    datetime_from = period.get("datetimeFrom")
                    if not isinstance(datetime_from, dict):
                        datetime_from = result.get("datetimeFrom")
                    if not isinstance(datetime_from, dict):
                        raise SourceFetchError(
                            "OpenAQ hourly record has no period.datetimeFrom timestamp"
                        )
                    timestamp_text = self._optional_text(datetime_from.get("utc"))
                    timestamp = self._parse_api_datetime(timestamp_text)
                    bucket = timestamp.replace(minute=0, second=0, microsecond=0)
                    if bucket < cursor or bucket >= chunk_end:
                        continue
                    returned_hour_records += 1

                    if bucket in buckets:
                        duplicate_hour_records += 1
                        continue

                    coverage = result.get("coverage")
                    coverage = coverage if isinstance(coverage, dict) else {}
                    flag_info = result.get("flagInfo")
                    flag_info = flag_info if isinstance(flag_info, dict) else {}
                    buckets[bucket] = {
                        "has_value": result.get("value") is not None,
                        "flagged": flag_info.get("hasFlags") is True,
                        "subhour_expected": self._optional_int(coverage.get("expectedCount")),
                        "subhour_observed": self._optional_int(coverage.get("observedCount")),
                    }

                meta = payload.get("meta")
                meta = meta if isinstance(meta, dict) else {}
                found = self._optional_int(meta.get("found"))
                if (
                    not results
                    or len(results) < _HISTORY_PAGE_SIZE
                    or (found is not None and page * _HISTORY_PAGE_SIZE >= found)
                ):
                    break
                page += 1
            else:
                raise SourceFetchError("OpenAQ hourly search exceeded its pagination safety limit")
            cursor = chunk_end

        expected_hours = int((end - start).total_seconds() // 3600)
        observed_buckets = {
            bucket for bucket, record in buckets.items() if record["has_value"] is True
        }
        observed_hours = len(observed_buckets)
        missing_hours = expected_hours - observed_hours
        coverage_pct = round(100 * observed_hours / expected_hours, 3)
        missing_run_count, longest_missing_run = self._gap_summary(start, end, observed_buckets)
        monthly_coverage = self._monthly_summary(start, end, observed_buckets)

        subhour_expected = 0
        subhour_observed = 0
        for record in buckets.values():
            expected = record["subhour_expected"]
            observed = record["subhour_observed"]
            if isinstance(expected, int) and isinstance(observed, int) and expected > 0:
                subhour_expected += expected
                subhour_observed += observed
        subhour_pct = (
            round(100 * subhour_observed / subhour_expected, 3) if subhour_expected else None
        )

        return OpenAQHourlyCoverageReport(
            location_id=sensor.location_id,
            sensor_id=sensor.sensor_id,
            sensor_name=sensor.name,
            parameter=sensor.parameter,
            unit=sensor.unit,
            sensor_first_reported_utc=sensor.datetime_first_utc,
            sensor_last_reported_utc=sensor.datetime_last_utc,
            requested_start_utc=self._format_utc(start),
            requested_end_utc_exclusive=self._format_utc(end),
            expected_hours=expected_hours,
            returned_hour_records=returned_hour_records,
            observed_hours=observed_hours,
            missing_hours=missing_hours,
            null_value_hours=sum(record["has_value"] is not True for record in buckets.values()),
            duplicate_hour_records=duplicate_hour_records,
            flagged_hours=sum(record["flagged"] is True for record in buckets.values()),
            coverage_pct=coverage_pct,
            missing_run_count=missing_run_count,
            longest_missing_run_hours=longest_missing_run,
            first_observed_hour_utc=(
                self._format_utc(min(observed_buckets)) if observed_buckets else None
            ),
            last_observed_hour_utc=(
                self._format_utc(max(observed_buckets)) if observed_buckets else None
            ),
            subhour_samples_expected=subhour_expected,
            subhour_samples_observed=subhour_observed,
            subhour_sample_completeness_pct=subhour_pct,
            monthly_coverage=monthly_coverage,
        )

    @staticmethod
    def _validate_window(start_utc: datetime, end_utc: datetime) -> tuple[datetime, datetime]:
        if start_utc.tzinfo is None or start_utc.utcoffset() is None:
            raise ValueError("start_utc must include a UTC offset")
        if end_utc.tzinfo is None or end_utc.utcoffset() is None:
            raise ValueError("end_utc must include a UTC offset")
        start = start_utc.astimezone(UTC)
        end = end_utc.astimezone(UTC)
        if end <= start:
            raise ValueError("end_utc must be later than start_utc")
        if any(
            (value.minute, value.second, value.microsecond) != (0, 0, 0) for value in (start, end)
        ):
            raise ValueError("history bounds must align to whole UTC hours")
        if end - start > timedelta(days=_MAX_HISTORY_DAYS):
            raise ValueError("history window must not exceed five years")
        return start, end

    def _paced_get_json(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        now = time.monotonic()
        delay = _MIN_HISTORY_REQUEST_INTERVAL_SECONDS - (now - self._last_request_started)
        if self._last_request_started and delay > 0:
            time.sleep(delay)
        self._last_request_started = time.monotonic()
        return self._get_json(path, params)

    @staticmethod
    def _format_utc(value: datetime) -> str:
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _parse_api_datetime(value: str | None) -> datetime:
        if value is None:
            raise SourceFetchError("OpenAQ hourly record has an invalid UTC timestamp")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise SourceFetchError("OpenAQ hourly record has an invalid UTC timestamp") from None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise SourceFetchError("OpenAQ hourly record has a timezone-free timestamp")
        return parsed.astimezone(UTC)

    @classmethod
    def _gap_summary(
        cls, start: datetime, end: datetime, observed: set[datetime]
    ) -> tuple[int, int]:
        missing_runs = 0
        current_run = 0
        longest_run = 0
        cursor = start
        while cursor < end:
            if cursor in observed:
                current_run = 0
            else:
                if current_run == 0:
                    missing_runs += 1
                current_run += 1
                longest_run = max(longest_run, current_run)
            cursor += timedelta(hours=1)
        return missing_runs, longest_run

    @classmethod
    def _monthly_summary(
        cls, start: datetime, end: datetime, observed: set[datetime]
    ) -> tuple[OpenAQMonthlyCoverage, ...]:
        summaries: list[OpenAQMonthlyCoverage] = []
        month_start = start
        while month_start < end:
            if month_start.month == 12:
                next_month = datetime(month_start.year + 1, 1, 1, tzinfo=UTC)
            else:
                next_month = datetime(month_start.year, month_start.month + 1, 1, tzinfo=UTC)
            month_end = min(end, next_month)
            expected = int((month_end - month_start).total_seconds() // 3600)
            present = sum(month_start <= bucket < month_end for bucket in observed)
            missing = expected - present
            summaries.append(
                OpenAQMonthlyCoverage(
                    month_utc=month_start.strftime("%Y-%m"),
                    expected_hours=expected,
                    observed_hours=present,
                    missing_hours=missing,
                    coverage_pct=round(100 * present / expected, 3),
                )
            )
            month_start = month_end
        return tuple(summaries)
