# Product Requirements Document

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | PRD-001 |
| Version | 1.2 |
| Status | Approved |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose
2. Executive Summary
3. Problem and Vision
4. Objectives and Success Measures
5. Scope
6. Users and Journeys
7. Terminology and Product Rules
8. Functional Requirements
9. Non-Functional Requirements
10. Acceptance Criteria
11. Constraints and Dependencies
12. Risks
13. Preliminary Traceability
14. References
15. Revision History

## 1. Purpose

This document defines the product requirements for AgentWeather. It is the requirements baseline for the Technical Requirements Document and later design documents. Requirements are labeled with stable IDs so they can be traced to design modules and validation evidence.

This draft reflects the supplied project brief, the owner-approved decisions recorded in the Kimi conversation, and the owner’s current direction. Technical feasibility, data coverage, and service limits remain subject to verification before implementation.

## 2. Executive Summary

AgentWeather will produce hourly, 24-hour-ahead forecasts for six weather and air-quality metrics at five selected locations in Karachi. It will ingest and preserve source data, build time-aligned features, backfill up to five years of weather history, compare model families against a naive baseline, and promote only eligible models.

A LangGraph workflow will coordinate four domain agents—Forecast, Alert, Weather Report, and Drift—through a deterministic supervisor node. Hazard decisions and model-promotion checks will be deterministic. An optional language model may phrase alerts and reports, with a deterministic fallback. A public dashboard will show forecasts, alerts, reports, agent activity, model explanations, drift, and system health.

The AQI product will use a single declared U.S. EPA AQI methodology applied to Karachi pollutant data. It will be labeled as a U.S. EPA-method estimate for Karachi. It will not be presented as Pakistan’s official regulatory AQI. OpenAQ and AQICN/WAQI station observations remain source candidates; station coverage, history, measurement provenance, and redistribution terms must be verified. WAQI cached/archive data cannot be used for the public history path unless the provider grants terms permitting it. Raw pollutant measurements and source-reported indices will be retained separately.

## 3. Problem and Vision

Weather and air-quality information is spread across different sources, time conventions, units, and spatial resolutions. A user needs one view that clearly identifies the forecast location, target time, units, data freshness, active hazards, and limitations.

The vision is a reproducible forecasting system that gives Karachi residents and project reviewers useful, traceable 24-hour forecasts without hiding uncertainty or source limitations. The system must distinguish forecasts from observations and must not imply neighborhood-level precision where the available grids or monitoring stations cannot support it.

## 4. Objectives and Success Measures

| Objective | Success measure |
|---|---|
| Deliver all required forecast outputs | AQI, temperature, precipitation amount, rain probability, relative humidity, UV Index, wind speed, and wind direction are represented with defined units and target times |
| Cover the approved Karachi scope | Five location records are configured, with source coordinates, returned grid-cell coordinates, and station IDs retained |
| Build a defensible training set | Five years of weather history are attempted through the production ingestion path; achieved depth and missingness are reported; AQI and UV depth are reported only after verification |
| Compare forecasts honestly | Each applicable target is compared with a 24-hour-naive baseline and at least three model families using chronological evaluation |
| Prevent unsafe promotion | A candidate becomes active only when it satisfies predeclared eligibility criteria against the current model and baseline; rollback information is retained |
| Make system activity observable | Forecasts, agent runs, model versions, drift events, failures, and source timestamps can be traced in structured records |
| Make the public dashboard understandable | Users can identify target time, location, units, freshness, alerts, and unavailable or stale data states |
| Keep the initial deployment within the free-service goal | The design targets zero recurring service cost; current quotas, attribution, and terms must be verified before selecting each service |

Forecast skill thresholds will be set after source coverage and baseline evaluation are known. No accuracy result is assumed by this PRD.

## 5. Scope

### 5.1 In scope

- One city: Karachi, Pakistan.
- Five approved locations: Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, and Kemari.
- One shared model set per target, with location ID and coordinates available as features.
- Five-year hourly weather backfill where the selected source supports the required variables.
- AQI history extending as far as a verified public source supports; no fixed AQI duration is promised.
- Hourly ingestion and forecast workflow; daily model training and report; drift-triggered training within safeguards.
- Four domain agents and one deterministic supervisor node in a single graph.
- A public Streamlit dashboard and public project repository.
- EDA, model comparisons, explainability, structured logs, documentation, and a final project report.

Approximate weather training volume is 43,800 hourly rows per location, or about 219,000 rows across five locations for five non-leap years. Actual rows depend on dates, leap years, source coverage, and validation.

### 5.2 Out of scope

- Other cities or expansion beyond the five approved Karachi locations.
- A 24-step hourly forecast trajectory as the canonical forecast product.
- Claims of official Pakistan regulatory AQI unless an applicable authority and method are verified.
- Medical diagnosis or individualized health advice.
- Fabricated observations, fabricated model results, mock deployment evidence, or simulated values presented as real.
- Paid services without a separately reviewed cost and design decision.

## 6. Users and Journeys

| User | Need | Primary journey |
|---|---|---|
| Karachi resident | Understand expected conditions and timing | Select a location, review the 24-hour forecast, inspect active alerts and recommendations |
| Sensitive-group member or caregiver | See air-quality and weather hazards clearly | Review AQI standard, category, pollutant/source context, and relevant alert |
| Outdoor worker or planner | Check conditions before outdoor activity | Compare wind, heat, rain probability, UV, and alerts for a selected location |
| Project reviewer | Assess system quality and evidence | Inspect data freshness, model comparisons, agent activity, drift events, limitations, and report |
| Maintainer | Operate and recover the system | Review workflow status, failures, secrets configuration, training versions, and rollback state |

## 7. Terminology and Product Rules

- **Forecast origin:** The latest observation timestamp available to a forecast run.
- **Target time:** The timestamp 24 hourly intervals after the forecast origin.
- **Observation:** A value returned or published by a named data provider or monitoring station.
- **AQI standard:** The named calculation method, pollutant set, breakpoints, categories, and averaging periods used to produce an AQI value.
- **Drift-triggered training:** An automatic training run started after configured drift conditions are met.
- **Supervisor:** Deterministic graph control logic for routing, retries, checkpoints, and status tracking; it is not a fifth domain agent.

Product rules:

1. Store timestamps in UTC and display Karachi time using the Asia/Karachi time zone.
2. Preserve original source, source timestamp, units, station or grid identity, and ingestion time.
3. Missing data is not zero. Missing future targets are excluded from training.
4. Keep source-reported AQI, pollutant concentrations, and calculated project AQI distinct.
5. Display forecasts separately from observations, with target time and forecast expiry.
6. Do not silently fill data gaps, mix AQI standards, or represent gridded estimates as monitor readings.

## 8. Functional Requirements

| ID | Requirement | Priority |
|---|---|---|
| PRD-FR-001 | The system shall support the five approved Karachi locations and retain their configured coordinates, stable location IDs, returned weather grid coordinates, and any matched AQI station IDs. | Must |
| PRD-FR-002 | The system shall ingest weather and available pollutant/AQI data hourly, preserve raw responses or normalized raw records, record source provenance, normalize units and timestamps, and handle duplicates, invalid responses, timeouts, retries, and rate limits. | Must |
| PRD-FR-003 | The system shall backfill up to five years of hourly weather history using the same normalization and feature logic as live ingestion. It shall report actual coverage and quality. AQI and UV backfill shall use only verified available history and shall report actual depth. | Must |
| PRD-FR-004 | The system shall produce the six brief-level metrics: AQI, temperature, precipitation, humidity, UV Index, and wind. Precipitation shall include separate amount and rain-probability outputs; wind shall include separate speed and direction outputs. | Must |
| PRD-FR-005 | The system shall produce a canonical point forecast for target time 24 hourly intervals after origin. It shall prevent target shifts and feature windows from crossing missing timestamps in a way that changes the horizon. The newest 24 hours shall be available for inference without being treated as labeled training examples. | Must |
| PRD-FR-006 | The AQI output shall use one declared U.S. EPA AQI methodology applied to Karachi data and shall be labeled as a U.S. EPA-method estimate for Karachi. The calculation shall use applicable pollutant-specific breakpoints and averaging periods. The system shall retain raw pollutants and source-reported index separately and shall not combine incompatible AQI values. | Must |
| PRD-FR-007 | The system shall define precipitation amount as accumulation over the one-hour interval ending at target time and shall define rain probability separately, including the measurable-rain threshold and calibration method before model acceptance. | Must |
| PRD-FR-008 | The system shall validate physical and semantic ranges, distinguish missing values from valid zeroes, and apply documented variable-specific imputation. It shall not fabricate historical observations or replace unavailable pollutants with zero. | Must |
| PRD-FR-009 | The team shall perform EDA for every target and relevant source field before selecting models, documenting missingness, distributions, outliers, temporal patterns, data quality, and implications for modeling. | Must |
| PRD-FR-010 | The system shall compare at least three model families where appropriate: statistical forecasting, classical machine learning, and deep learning. It shall include the value from 24 hours earlier as a naive baseline. | Must |
| PRD-FR-011 | The system shall use chronological train, validation, and test partitions, protect the final test set from model selection, and report MAE and RMSE for regression outputs, R² where meaningful, and appropriate probability, category, or circular-direction metrics. | Must |
| PRD-FR-012 | The system shall register eligible model metadata, training period, feature schema, version, parameters, artifacts, and evaluation results. A candidate may be promoted only if it meets criteria defined before training and performs acceptably against the active model and baseline. The prior model shall remain recoverable. | Must |
| PRD-FR-013 | The system shall provide explainability for supported models using SHAP, permutation importance, LIME, or another justified method, and shall identify methods that are incompatible with a selected model. | Must |
| PRD-FR-014 | A single LangGraph workflow shall coordinate the Forecast, Alert, Weather Report, and Drift agents through a deterministic supervisor node and shared persisted state. Agent inputs, outputs, status, and failures shall be traceable. | Must |
| PRD-FR-015 | The Alert Agent shall apply deterministic hazard rules across all forecast outputs and audiences, including the general public, sensitive groups, and outdoor workers. Every threshold and category shall cite an authoritative source before release. | Must |
| PRD-FR-016 | The Weather Report Agent shall generate a grounded report daily and after a new alert. An LLM may phrase or contextualize verified forecasts and alerts; it shall not change numeric values or determine hazard thresholds. A deterministic template shall be available when the LLM fails. | Must |
| PRD-FR-017 | The Drift Agent shall monitor data drift and model drift, account for delayed labels, enforce minimum sample and cooldown rules, and log scores, thresholds, decisions, and actions. Qualified drift may automatically start training, with a maximum of one drift-triggered run per day and promotion safeguards. | Must |
| PRD-FR-018 | The system shall maintain a Forecast Ledger, agent execution log, LLM call/failure log, drift log, and system failure log without storing secrets. | Must |
| PRD-FR-019 | GitHub Actions shall provide the baseline automation: hourly ingestion, forecast, alert, and drift processing; daily training and report; and drift-triggered training dispatch. Workflows shall be idempotent and document schedule delays and recovery behavior. | Must |
| PRD-FR-020 | The Streamlit dashboard shall show the selected location, last successful update, forecast values and target times, grounded report, alerts, agent activity, EDA, explainability, drift, model version, and system health. It shall distinguish observations from forecasts and provide loading, error, empty, stale, and unavailable-source states. | Must |
| PRD-FR-021 | The dashboard and report shall disclose relevant data-source limitations, missing history, AQI method, station/grid provenance, model version, and incomplete or stale results. | Must |
| PRD-FR-022 | The project shall deliver a README and final report covering sources, acquisition, imputation, EDA, features, models, evaluation, explainability, architecture, agents, alerts and threshold sources, drift, automation, dashboard, testing evidence, deployment, limitations, and future improvements. | Must |
| PRD-FR-023 | The public repository and deployment shall keep API tokens and other credentials in secret stores, use least-privilege permissions, and avoid logging secrets or personal data. | Must |

### 8.1 Forecast output definitions

| Output | Unit and target | Special handling |
|---|---|---|
| U.S. EPA-method AQI estimate | Index associated with target time and its documented averaging window | Store pollutants and standard metadata; no missing-pollutant-as-zero behavior |
| Temperature | Degrees Celsius at target time | Air temperature, not feels-like temperature |
| Precipitation amount | Millimeters accumulated during the hour ending at target time | Non-negative; preserve missing versus zero |
| Rain probability | Probability from 0 to 1 for measurable rain in the target hour | Define threshold from source resolution; calibrate |
| Relative humidity | Percent at target time | Validate 0–100 |
| UV Index | Dimensionless value at target time | Nighttime zero is valid; historical coverage must be verified |
| Wind speed | Meters per second at target time | Non-negative |
| Wind direction | Degrees in [0, 360), meteorological “from” convention | Circular scoring; handle calm wind as undefined/unreliable |

## 9. Non-Functional Requirements

The numeric targets below are draft service objectives for review. They must be confirmed against source limits, hosting limits, and measured pipeline behavior before becoming release gates.

| ID | Requirement | Draft target |
|---|---|---|
| PRD-NFR-001 | The hourly ingestion, forecast, alert, and drift workflow shall finish before the next hourly cycle under normal service conditions. | 95th percentile runtime under 10 minutes |
| PRD-NFR-002 | Scheduled workflows shall recover from transient source failures using bounded retries and backoff, and shall expose final status. | At least 95% successful scheduled runs per rolling week; up to three retries |
| PRD-NFR-003 | The dashboard shall remain understandable when the service is delayed or unavailable. | Show stale-data status after two missed hourly cycles |
| PRD-NFR-004 | The dashboard shall respond promptly for normal project-scale usage. | Warm-app 95th percentile response under 5 seconds |
| PRD-NFR-005 | The system shall protect credentials, apply least privilege, and avoid personal data. | No committed secrets; secrets only in repository/deployment secret stores |
| PRD-NFR-006 | Training and inference shall be reproducible. | Versioned dependencies and configuration; recorded seeds, code version, features, and model artifacts |
| PRD-NFR-007 | The system shall be maintainable and inspectable. | Type hints, modular responsibilities, structured logs, documented interfaces, and reviewable workflow configuration |
| PRD-NFR-008 | The dashboard shall be responsive and accessible. | Text labels for charts, keyboard-accessible controls, sufficient color contrast, and non-color alert cues |
| PRD-NFR-009 | The initial deployment shall target free plans and avoid unapproved recurring cost. | Target $0 recurring service cost; verify current quotas and terms before adoption |
| PRD-NFR-010 | Data retention and provenance shall support audit and reproduction. | Retain source identity, timestamps, schema version, model version, and run identifiers under a documented retention policy |

## 10. Acceptance Criteria

The product will be accepted for project submission when:

1. All five locations and all required output fields appear with units, target times, and provenance or an explicit unavailable state.
2. Weather backfill attempts the approved five-year window and reports achieved timestamps, row counts, missingness, and source/model resolution. AQI and UV depth are reported from verified evidence.
3. Target generation produces exactly the intended 24-hour horizon and excludes discontinuous or unavailable labels.
4. EDA is documented for every target before model selection.
5. Applicable model families and the naive baseline are compared using chronological evaluation and metric-appropriate scores.
6. Registry promotion follows predeclared criteria; the active model can be recovered after a failed candidate.
7. The four agents and deterministic supervisor use persisted, auditable state and have defined failure behavior.
8. Hazard thresholds have authoritative references; LLM unavailability does not prevent numeric forecasts or deterministic alerts.
9. Hourly, daily, and drift-triggered workflows are documented and operate idempotently.
10. The dashboard displays forecasts, reports, alerts, agents, EDA, explanations, drift, health, and stale/error states using genuine data.
11. Security, source attribution, licensing, limitations, and final project evidence are documented.
12. Tests and deployment claims in the final report match actual executed evidence; no unexecuted result is described as passed.

## 11. Constraints and Dependencies

- The project scope is five Karachi locations and one shared model set per target.
- The weather backfill target is five years; AQI history is bounded by verified public coverage.
- Air-quality monitoring data may be uneven across locations and may require provider tokens or have usage conditions.
- Weather and air-quality products have different temporal and spatial resolutions. The pipeline must preserve those differences.
- The chosen AQI method is the U.S. EPA methodology applied to Karachi data. The product must identify it as a method-based estimate and must verify pollutant coverage and averaging periods.
- Hopsworks Feature Store and Model Registry are proposed. Current free-plan quotas, SDK support, and persistence capacity must be checked before implementation.
- GitHub Actions is the required automation baseline. Public repository visibility is an approved project choice; secrets still require protected secret storage.
- Streamlit Community Cloud is the proposed dashboard host, subject to its current resource and deployment limits.
- Any paid service or material departure from the approved architecture requires a separate review.

## 12. Risks

| ID | Risk | Impact | Mitigation |
|---|---|---|---|
| PRD-R-001 | AQI station history or pollutant coverage is insufficient for five sites and a five-year hourly training set. | AQI model cannot meet the same depth as weather models. | Probe each station and archive before implementation; report actual coverage; allow shorter AQI history and explicit unavailable states. |
| PRD-R-002 | U.S. EPA AQI averaging rules do not align with an instantaneous hourly source field. | Misleading AQI target or category. | Define target averaging window; use official breakpoints; keep source-reported and calculated values distinct. |
| PRD-R-003 | Several selected areas resolve to the same coarse weather or CAMS grid cell. | Neighborhood comparisons may imply unsupported precision. | Record returned grid-cell coordinates and source resolution; disclose shared cells; use verified monitor data for local AQI differences. |
| PRD-R-004 | Historical UV values are unavailable or inconsistent with live values. | UV model has reduced history or an incompatible target. | Verify UV history; document source and coverage; do not silently substitute a proxy. |
| PRD-R-005 | Free-tier storage or registry capabilities are too limited. | Training, persistence, or model promotion may fail. | Verify quota and SDK behavior early; select durable persistent fallback before relying on ephemeral runners. |
| PRD-R-006 | Scheduled workflows are delayed or dropped during high runner load. | Forecasts become stale. | Stagger schedules, make ingestion idempotent, retry safely, and show stale status. |
| PRD-R-007 | Automatic retraining reacts to false drift alarms. | Unnecessary compute or model instability. | Require minimum samples, cooldown, one-run-per-day cap, predeclared promotion criteria, and rollback. |
| PRD-R-008 | LLM output is unavailable, malformed, or changes factual content. | Report quality or alert wording degrades. | Validate structured output; constrain the LLM to wording; use deterministic templates and log failures. |
| PRD-R-009 | Public source data terms, attribution, or token requirements change. | Cost, access, or compliance impact. | Review current source terms and provider attribution before implementation; keep credentials out of repository. |

## 13. Preliminary Traceability

| Requirement IDs | Proposed component | Evidence or validation |
|---|---|---|
| PRD-FR-001 to 003 | Location configuration, source adapters, backfill pipeline | Coordinate/grid/station mapping; source lineage; row and coverage reconciliation |
| PRD-FR-004 to 008 | Target definitions, feature builder, validation and imputation | Per-target unit/range checks; horizon-continuity and leakage checks; source-specific missing-data review |
| PRD-FR-009 to 013 | EDA, model evaluation, registry, explainability | EDA findings; chronological scores; baseline comparison; promotion record; explainer compatibility |
| PRD-FR-014 to 018 | LangGraph workflow, four agents, supervisor, logs | State and transition evidence; deterministic threshold checks; retry/fallback records; drift and agent logs |
| PRD-FR-019 to 021 | GitHub Actions and Streamlit dashboard | Schedule and idempotency evidence; genuine dashboard data; stale/error-state review; source and model labels |
| PRD-FR-022 to 023; PRD-NFR-001 to 010 | Documentation, deployment, configuration, security | Report and README completeness; secret scan/configuration review; measured reliability and performance records |

The detailed requirement-to-design-to-test matrix is planned for the project traceability artifact after the requirements and design documents are approved.

## 14. References

1. AgentWeather Project Brief, supplied by the project owner, 2026-12-09.
2. AgentWeather Master Project Prompt, supplied by the project owner, 2026-12-09.
3. Project owner-confirmed decisions in the supplied Kimi conversation: Karachi locations, five-year weather backfill, shared model per metric, and deterministic supervisor.
4. Open-Meteo, Historical Weather API: https://open-meteo.com/en/docs/historical-weather-api (accessed 2026-12-09).
5. Open-Meteo, Air Quality API: https://open-meteo.com/en/docs/air-quality-api (accessed 2026-12-09).
6. U.S. EPA, AQI Breakpoints: https://aqs.epa.gov/aqsweb/documents/codetables/aqi_breakpoints.html (accessed 2026-12-09).
7. U.S. EPA, Technical Assistance Document for the Reporting of Daily Air Quality, EPA-403/B-26-003 (May 2026): https://document.airnow.gov/technical-assistance-document-for-the-reporting-of-daily-air-quailty.pdf (accessed 2026-12-11).
8. World Air Quality Index, Karachi monitoring map: https://aqicn.org/map/karachi/ (accessed 2026-12-09).
9. Pakistan Environmental Protection Agency, Ambient Air Quality Reports: https://environment.gov.pk/Detail/ZjU5NDM3YjItNTdiOS00NTk5LWExYzUtMjI2NzE5YjdlOGM5 (accessed 2026-12-09).
10. GitHub Docs, Actions billing and usage: https://docs.github.com/en/actions/concepts/billing-and-usage (accessed 2026-12-09).
11. GitHub Docs, scheduled workflow delays: https://docs.github.com/en/enterprise-cloud%40latest/actions/how-tos/troubleshoot-workflows (accessed 2026-12-09).
12. Hopsworks, Pricing: https://www.hopsworks.ai/pricing (accessed 2026-12-09).
13. Streamlit Docs, Community Cloud: https://docs.streamlit.io/deploy/streamlit-community-cloud (accessed 2026-12-09).
14. OpenAQ API access and terms: https://docs.openaq.org/using-the-api/api-key and https://docs.openaq.org/about/terms (accessed 2026-12-10).
15. WAQI API terms: https://aqicn.org/api/ (accessed 2026-12-10).

## 15. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-09 | AgentWeather Engineering Team | Initial PRD draft for owner review following Phase 0 approval. |
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Approved by the project owner; baseline for Documentation Phase 1 TRD. |
| 1.1 | 2026-12-10 | AgentWeather Engineering Team | Record OpenAQ as an additional pollutant-source candidate and the WAQI archive/redistribution gate found during implementation. |
| 1.2 | 2026-12-11 | AgentWeather Engineering Team | Update the AQI technical reference to EPA's May 2026 guidance. |
