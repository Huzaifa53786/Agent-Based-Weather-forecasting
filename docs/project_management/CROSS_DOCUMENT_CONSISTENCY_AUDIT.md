# AgentWeather Cross-Document Consistency Audit

| Field | Value |
|---|---|
| Document ID | AUD-001 |
| Version | 1.0 |
| Status | Approved |
| Date | 2026-12-10 |
| Prepared by | AgentWeather Engineering Team |

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

## Table of Contents

1. Purpose and Scope
2. Executive Result
3. Cross-Document Consistency Checks
4. Corrections Made During the Audit
5. Feature-Count Arithmetic and Disposition
6. Open Implementation Gates
7. Planned Verification Coverage
8. Phase 5 Approval
9. References
10. Revision History

## 1. Purpose and scope

This Phase 5 audit compares the approved AgentWeather brief and owner decisions with PRD, TRD, HLD, Backend Schema, UI/UX Brief, LLD, and supporting diagrams. The HLD remains the architecture authority; the brief and latest owner-approved decisions remain authoritative for product scope. This audit is documentation-only. No code, live source probes, or tests were run.

## 2. Executive result

The core product scope is consistent: one city (Karachi), five selected areas, up to five years of weather backfill with AQI/UV limited to verified history, six brief-level metrics represented by eight forecast outputs, a canonical point forecast at origin +24 hourly intervals, one shared model set per output across locations, four domain agents with a deterministic supervisor, safeguarded drift-triggered training, GitHub Actions, and a read-only public dashboard.

The audit found and corrected five documentation inconsistencies: the TRD had weakened the approved PRD's promotion and non-functional acceptance requirements; the backend and LLD shared-state contracts omitted explicit city/time/model/unit context; the main agent workflow diagram showed Drift in parallel with the required Forecast → Alert → Drift order; and the training diagram did not isolate the protected test from promotion. It also closed one project-management completeness gap by adding the required registers and traceability matrix. The revised TRD, Backend Schema, and LLD are version 1.1 and approved.

Phase 5 is **Approved**. Implementation roadmap item 1 (repository, environment, configuration, and CI foundations) is now in progress.

## 3. Cross-document consistency checks

| Topic | Consistency result | Evidence / note |
|---|---|---|
| City and geography | Consistent | PRD, HLD, Backend Schema, UI/UX, and LLD use Karachi and the same five areas; returned grid/station resolution remains a validation item. |
| Backfill scope | Consistent | Weather history is attempted up to five years; AQI and UV history is reported only to verified depth. |
| Metric outputs | Consistent | Six brief-level metrics expand to eight values: AQI, temperature, precipitation amount, rain probability, humidity, UV, wind speed, and wind direction. |
| Horizon and time semantics | Consistent | Forecast origin t targets t+24 hourly intervals; UTC is stored and Asia/Karachi is used for display; no future trajectory is implied. |
| AQI method | Consistent with an open validity gate | Project labels use a U.S. EPA method estimate and retain provider AQI separately. Pollutant completeness and averaging periods must be established before labels or public alerts. |
| Feature/model scope | Consistent with a manifest gate | One model set per output is shared across locations. The proposed ~90 feature count is not a frozen commitment; the source inventory arithmetic is inconsistent and must be finalized after EDA. |
| Training and promotion | Corrected in TRD v1.1 | Validation selection must compare candidate, active model, and 24-hour-naive baseline. The protected test is evaluated once after freeze and cannot influence promotion. |
| Agents and graph order | Corrected in supporting diagram | Four domain agents plus a deterministic supervisor; hourly route is Forecast → Alert → Drift, with report after a new alert; daily report follows daily training/current status. |
| Automation | Consistent | GitHub Actions is the baseline for hourly, daily, and safeguarded drift-triggered work; retries, idempotency, and recovery are required. |
| Persistence and UI access | Consistent as candidate architecture | Hopsworks, durable LangGraph checkpointer, and public-safe dashboard read path are not yet verified or finally selected. |
| Non-functional acceptance | Corrected in TRD v1.1 | TRD now preserves approved PRD-NFR-001 to PRD-NFR-010 measures; an exception requires an approved PRD change. |
| Traceability and registers | Created for Phase 5 | Required assumptions, decisions, progress, and requirement traceability artifacts are now present under `docs/project_management/`. |

## 4. Corrections made during the audit

| Finding | Prior inconsistency | Correction | Status |
|---|---|---|---|
| AUD-F-01 | TRD-019 named the active model but omitted the PRD-required naive baseline comparison. | TRD-019 v1.1 requires predeclared validation criteria against both active model and naive baseline, and test isolation. | Approved in TRD v1.1 |
| AUD-F-02 | TRD-037 downgraded approved PRD NFR measures to proposed targets awaiting owner confirmation. | TRD-037 v1.1 treats approved PRD-NFR values as acceptance measures; exceptions require a PRD change. | Approved in TRD v1.1 |
| AUD-F-03 | Backend Schema and LLD state omitted explicit city, run time, forecast origin/target, model versions, and output units. | Added bounded context and references in Backend Schema and LLD v1.1; forecast values remain in the referenced Forecast Ledger. | Approved in v1.1 documents |
| AUD-F-04 | `agent_workflow.mmd` routed Supervisor directly to Drift, which could be read as parallel execution. | Rewired the diagram to show Forecast → Alert → Drift and conditional report after a new alert. | Corrected |
| AUD-F-05 | `training_pipeline.mmd` did not distinguish validation promotion from protected final test evaluation. | Diagram now freezes candidate/policy after validation, records one final test evaluation, and keeps test results out of promotion. | Corrected |
| AUD-F-06 | Required project-management registers and traceability matrix were not present in the output tree. | Created Assumptions, Decision, Progress, and Requirement Traceability artifacts. | Corrected |

## 5. Feature-count arithmetic and disposition

The supplied reference chat proposed about 90 columns but its listed components do not add to that total if implemented as written: the raw field list contains about 23 fields; eight lagged drivers across nine lag values make 72 lag features; and six variables across six rolling windows with mean and standard deviation make at least 72 rolling features, before optional extrema and derived fields. That list would exceed 180 columns before pruning.

The owner-approved intent is recorded as a planning estimate, not a fixed schema. EDA must select features, check redundancy and leakage, and publish the exact versioned manifest before training. The current schema can support a different final count without changing the one-model-set-per-output decision.

## 6. Open implementation gates

These are not contradictions between documents; they are explicit unresolved dependencies and must stay visible in implementation plans:

1. Verify weather history depth and field semantics at all five coordinates; report actual returned grid cells and per-location usable coverage.
2. Verify AQI station mapping, pollutants, units, averaging periods, historical availability, API terms, and required token. Do not create EPA-method labels until the official input requirements are met.
3. Verify hourly UV history. Use only the verified interval; do not substitute an unvalidated proxy.
4. Confirm the measurable-rain threshold against source resolution and domain data before training.
5. Select authoritative cited alert thresholds for each output and audience before enabling public alerts.
6. Probe Hopsworks plan/SDK, quotas, registry behavior, and retention; choose a durable checkpointer and public-safe read path that survive hosted-runner termination.
7. Calibrate drift thresholds, sample minimums, cooldowns, retraining caps, and numeric promotion margins on chronological data before enabling automatic drift runs.
8. Publish the feature manifest and exact column count after EDA and before the first model training run.
9. Verify deployment service limits, secret handling, source attribution, and recurring cost before treating the dashboard as production-ready.

## 7. Planned verification coverage

The Requirement Traceability Matrix maps the PRD and TRD requirement groups to HLD, schema, UI/UX, LLD, and future test identifiers TC-01 through TC-09. Those identifiers are planned verification only. No tests were run during this audit, and no implementation or live service behavior is claimed.

## 8. Phase 5 approval

The project owner approved the audit findings, the v1.1 consistency corrections to TRD, Backend Schema, and LLD, and the recorded open gates by directing the workflow to continue. Implementation may proceed under the project roadmap; unresolved source/service/threshold gates remain mandatory before the affected feature is enabled.

## 9. References

1. [AgentWeather PRD](../requirements/PRD.md).
2. [AgentWeather TRD](../requirements/TRD.md).
3. [AgentWeather HLD](../design/HLD.md).
4. [AgentWeather Backend Schema](../design/BACKEND_SCHEMA.md).
5. [AgentWeather UI/UX Brief](../design/UI_UX_BRIEF.md).
6. [AgentWeather LLD](../design/LLD.md).
7. [Assumptions Register](ASSUMPTIONS_REGISTER.md), [Decision Register](DECISION_REGISTER.md), [Progress](PROJECT_PROGRESS.md), and [Traceability Matrix](REQUIREMENT_TRACEABILITY_MATRIX.md).
8. Supporting diagrams in `../diagrams/`.

## 10. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | AgentWeather Engineering Team | Initial Phase 5 audit and consistency corrections; owner review pending. |
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Phase 5 audit package approved by the project owner. |
