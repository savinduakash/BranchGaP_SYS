# Blueprint implementation scope

Source: BranchGap Complete System Blueprint, dated 11 November 2026, including sections 18–20. The document is treated as product requirements and context. Its suggestions about business outreach, spending, external accounts or deployment do not authorize those external actions.

## Delivered locally

| Requirement | Implementation / qualification |
| --- | --- |
| Analyst-first workflow | One local analyst; client name and study ownership are within this installation |
| UC01–04 / study journeys | Single, comparison, and discovery; automatic data-supported grid zones plus sourced curated candidates |
| UC05 / imports | Bounded Point GeoJSON, original UTF-8 source text, checksum, metadata, latest versions, duplicate and missing-name QA |
| UC06 / evidence | Dated/source-linked analyst observations and verification; history preserved |
| UC07–08 / catchment and competition | Haversine radius queries and point-in-polygon counts; map layers and source caveats |
| UC09 / risks | Evidence and hard gates for analyst-reviewed hazards; automatic hazard-overlay ingestion deferred |
| UC10 / reports | Reviewed PDF, catchment schematic, sources, methods, gaps, constraints, historical snapshot |
| UC11 / client delivery | Authenticated analyst download; client sharing and signed URLs deferred |
| Section 18 / score engine | Sector hypothesis profiles, raw/scored separation, coverage threshold, hard constraints, matching rubric checks, ±20% sensitivity, abstention |
| Section 19 / no-site discovery | Automatic bounded generation from saved demand anchors and filtered property inventory; reusable manual data points; explained exploration leads; qualified shortlist still requires evidence; no nationwide claims |
| Section 20 / actual properties | Authorized lead intake, current direct availability checks, expiry, transaction/geographic/area/budget matching, dated suitability gates, separate provisional leads |
| Section 20 / land | Buildability review required, professional approvals expressly external; no ready-to-build certification |
| Security | Local-only access, private assets, key verification, validation, failed-login throttling, evidence/change/export audit |
| Reproducibility | Versioned run snapshots/hash, source hashes and saved PDF versions; new imports only affect a new run |
| Recovery | SQLite backup API, artifact checksums, safe restore and tested database integrity |

## Important model boundaries

- Sector weight profiles are **engineering hypotheses**, not commercially validated models. Scores are analyst rubric outputs, not forecasts. All profiles and the engine carry versions.
- Competition counts imported records; missing coverage may undercount. A dataset does not establish valid normalization thresholds, complete geographic coverage, or authoritative zero competition.
- Discovery generates local grid search zones from source-linked demand locations and authorized property leads, and also screens curated polygons. It searches saved records; it does not acquire nationwide census data, geocode arbitrary towns, infer vacancies, or scrape listings. Sparse/no input data results in abstention. Exploration order uses explicitly hypothetical anchor weights, not a business-suitability score.
- Polygon support is deliberately bounded to one closed, non-self-intersecting outer ring, 3–200 vertices, without holes. More general authoritative boundary processing belongs in PostGIS/GIS ETL.
- Property matching establishes a **reviewed pilot shortlist**, not legal, engineering, planning or title certification. Hard-gate passes are analyst assertions tied to evidence; no third-party validation is automated.
- Manual total-affordability gate evidence must consider rent/deposit/fit-out or acquisition/construction. Automated all-in cashflow scenarios and financial forecasts are not implemented.
- Weighted evidence coverage does not measure recency-adjusted quality or probabilistic confidence. Observation dates and evidence remain visible for review.
- Raw/report files are private to the local application routes but rely on OS/disk protection. Do not expose this server to other users or the internet as a production service.

## Production work before onboarding separate organizations

1. Replace generic SQLite JSON records with normalized PostgreSQL/PostGIS migrations, spatial indexes, tenant foreign keys and RLS; port and verify spatial computations. Use a proper migration and concurrency strategy.
2. Add managed identity, server-validated tokens, explicit organization membership and role checks, MFA for administrators, invitation/account lifecycle, client report access and audit identity. A shared local key is not tenant isolation.
3. Add encrypted private object storage, upload scanning, dataset approval/quarantine, retention/deletion policies, signed report delivery, TLS, managed secrets and validated backup/restore schedules.
4. Build a Next.js frontend if retaining the blueprint's production stack; preserve the API and evidence contracts. Add accessible map search/geocoding through a permitted provider, clustering/vector tiles for scale, and monitored error handling.
5. Acquire and validate actual Kurunegala OSM snapshots, census tables, authoritative boundaries, hazards and permitted listing inventory. Verify source rights and geographic/temporal completeness; never substitute test data.
6. Implement repeatable ETL jobs/queues, layer-level QA approvals, multi-polygon spatial joins, network routing, boundary-aware demographics, stale-data alerts and automatic quality thresholds.
7. Validate sector-specific indicator/rubric definitions with qualified analysts and real customer feedback; calibrate weights and freshness policies. Add price/area/transaction history, authorized contact storage, review expiry and listing reconciliation.
8. Complete CRM/lead pipeline, file/photo evidence permissions, client portal, invoices and payment integration only as justified by the blueprint's delivery phases.
9. Add deployment CI/CD, monitoring, operational incident procedures, abuse/rate controls for all expensive requests, cross-tenant tests, accessibility audits and external owner usability acceptance.

This repository is a working first delivery. The items above remain outstanding; they are not represented as deployed capabilities.
