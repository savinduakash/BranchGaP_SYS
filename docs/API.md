# Local API

Base URL: `http://127.0.0.1:8000/api/v1`. All workspace endpoints require `X-API-Key` with the terminal-generated analyst key. `/health` is public. No organization selector or user impersonation header is accepted: this is a single local workspace.

Interactive schemas: `/docs`; include the `X-API-Key` header when calling the endpoints from a client. Requests use JSON; validation returns structured 422 responses. Unknown fields on typed models are rejected. Uploads are bounded at 5 MB, including streamed request bodies. Failed access attempts are throttled. Records are durable in SQLite.

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/health` | Local service status |
| GET | `/workspace` | Analyst dashboard records |
| POST / GET | `/studies` | Create / list studies |
| GET / PUT | `/studies/{id}` | Read / edit full intake; editing invalidates review |
| POST | `/studies/{id}/sites` | Add known candidate; [longitude, latitude] WGS84 |
| POST | `/studies/{id}/discover-areas` | Automatically generate zones from saved sources/inventory; JSON options `cell_size_m` (250–5000, default 1000) and `max_results` (1–10, default 5) |
| POST | `/data-points` | Add one source-linked reusable competitor/demand location; stored as an independent source record |
| POST | `/studies/{id}/areas` | Add sourced town/zone polygon in discovery mode |
| POST | `/studies/{id}/sites/{candidate}/evidence` | Record factor value, source, date, rubric, verification and normalized score |
| POST | `/studies/{id}/areas/{candidate}/evidence` | Same evidence workflow for area candidates |
| POST | `/studies/{id}/sites/{candidate}/gates` | Record keyed dated hard gates |
| POST | `/studies/{id}/areas/{candidate}/gates` | Market-level hard gates |
| POST | `/imports` | Import source, license, retrieval date, category and `raw_base64` original file bytes (or `raw_geojson` UTF-8 text / `geojson` object for API clients) |
| GET | `/imports/{id}/quality` | Validation/lineage summary |
| GET | `/pois?category=&bbox=&offset=&limit=` | Latest de-duplicated source snapshots; paginated, optional W,S,E,N bbox |
| POST | `/studies/{id}/analyze` | Synchronous pilot-scale analysis; saves immutable run/input snapshot |
| GET | `/runs/{id}` | Historical analysis snapshot/results |
| POST | `/studies/{id}/review` | Analyst signs off current run |
| GET | `/studies/{id}/report` | Export current reviewed PDF; idempotent for unchanged report inputs |
| GET | `/reports/{id}` | Historical report metadata and snapshot |
| GET | `/reports/{id}?download=true` | Historical private PDF |
| POST | `/properties` | Authorized premises/land lead; starts advertised/unconfirmed |
| POST | `/properties/{id}/availability-checks` | Dated direct owner/agent check and configurable TTL |
| POST | `/studies/{id}/property-matches/{property_id}` | Evidence-backed suitability review for this study |
| GET | `/studies/{id}/property-shortlist` | Current actionable matches, unranked verified leads, provisional leads, and exclusions |

Observation factors: `demand`, `access`, `cost`, `risk`. Higher normalized scores always indicate greater suitability. An analyst must document the normalization rule; verified observations need a past timezone-aware timestamp and source. Observations are not independently verified by the server.

Site gates: `permissions`, `utilities`, `access`, `hazards`, `control`. Area gates: `permissions`, `access`, `hazards`. Property matching also needs `operations`, `affordability`, and `buildability` for land. Pass/fail gates require `evidence` and a timezone-aware `observed_at`; unknown states are permitted without them.

Report version IDs are UUIDs. Report and raw-file directories are outside the static web root. Any input edit forces a new analysis/review before export. Historical reports retain the original availability and input snapshots; a new export checks current availability again.

The service binds to localhost and does not offer a production tenant/auth contract. Expensive-job queues, nationwide scale, full request-rate controls and external dataset automation remain production work.


Automatic discovery is restricted to `DISCOVERY_NO_SITE`. A supplied `search_center` is used with `search_radius_km`; Kurunegala has an explicitly approximate preset when no centre is supplied. Other places require a centre. The response contains generated areas, source versions, input hash, region/grid parameters, exploration explanations, property lead snapshots, missing-data guidance and state. Empty/competitor-only data does not produce speculative zones. Each run is archived. Existing curated areas and manual evidence for unchanged generated geometries are preserved. Generation invalidates the current analyst review.

Dataset categories now include sector competitors plus `clinic`, `hospital`, `residential`, `office`, `market`, `school`, `transit`, `construction`, and `supplier`. `GET /pois?category=all` supplies the discovery map. Manual data points require `label`, `[longitude,latitude]` coordinates, category, source, license and a past timezone-aware `observed_at`. No external-data fetch happens during discovery.

## Population workbooks

`GET /population?q=Kurunegala&offset=0&limit=50` searches imported GN totals by administrative names/codes. Maximum page size is 200. `GET /population/datasets/{dataset_id}/rows?sheet=0&offset=0&limit=50` exposes preserved nonempty source rows with Excel column letters and original row numbers, including supplementary tables. Both require the analyst key. Dataset metadata is included in `/workspace` as `population_datasets`.

Local ingestion: `PYTHONPATH=.dependencies:. python3 scripts/import_population.py FILE.xlsx ...`. Exact originals and extracted source cells are preserved under private `data/raw`, with SHA-256 duplicate detection. The supplied `GN_population_excel.xlsx` is normalized to GN records, checked for unique district/DS/GN keys and male/female totals. Other workbooks are preserved as source tables, not automatically joined or added together. Source publisher, license and truth remain unverified. Ethnic-group suppression markers remain literal source values. No demographic subgroup influences suitability scores. No geometries or catchment estimates are inferred.

After importing, restart the local server and reload **Data & sources** to search population. Population findings must still be recorded as dated study evidence to affect assessments.
