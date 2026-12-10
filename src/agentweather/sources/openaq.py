"""Read-only OpenAQ location and license catalog discovery."""

from __future__ import annotations

import json
from dataclasses import dataclass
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


class OpenAQCatalogAdapter:
    """Search OpenAQ metadata without fetching measurements or retaining data."""

    def __init__(self, api_key: str, *, timeout_seconds: float = 30.0) -> None:
        if not api_key.strip():
            raise ValueError("An OpenAQ API key is required")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        self._api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds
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

    def _get_json(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{_BASE_URL}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"
        request = Request(
            url,
            headers={"Accept": "application/json", "X-API-Key": self._api_key},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            raise SourceFetchError(f"OpenAQ API returned HTTP {exc.code}") from None
        except (TimeoutError, URLError, OSError):
            raise SourceFetchError("OpenAQ API request failed due to a network error") from None

        if len(body) > _MAX_RESPONSE_BYTES:
            raise SourceFetchError("OpenAQ API response exceeded the catalog response size limit")
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise SourceFetchError("OpenAQ API returned invalid JSON") from None
        if not isinstance(payload, dict):
            raise SourceFetchError("OpenAQ API returned an invalid JSON object")
        return payload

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
