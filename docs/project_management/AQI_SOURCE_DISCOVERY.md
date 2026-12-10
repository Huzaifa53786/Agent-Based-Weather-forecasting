# AQI Source Discovery

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | AQI-SD-001 |
| Version | 1.0 |
| Status | Discovery complete; source approval pending |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Purpose

Record what public source listings currently show for Karachi pollutant observations and decide whether any source is ready for AQI label generation. This is a public catalog review only; no measurement archive was downloaded or treated as training data.

## Public OpenAQ candidates reviewed

The OpenAQ Explorer entries expose a source name, measured parameters, license label, and reporting dates. The following candidates were visible on 2026-12-11:

| Location | OpenAQ ID | Pollutants listed | License shown | Reporting span/status shown | Project area match |
|---|---:|---|---|---|---|
| WWF-Pakistan Karachi Office | 6135302 | PM2.5 | CC BY 4.0 | Since 2025-11-18; updated within hours of review | Not verified |
| Engr Muzaffar Malir Cantonment, Askari 5 | 4840233 | PM2.5 (also humidity and temperature) | CC BY 4.0 | Since 2025-06-23; updated about an hour before review | Malir candidate by name; coordinates not verified |
| Karachi AirNow | 8156 | PM2.5 | U.S. Public Domain | Since 2019-05-22; last update shown as two years ago | Not verified; stale listing |
| Karachi, Pakistan (Clarity) | 1894633 | PM1, PM2.5, PM10 (also temperature) | CC0 1.0 | Since 2023-11-28; last update shown as three years ago | Not verified; stale listing |
| Urban Unit Karachi | 4838122 | PM2.5 (also humidity and temperature) | CC BY 4.0 | Since 2025-06-23; updated within a day of review | Not verified |

These entries are candidates, not approved station mappings. The reviewed pages mainly list particulate measurements; they do not establish coverage for ozone, carbon monoxide, sulfur dioxide, or nitrogen dioxide at the five configured project areas. Reporting freshness and historical depth also vary materially.

## Decision

**Do not enable production AQI labels from these listings yet.** No candidate has been verified against the five configured area coordinates, current sensor-level metadata, usable hourly history, and license permissions for the intended public project. A city-level listing is not evidence that it is representative of each project area. This review does not reject PM2.5-only U.S. EPA-method estimates if a later source probe verifies the observations and project coverage policy.

OpenAQ exposes location coordinates, sensors, licenses, and first/last reporting dates through its v3 API. The location endpoint supports coordinate-and-radius search up to 25 km; that API limit is not an approved project station-distance threshold. The API requires an `X-API-Key` for requests. Its separate public AWS archive supports anonymous reads, but this review did not query or download that archive.

The repository now includes `agentweather aqi-source-probe --radius-m N`, which reads location and license catalog metadata for each configured area. Its output is for discovery only. No live API response has yet been recorded in this report; run the command locally and preserve its output for review before making a station-map decision. The probe does not request measurement data.

## Evidence required to approve a station map

For each of the five configured locations, the source probe must record:

1. Station/location ID, name, type, provider, owner, coordinates, and distance to the configured project area.
2. Sensor IDs, pollutant names, units, temporal aggregation, earliest/latest observations, and hourly missingness over the proposed backfill period.
3. License permissions for use, modification, attribution, and redistribution, plus source attribution text and terms URL.
4. A versioned project rule for assigning stations to areas and the required-pollutant coverage policy.

Do not infer missing observations, treat model-estimated pollutant values as station measurements, or relabel a provider AQI as the U.S. EPA AQI. Preserve the source and station provenance already carried through AQI windows.

## References

All web references accessed 2026-12-11.

1. OpenAQ Explorer, [WWF-Pakistan Karachi Office](https://explore.openaq.org/locations/6135302).
2. OpenAQ Explorer, [Engr Muzaffar Malir Cantonment, Askari 5](https://explore.openaq.org/locations/4840233).
3. OpenAQ Explorer, [Karachi AirNow](https://explore.openaq.org/locations/8156).
4. OpenAQ Explorer, [Karachi, Pakistan (Clarity)](https://explore.openaq.org/locations/1894633).
5. OpenAQ Explorer, [Urban Unit Karachi](https://explore.openaq.org/locations/4838122).
6. OpenAQ, [v3 API overview](https://docs.openaq.org/api), [API key](https://docs.openaq.org/using-the-api/api-key), and [license resource](https://docs.openaq.org/resources/licenses).
7. OpenAQ, [anonymous AWS archive access](https://docs.openaq.org/aws/quick-start).
