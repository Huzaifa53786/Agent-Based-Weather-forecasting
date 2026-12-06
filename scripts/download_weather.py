from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import tomllib

import pandas as pd
import requests


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
OUTPUT_PATH = ROOT / "data" / "raw" / "nasa_power_karachi_hourly.csv"


def year_chunks(start_date: date, end_date: date):
    current = start_date

    while current <= end_date:
        chunk_end = min(end_date, date(current.year, 12, 31))
        yield current, chunk_end
        current = chunk_end + timedelta(days=1)


def fetch_chunk(weather_config, project_config, start_date, end_date):
    params = {
        "parameters": ",".join(weather_config["parameters"]),
        "community": weather_config["community"],
        "longitude": project_config["longitude"],
        "latitude": project_config["latitude"],
        "start": start_date.strftime("%Y%m%d"),
        "end": end_date.strftime("%Y%m%d"),
        "format": "JSON",
        "time-standard": weather_config["time_standard"],
    }

    response = requests.get(
        weather_config["endpoint"],
        params=params,
        timeout=120,
    )
    response.raise_for_status()

    payload = response.json()
    parameter_data = payload.get("properties", {}).get("parameter")

    if not parameter_data:
        raise RuntimeError(
            f"NASA POWER response did not contain weather data: "
            f"{payload.get('messages', 'unknown response format')}"
        )

    frame = pd.DataFrame(parameter_data)
    missing = set(weather_config["parameters"]) - set(frame.columns)

    if missing:
        raise RuntimeError(f"NASA POWER response is missing parameters: {sorted(missing)}")

    frame.index = pd.to_datetime(
        frame.index.astype(str),
        format="%Y%m%d%H",
        utc=True,
    )
    frame.index.name = "timestamp_utc"

    return frame


def main():
    with CONFIG_PATH.open("rb") as config_file:
        config = tomllib.load(config_file)

    project_config = config["project"]
    weather_config = config["sources"]["weather"]

    start_date = date.fromisoformat(weather_config["history_start_date"])
    end_date = datetime.now(timezone.utc).date() - timedelta(
        days=int(weather_config["availability_lag_days"])
    )

    if start_date > end_date:
        raise ValueError("Weather start date is later than the available end date.")

    frames = []

    for chunk_start, chunk_end in year_chunks(start_date, end_date):
        print(f"Downloading {chunk_start} through {chunk_end}...")
        frames.append(
            fetch_chunk(weather_config, project_config, chunk_start, chunk_end)
        )

    weather = pd.concat(frames).sort_index()
    weather = weather[~weather.index.duplicated(keep="last")]

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    weather.to_csv(OUTPUT_PATH)

    print(f"Saved {len(weather):,} hourly rows to {OUTPUT_PATH.relative_to(ROOT)}")
    print(f"UTC range: {weather.index.min()} through {weather.index.max()}")
    print(f"Columns: {', '.join(weather.columns)}")


if __name__ == "__main__":
    main()