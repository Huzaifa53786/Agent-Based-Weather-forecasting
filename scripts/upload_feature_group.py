from pathlib import Path
import os

import hopsworks
import pandas as pd
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"

load_dotenv(ROOT / ".env")

project_name = (os.getenv("HOPSWORKS_PROJECT_NAME") or "").strip()
api_key = (os.getenv("HOPSWORKS_API_KEY") or "").strip()

if not project_name or not api_key:
    raise RuntimeError("Set HOPSWORKS_PROJECT_NAME and HOPSWORKS_API_KEY in .env")

if not DATA_PATH.exists():
    raise FileNotFoundError(f"Processed dataset not found: {DATA_PATH}")

df = pd.read_csv(DATA_PATH)

required_columns = [
    "timestamp_utc",
    "T2M",
    "RH2M",
    "WS10M",
    "WD10M",
    "PRECTOTCORR",
    "PS",
    "PM25_ug_m3",
    "pm25_coverage_percent",
    "pm25_observed",
    "WD10M_sin",
    "WD10M_cos",
    "rain_event_gt_0_1mm",
]
missing = [column for column in required_columns if column not in df.columns]
if missing:
    raise ValueError(f"Processed dataset is missing columns: {missing}")

df = df[required_columns].copy()
df["timestamp_utc"] = pd.to_datetime(df["timestamp_utc"], utc=True)
df["city"] = "Karachi"
df["location_id"] = 4838122
df["sensor_id"] = 13407059

if df["timestamp_utc"].isna().any():
    raise ValueError("Dataset contains invalid UTC timestamps")
if df["timestamp_utc"].duplicated().any():
    raise ValueError("Dataset contains duplicate UTC timestamps")

columns = [
    "city",
    "location_id",
    "sensor_id",
    "timestamp_utc",
    "T2M",
    "RH2M",
    "WS10M",
    "WD10M",
    "PRECTOTCORR",
    "PS",
    "PM25_ug_m3",
    "pm25_coverage_percent",
    "pm25_observed",
    "WD10M_sin",
    "WD10M_cos",
    "rain_event_gt_0_1mm",
]
df = df[columns].sort_values("timestamp_utc").reset_index(drop=True)

project = hopsworks.login(
    project=project_name,
    api_key_value=api_key,
    engine="python",
)
feature_store = project.get_feature_store()

feature_group = feature_store.get_or_create_feature_group(
    name="karachi_hourly_features",
    version=1,
    description=(
        "Hourly NASA POWER weather and OpenAQ station-level PM2.5 features "
        "for Karachi. PM2.5 gaps are preserved."
    ),
    primary_key=["city", "location_id", "sensor_id"],
    event_time="timestamp_utc",
    online_enabled=False,
    time_travel_format="HUDI",
    stream=True,
)

feature_group.insert(df)

print(f"Uploaded {len(df):,} rows to {feature_group.name}, version {feature_group.version}")
print(f"UTC range: {df['timestamp_utc'].min()} through {df['timestamp_utc'].max()}")
print(f"Observed PM2.5 rows: {int(df['pm25_observed'].sum()):,}")
print("PM2.5 missing values were preserved; no gap filling was applied.")