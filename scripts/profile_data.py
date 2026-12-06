from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"
REPORT_PATH = ROOT / "reports" / "pm25_monthly_coverage.csv"

df = pd.read_csv(DATA_PATH)
df["timestamp_utc"] = pd.to_datetime(df["timestamp_utc"], utc=True)

sensor_start = pd.Timestamp("2025-06-23T00:00:00Z")
aq = df.loc[df["timestamp_utc"] >= sensor_start].copy()
observed = aq["PM25_ug_m3"].notna()

run_ids = (~observed).cumsum()
run_lengths = observed.groupby(run_ids).sum()
longest_run = int(run_lengths.max()) if not run_lengths.empty else 0

complete_24_hour_windows = int(
    observed.astype(int).rolling(24, min_periods=24).sum().eq(24).sum()
)
complete_48_hour_windows = int(
    observed.astype(int).rolling(48, min_periods=48).sum().eq(48).sum()
)

aq["month"] = aq["timestamp_utc"].dt.strftime("%Y-%m")
monthly = (
    aq.groupby("month")
    .agg(
        expected_hours=("PM25_ug_m3", "size"),
        observed_hours=("PM25_ug_m3", "count"),
    )
    .reset_index()
)
monthly["coverage_percent"] = (
    100 * monthly["observed_hours"] / monthly["expected_hours"]
).round(1)

REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
monthly.to_csv(REPORT_PATH, index=False)

print(f"Hours in sensor date range: {len(aq):,}")
print(f"Observed PM2.5 hours: {int(observed.sum()):,}")
print(f"Overall PM2.5 coverage: {100 * observed.mean():.1f}%")
print(f"Longest continuous PM2.5 run: {longest_run} hours")
print(f"Complete 24-hour windows: {complete_24_hour_windows:,}")
print(f"Complete 48-hour windows: {complete_48_hour_windows:,}")
print(f"Monthly coverage saved to: {REPORT_PATH.relative_to(ROOT)}")
print(monthly.to_string(index=False))
