from datetime import datetime, timezone
from pathlib import Path
import tomllib

import pandas as pd
import requests
from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
ENV_PATH = ROOT / ".env"
OUTPUT_PATH = ROOT / "data" / "raw" / "openaq_karachi_pm25_hourly.csv"
PAGE_SIZE = 1000


def as_utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def api_time(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def year_chunks(start, end):
    current = start

    while current < end:
        boundary = datetime(current.year + 1, 1, 1, tzinfo=timezone.utc)
        chunk_end = min(end, boundary)
        yield current, chunk_end
        current = chunk_end


def fetch_chunk(url, api_key, start, end):
    headers = {"X-API-Key": api_key}
    records = []
    page = 1

    while True:
        params = {
            "datetime_from": api_time(start),
            "datetime_to": api_time(end),
            "limit": PAGE_SIZE,
            "page": page,
        }

        response = requests.get(
            url,
            headers=headers,
            params=params,
            timeout=60,
        )
        response.raise_for_status()

        payload = response.json()
        batch = payload.get("results", [])

        if not batch:
            break

        records.extend(batch)
        print(f"  Page {page}: {len(batch)} records")

        if len(batch) < PAGE_SIZE:
            break

        page += 1

    return records


def main():
    with CONFIG_PATH.open("rb") as config_file:
        config = tomllib.load(config_file)

    air_config = config["sources"]["air_quality"]
    api_key = dotenv_values(ENV_PATH).get("OPENAQ_API_KEY")

    if not api_key:
        raise RuntimeError("OPENAQ_API_KEY is missing from the root .env file.")

    start = as_utc(air_config["history_start_utc"])
    end = datetime.now(timezone.utc).replace(microsecond=0)
    sensor_id = air_config["sensor_id"]
    location_id = air_config["location_id"]
    url = f"https://api.openaq.org/v3/sensors/{sensor_id}/hours"

    raw_rows = []

    for chunk_start, chunk_end in year_chunks(start, end):
        print(f"Downloading {chunk_start.date()} through {chunk_end.date()}...")
        raw_rows.extend(fetch_chunk(url, api_key, chunk_start, chunk_end))

    records = []

    for row in raw_rows:
        period = row.get("period") or {}
        start_time = period.get("datetimeFrom") or {}
        end_time = period.get("datetimeTo") or {}
        parameter = row.get("parameter") or {}
        coverage = row.get("coverage") or {}

        if not start_time.get("utc") or not end_time.get("utc"):
            continue

        records.append(
            {
                "period_start_utc": start_time["utc"],
                "period_end_utc": end_time["utc"],
                "period_start_local": start_time.get("local"),
                "period_end_local": end_time.get("local"),
                "parameter": parameter.get("name"),
                "value": row.get("value"),
                "units": parameter.get("units"),
                "has_flags": (row.get("flagInfo") or {}).get("hasFlags"),
                "coverage_percent": coverage.get("percentComplete"),
                "sensor_id": sensor_id,
                "location_id": location_id,
            }
        )

    if not records:
        raise RuntimeError("OpenAQ returned no hourly records for this sensor and date range.")

    frame = pd.DataFrame(records)
    frame["period_start_utc"] = pd.to_datetime(frame["period_start_utc"], utc=True)
    frame = frame.sort_values("period_start_utc")
    frame = frame.drop_duplicates(subset="period_start_utc", keep="last")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(OUTPUT_PATH, index=False)

    print(f"Saved {len(frame):,} hourly records to {OUTPUT_PATH.relative_to(ROOT)}")
    print(f"UTC range: {frame['period_start_utc'].min()} through {frame['period_end_utc'].max()}")
    print(f"Parameters: {', '.join(sorted(frame['parameter'].dropna().unique()))}")


if __name__ == "__main__":
    main()