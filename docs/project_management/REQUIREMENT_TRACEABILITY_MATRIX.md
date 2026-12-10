# AgentWeather Requirement Traceability Matrix

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | RTM-001 |
| Version | 1.0 |
| Status | Approved |
| Date | 2026-12-10 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Scope
2. Traceability Matrix
3. Exclusions and Ownership
4. References
5. Revision History

## 1. Purpose and Scope

Map product requirement groups through technical requirements, architecture, schema, user experience where applicable, low-level design, and future verification. Grouped rows preserve full requirement coverage while avoiding repeated one-to-one mappings for requirements implemented by the same modules.

## 2. Traceability Matrix

Planned test identifiers below describe future verification; none have been implemented or executed. `N/A` means the artifact has no direct responsibility for the requirement, with the reason stated.

| Product requirement | Technical requirements | HLD | Backend Schema | UI/UX | LLD | Planned verification |
|---|---|---|---|---|---|---|
| PRD-FR-001 to 003: five locations, hourly sources, bounded backfill and coverage | TRD-004 to 009, 012 to 013, 023, 026, 030 to 031, 035 to 036 | §§6–8, 12, 16 | §§4–6, 13 | §§6.1–6.2, 8 | §§4–7, 17, 19–20 | TC-01 source/location lineage, returned grid/station IDs, idempotent coverage reconciliation, and per-target history report |
| PRD-FR-004 to 008: six metrics/eight outputs, +24h point, AQI, rain separation, validation/imputation | TRD-005 to 013 | §§7.3, 9–10 | §§2, 6–7 | §§5–7 | §§6–8, 10 | TC-02 timestamp continuity and +24h labels; TC-03 units, bounds, missing-versus-zero, AQI period and precipitation semantics |
| PRD-FR-009 to 013: EDA, model families, baselines, temporal evaluation, registry, explainability | TRD-014 to 022, 023–024 | §§8–9 | §§6, 10 | §§6.6–6.7, 9 | §§7, 9, 11, 15, 18–19 | TC-04 EDA/feature leakage; TC-05 chronological splits, candidate-vs-naive/active comparison, protected test isolation, promotion and rollback |
| PRD-FR-014 to 018: graph, four agents, deterministic supervisor, alerts, grounded report, drift, logs | TRD-025 to 029, 034–035 | §§8, 10, 13–14 | §§8–11 | §§6.3–6.5, 6.8–6.9 | §§10–15, 17–19 | TC-06 graph routing/checkpoints, sourced alert rules, report fallback, delayed labels, safeguards, safe logs |
| PRD-FR-019: hourly, daily, and drift-triggered automation | TRD-030 to 032, 038 | §§5, 12, 14 | §§8, 11 | N/A — workflow schedules are not dashboard behavior | §§13, 15, 17, 19 | TC-07 schedule offsets, permissions, idempotency, overlap control, missed-run recovery |
| PRD-FR-020 to 021: dashboard content and uncertainty/provenance states | TRD-033, 037, 039 | §§8, 11–15 | §§7–8, 12–13 | §§4–10 | §§10–12, 16–17 | TC-08 location/output coverage, freshness/error states, source and model provenance, read-only access, accessibility and performance |
| PRD-FR-022 to 023: final documentation, public repository, and secret handling | TRD-001 to 002, 032, 034–039 | §§12–16 | §§3, 13–14 | N/A — final report/repository security are outside the UI brief | §§2, 4, 17–18, 21–22 | TC-09 documentation/config review, secret scan, least-privilege workflow, retention, deployment and cost evidence |
| PRD-NFR-001 to 010: runtime, recovery, dashboard behavior, security, reproducibility, accessibility, cost, retention | TRD-032 to 039 | §§12–15 | §§3, 8, 11–14 | §§8–10 | §§16–18 | TC-07 to TC-09; measured against the approved PRD acceptance values |

## 3. Exclusions and Ownership

- Provider, storage, and dashboard-read mechanisms are not final API contracts until the service probes pass. Their current owner is the implementation architecture work under the gates in the audit.
- The UI/UX Brief does not define CI schedules or final report content; those are correctly mapped as N/A above.
- The exact feature-column manifest is owned by the LLD/feature engineering work and must be versioned before training, as required by Backend Schema §6.1.

## 4. References

1. [Approved PRD](../requirements/PRD.md).
2. [Technical Requirements](../requirements/TRD.md).
3. [High-Level Design](../design/HLD.md).
4. [Backend Schema](../design/BACKEND_SCHEMA.md).
5. [UI/UX Brief](../design/UI_UX_BRIEF.md).
6. [Low-Level Design](../design/LLD.md).

## 5. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Initial Phase 5 traceability matrix; future verification IDs are planned only. |
