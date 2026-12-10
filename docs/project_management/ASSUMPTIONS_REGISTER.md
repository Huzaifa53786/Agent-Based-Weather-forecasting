# AgentWeather Assumptions Register

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | AR-001 |
| Version | 1.1 |
| Status | Approved |
| Date | 2026-12-10 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Scope
2. Assumptions
3. References
4. Revision History

## 1. Purpose and Scope

Track assumptions that affect product behavior or implementation and state how each will be validated. An assumption does not verify an external capability or authorize changing an approved requirement.

## 2. Assumptions

| ID | Assumption | Reason | Affected component | Technical impact | Validation method | Approval status |
|---|---|---|---|---|---|---|
| A-001 | Requested area coordinates may resolve to the same weather-model grid cell. | The five selected areas are geographically close relative to some gridded products. | Ingestion, location views, modeling | Weather forecasts may be identical across locations even when AQI station data differ. | Query each provider and persist returned grid coordinates; compare station coverage and distances. | Pending source probe |
| A-002 | Weather history can be attempted for up to five years, while AQI and UV history may be shorter. | Product documentation and archive coverage do not yet prove complete hourly history at all five areas. | Backfill, labels, EDA | Actual usable rows and per-target history may differ substantially. | Run bounded source probes; report achieved dates, missingness, semantics, and target counts. | Pending source probe |
| A-003 | A U.S. EPA-method AQI estimate can be computed only where pollutant inputs and averaging periods satisfy the selected method. | Instant or provider-reported AQI cannot be relabeled as an EPA-method value. | AQI target, forecast, alerts, dashboard | AQI labels may be sparse or unavailable at some areas. | Verify pollutant variables, units, periods, completeness, and versioned breakpoints before label generation. | Pending method/source gate |
| A-004 | Approximately 90 features per row is a planning target only; the final manifest may be smaller or larger after EDA. | The supplied feature-count breakdown is internally inconsistent when its listed variables and windows are multiplied. | Feature builder, Feature Store, models | Exact schema and storage volume are not yet fixed. | Publish a versioned field manifest, formula, unit, source, lookback, and null policy before training. | Estimate owner-approved; exact count pending |
| A-005 | Hopsworks remains the preferred Feature Store and Model Registry candidate, subject to plan and SDK feasibility. | Current quotas and write/registry behavior have not been exercised in this project. | Persistence, registry, CI | May require an approved durable alternative if capacity or APIs fail. | Probe in a disposable project and record quotas, SDK compatibility, persistence, and cost. | Candidate only; verification pending |
| A-006 | A durable LangGraph checkpointer and public-safe dashboard read path will be selected before hosted runs. | GitHub-hosted jobs are ephemeral; the Feature Store is not assumed to implement the checkpoint contract. | Graph state, dashboard | Workflow recovery and public reads depend on separate durable interfaces. | Verify candidate backends, permissions, restart behavior, and secret isolation. | Pending architecture gate |
| A-007 | Provider terms, tokens, attribution, history, and per-location coverage must be checked independently for each selected data product. | Provider-level availability does not guarantee station, pollutant, or historical access at each area. | Source adapters, backfill, report | Some fields or locations may be unsupported and must remain unavailable rather than fabricated. | Review official terms and run field-by-field coverage probes before activation. | Pending source gate |
| A-008 | Initial drift and promotion thresholds are engineering heuristics until calibrated. | No project backtest has yet established false-positive rates or meaningful deltas. | Drift agent, retraining, registry | Automatic training must remain behind safeguards; promotion must remain separately quality-gated. | Calibrate with chronological backtests and owner-reviewed policy before enabling production triggers. | Pending calibration |

| A-009 | Open-Meteo is a weather-adapter candidate subject to non-commercial-use and attribution terms; OpenAQ is a pollutant-observation candidate subject to key, source-level license, coverage, and redistribution checks. | Open-Meteo documents historical ERA5-Land and forecast products, while OpenAQ aggregates source-licensed observations; API access alone does not prove public-use rights or five-area coverage. | Weather and pollutant ingestion, training archive, dashboard | Weather can be fetched through the adapter, but public retention and pollutant-derived AQI remain gated until verified. | Probe exact products and stations, record attribution/licenses and achieved coverage, and confirm intended deployment use. | Candidate only; verification pending |

## 3. References

1. [Approved PRD](../requirements/PRD.md).
2. [Technical Requirements](../requirements/TRD.md).
3. [High-Level Design](../design/HLD.md).
4. [Backend Schema](../design/BACKEND_SCHEMA.md).
5. [Low-Level Design](../design/LLD.md).

## 4. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Initial Phase 5 assumptions register; owner review pending. |
| 1.1 | 2026-12-10 | AgentWeather Engineering Team | Record provider license, attribution, and pollutant coverage gates discovered during implementation. |
