# AQI Source Discovery

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | AQI-SD-001 |
| Version | 1.5 |
| Status | Five-area catalog and hourly coverage reviewed; source approval pending |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Purpose

Record what public source listings and owner-run hourly coverage summaries show for Karachi pollutant observations and decide whether any source is ready for AQI label generation. No measurement archive was downloaded or treated as training data.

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

**Do not enable production AQI labels from these listings yet.** The live catalog now provides nearby candidates for each configured area, but no station-to-area assignment is approved. Catalog distance and first/last timestamps do not establish sensor-level hourly completeness, measurement quality, representativeness, or permission for the intended use. This review does not reject PM2.5-only U.S. EPA-method estimates if a later source probe verifies the observations and the owner approves an explicit partial-pollutant policy.

OpenAQ exposes location coordinates, sensors, licenses, and first/last reporting dates through its v3 API. The location endpoint supports coordinate-and-radius search up to 25 km; that API limit is not an approved project station-distance threshold. The API requires an `X-API-Key` for requests. Its separate public AWS archive supports anonymous reads, but this review did not query or download that archive.

The repository includes `agentweather aqi-source-probe --radius-m N`, which reads location and license catalog metadata for each configured area. Its output is for discovery only and does not request measurement data.

## Five-area live catalog capture

An owner-run `aqi-source-probe --radius-m 25000` output was provided on 2026-12-11. It contains all five target groups and 284 area-candidate rows, representing 58 unique OpenAQ location IDs. Many locations appear in more than one area search, so area-candidate rows must not be counted as distinct stations. All 58 unique listings include PM2.5. Thirty include other sensor parameters; only four include PM10, and none lists ozone, CO, SO2, or NO2. The four PM10 listings have last catalog timestamps in 2024. Five unique locations have no `datetime_last` value.

For comparison, the table lists the closest candidate in each area whose catalog `datetimeLast.utc` falls on or after 2026-12-09. This is a snapshot-based screening rule only; it is not an approved freshness or distance threshold.

| Target area | Nearest recent listing to inspect | Distance | Listed parameters | Catalog first–last UTC | Listed owner / provider | License attribution |
|---|---|---:|---|---|---|---|
| Clifton Beach | [DG House DHA 5 (4815820)](https://explore.openaq.org/locations/4815820) | 1.93 km | PM1, PM2.5, RH, temperature, PM0.3 count | 2025-06-21 10:00 – 2026-12-10 20:00 | The Urban Unit / AirGradient | CC BY 4.0; The Urban Unit |
| Saddar | [Gulshan-e-Iqbal (4804767)](https://explore.openaq.org/locations/4804767) | 1.92 km | PM1, PM2.5, RH, temperature, PM0.3 count | 2025-06-20 10:00 – 2026-12-10 20:00 | The Urban Unit / AirGradient | CC BY 4.0; The Urban Unit |
| North Nazimabad | [Aman Khan kaka khail (4808325)](https://explore.openaq.org/locations/4808325) | 2.01 km | PM1, PM2.5, RH, temperature, PM0.3 count | 2025-06-20 16:00 – 2026-12-10 20:00 | The Urban Unit / AirGradient | CC BY 4.0; The Urban Unit |
| Malir / Jinnah Airport | [Faisal Cantonment A KHI (6346774)](https://explore.openaq.org/locations/6346774) | 1.80 km | PM2.5 | 2026-05-12 23:00 – 2026-12-10 19:00 | OpenAQ admin / Hawanama | CC BY 4.0; OpenAQ admin |
| Kemari / Port | [TDF MagnifiScience Centre (6135449)](https://explore.openaq.org/locations/6135449) | 2.76 km | PM2.5 | 2026-04-08 23:00 – 2026-12-10 19:00 | Pakistan Air Quality Initiative / Hawanama | CC BY 4.0; Pakistan Air Quality Initiative |

These are **provisional review leads, not approved station assignments**. The Malir result has `OpenAQ admin` as owner and attribution; compare it with [Asif Gulistan-e-Johar (4838712)](https://explore.openaq.org/locations/4838712), 3.39 km away in the capture, whose listed owner and attribution are The Urban Unit and whose sensors include PM2.5, PM1, humidity, and temperature. The Saddar lead's catalog name says “Gulshan-e-Iqbal”; verify its physical site identity with the data owner before assigning it to Saddar. The returned distances for the five table entries agree with calculations from their listed coordinates to within 6 m.

Across the 58 unique locations, the API license metadata reports 56 CC BY 4.0, one U.S. Public Domain, and one CC0 1.0 listing. All five table leads are listed as CC BY 4.0 with attribution required; CC BY 4.0 permits sharing and adaptation with credit and an indication of changes. This catalog metadata is not independent confirmation that the provider has authority to license every observation. Confirm upstream rights and exact attribution before retention or redistribution. See the [OpenAQ license resource](https://docs.openaq.org/resources/licenses) and [CC BY 4.0 deed](https://creativecommons.org/licenses/by/4.0/).

The five table entries have catalog histories from approximately 8 to 18 months, short of the five-year weather backfill target. Catalog first/last timestamps do not establish continuous hourly history or missingness. The 25 km search radius is only the query radius and does not become a station-to-area threshold. No production AQI source or label is approved from this capture. Current source coverage is PM2.5-led: an EPA-method PM2.5 sub-index may be possible after measurement validation and policy approval, while the capture does not support a complete multi-pollutant AQI track.

The repository includes `agentweather aqi-sensor-history-probe` to compare hourly history for these candidates. It requests precomputed hourly data, computes coverage and gap summaries in memory, and prints no measurement values.

## Owner-run sensor-history probe

The owner supplied a summary-only probe output on 2026-12-11 for the half-open interval 2025-06-20 00:00 UTC to 2026-12-11 00:00 UTC (12,936 expected hours). Four candidates returned a PM2.5 sensor history. Two sensor-list requests returned HTTP 500 after the client retries; those failures are listed separately and do not erase the successful results.

| Target area | Location / sensor | Observed hours | Coverage | Longest missing run | Missing runs | First–last observed hour UTC |
|---|---|---:|---:|---:|---:|---|
| Clifton Beach | 4815820 / 13388480 | 5,557 / 12,936 | 42.958% | 6,399 h | 56 | 2025-06-21 09:00 – 2026-03-19 08:00 |
| Saddar | 4804767 / 13378900 | 4,820 / 12,936 | 37.260% | 6,602 h | 68 | 2025-06-20 09:00 – 2026-12-10 23:00 |
| North Nazimabad | 4808325 / 13381251 | 6,615 / 12,936 | 51.136% | 2,662 h | 86 | 2025-06-20 15:00 – 2026-12-10 23:00 |
| Malir / Jinnah Airport (alternate) | 4838712 / 13408226 | 10,166 / 12,936 | 78.587% | 1,087 h | 118 | 2025-06-23 15:00 – 2026-12-10 23:00 |

The location metadata endpoint failed for Malir candidate 6346774 and Kemari candidate 6135449 with HTTP 500, so neither has sensor-level history in this capture. All four returned sensors report zero duplicate and flagged hours and 100% sub-hour sample completeness; that field does not remove the missing-hour gaps shown above. The Clifton PM2.5 sensor metadata ends at 2026-03-19 even though the location-level catalog entry was recently updated, so the location timestamp must not be mistaken for current PM2.5 coverage.

**Coverage decision:** Malir alternate 4838712 remains the strongest returned history candidate by aggregate coverage, but it still misses 21.413% of requested hours and has a 1,087-hour gap. None of the returned histories provides continuous coverage for the full interval. These are screening results only; daily complete-window availability has not been calculated, and no station assignment, AQI label source, or training dataset is approved. Review the physical-area mapping, upstream rights/attribution, and daily-window coverage before selecting a source.

The owner reran only locations 6346774 and 6135449 over the same interval. Both sensor-list endpoints returned HTTP 500 again. Treat these two candidate endpoints as unavailable for this comparison and avoid repeated retries until OpenAQ recovers or provides guidance. The catalog capture suggests two current fallback candidates for a new coverage probe:

| Target area to review | Candidate | Distance | PM2.5 sensor | Catalog owner / provider | Listed last update UTC | License |
|---|---|---:|---:|---|---|---|
| Malir / Jinnah Airport | [Engr Muzaffar Malir Cantonment, Askari 5 (4840233)](https://explore.openaq.org/locations/4840233) | 4.88 km | 13409122 | The Urban Unit / AirGradient | 2026-12-10 20:00 | CC BY 4.0 |
| Kemari / Port | Karachi Metropolitan Corporation (4803209) | 5.55 km | 13377694 | The Urban Unit / AirGradient | 2026-12-10 15:00 | CC BY 4.0 |

The owner probed both fallback sensors over the same interval on 2026-12-11. The report completed with no request errors, but hourly coverage remains sparse:

| Target area to review | Location / sensor | Observed hours | Coverage | Longest missing run | Missing runs | First–last observed hour UTC |
|---|---|---:|---:|---:|---:|---|
| Malir / Jinnah Airport | 4840233 / 13409122 | 7,712 / 12,936 | 59.617% | 988 h | 101 | 2025-06-23 17:00 – 2026-12-10 23:00 |
| Kemari / Port | 4803209 / 13377694 | 1,471 / 12,936 | 11.371% | 9,260 h | 93 | 2025-06-20 06:00 – 2026-12-10 14:00 |

Both reported zero duplicate and flagged hours and 100% sub-hour sample completeness; these values do not compensate for the missing-hour gaps. Malir 4840233 has a slightly shorter longest gap than 4838712 (988 h vs. 1,087 h), while 4838712 has higher overall coverage (78.587% vs. 59.617%). Compare valid complete-day windows before preferring one. Kemari 4803209 has only 11.371% coverage and a 9,260-hour gap; deprioritize it for hourly backfill and AQI labels. The distances remain screening data only, and neither catalog fallback is an approved station assignment. Confirm location identity and physical representativeness with the owner.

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
8. Owner-run OpenAQ catalog probe output pasted into the project chat on 2026-12-11; full five-area metadata capture, no measurement data.
9. Owner-run OpenAQ hourly coverage summary pasted into the project chat on 2026-12-11; four sensor summaries and two HTTP 500 endpoint errors, no measurement values.
10. Owner-run targeted retry pasted into the project chat on 2026-12-11; the same two sensor-list endpoints returned HTTP 500.
11. Owner-run fallback coverage summary pasted into the project chat on 2026-12-11; two sensor summaries, no request errors or measurement values.

## Revision History

| Version | Date | Change |
|---|---|---|
| 1.3 | 2026-12-11 | Add owner-run PM2.5 history coverage and gap findings; keep source approval gated. |
| 1.4 | 2026-12-11 | Record repeated HTTP 500 responses and select catalog-based Malir and Kemari fallback candidates for probing. |
| 1.5 | 2026-12-11 | Record the fallback probe results; retain Malir alternatives for daily-coverage comparison and deprioritize the tested Kemari fallback. |
