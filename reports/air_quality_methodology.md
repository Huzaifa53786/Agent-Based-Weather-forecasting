# Karachi PM2.5 and AQI methodology

## Scope
This report covers OpenAQ location 4838122, sensor 13407059, in Karachi.
Results represent this station only; they are not a citywide reading or an
official air-quality alert. PM2.5 is reported in µg/m³.

## Current estimate
The current estimate uses the EPA 12-hour weighted PM2.5 NowCast method.
For the 2026-12-07 snapshot, the latest available hour was 04:00–05:00 UTC.
The estimated NowCast concentration was approximately 230.97 µg/m³, mapping to
AQI 312 (Hazardous) using the EPA PM2.5 breakpoints.

## Recent data check
The latest 24 hourly records ranged from 45.1 to 273.0 µg/m³, with a simple
arithmetic mean of 167.82 µg/m³. All 24 had 100% reported coverage and
`has_flags = False`. Several preceding hours were also elevated. These checks
confirm the records are present and unflagged; they do not verify sensor
calibration.

## Forecast interpretation
The current PM2.5 forecast uses a naive last-value baseline: it holds the
latest measurement, 273.0 µg/m³, constant across the 24-hour horizon.
Forecast AQI is calculated from each complete rolling 24-hour mean. The final
AQI is a persistence scenario, not a learned model prediction.

## Data limitations
- Historical PM2.5 coverage is incomplete; missing hours remain missing.
- AQI forecasts require 24 valid hourly values in each rolling window.
- Current results are marked unusable when the latest input is older than the
  configured three-hour limit.
- A single station cannot establish conditions across all of Karachi.

## Reference
- [US EPA AQI breakpoints](https://aqs.epa.gov/aqsweb/documents/codetables/aqi_breakpoints.html)
- [US EPA particle pollution guidance](https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P100N1JG.txt)