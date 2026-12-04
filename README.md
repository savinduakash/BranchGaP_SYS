# BranchGap

A working, local analyst MVP built from `BranchGap_Complete_System_Blueprint_Property_Availability.docx`, including the known-location and property-discovery journeys in sections 19–20. This is a single-analyst pilot, not the full production SaaS described in the blueprint.

## Run

Python 3.12+ and pip are required. Dependencies have already been installed in this workspace.

```sh
./scripts/start.sh
```

Open **http://127.0.0.1:8000** and enter the analyst access key printed in the terminal. The key is regenerated on restart unless `BRANCHGAP_TOKEN` is set. Stop the server with Ctrl+C.

On a fresh checkout:

```sh
python3 -m pip install --target .dependencies -r requirements.lock
./scripts/start.sh
```

The launch script resolves its own directory and works without a Python virtual environment. To use a normal virtual environment instead, install `requirements.lock` into it and run `python -m api.main` from the project root.

## Working features

- Responsive analyst dashboard, study list, source ledger, property inventory, report archive, and audit log.
- Known-site assessment (one property), comparison (up to five), and bounded discovery studies with client, sector, geography, budgets, transaction and space requirements.
- Leaflet map with candidate pins, catchment circles, imported competitor points, layer controls, polygon areas, and click-to-enter coordinates. Coordinate forms work without an online basemap.
- Versioned POI GeoJSON imports, exact original file-byte preservation, SHA-256 checksums, duplicate detection, missing-name counts, coordinate and shape validation. Latest dataset versions are selected deliberately when an analyst reruns analysis; saved runs do not silently refresh.
- Geodesic radius competitor counts and point-in-polygon area counts. Imports do not establish a complete census, and uncalibrated competitor counts remain unscored.
- Dated factor observations, verification states, source references and scoring rubrics. Missing/unverified evidence stays unscored. Prototype sector profiles make their weights visible; qualified weighted coverage must reach 60% before a score appears.
- Dated hard-constraint evidence. Failed conditions override scores; unknown conditions remain unresolved. Comparable sites require matching factor sets/rubrics before ranking. Sensitivity varies scored factor weights by ±20%; near ties are explicit.
- Automatic discovery creates bounded search zones from saved sector-relevant demand anchors and authorized property inventory. New discovery studies run it automatically; **Discover locations** refreshes it. Exploration priority is a labelled, unvalidated proxy; full suitability recommendations still need evidence and review. Curated town/zone polygons remain supported.
- Authorized property leads, owner/agent availability checks with expiry, historical check records, and study-specific suitability reviews. Matching checks geography, transaction, usable area, affordability and operational constraints. Land adds a buildability evidence gate. Independent professional approvals remain required.
- Analyst-reviewed, four-part English PDF reports with catchment diagrams, evidence, source dates/checksums, missing inputs, methods, and property findings. Larger studies can span additional pages. Exported PDF versions and their snapshots remain immutable; later availability changes do not rewrite them.
- Local analyst access key, failed-login throttling, bounded imports, private report/raw-file storage, strict request validation, same-origin API use, and local-only binding.
- Database/raw-file/report backup and safe restore to a new directory.

## First workflow

1. Create a study and choose single-site, comparison, or discovery.
2. Import your authorized Kurunegala pharmacy Point GeoJSON through **Data & sources**. Record its source, license and retrieval time. No real POI or property data is bundled.
3. For known sites, enter candidate coordinates or click the map. For discovery, the system generates search zones from saved data without candidate input. Kurunegala has an approximate centre preset; otherwise enter a search centre or choose it on the map. If no relevant data exists, the system explains what to add.
4. Add factor observations and their normalization rules; leave unknown factors absent. Review hard constraints with dated evidence. Verified means the analyst has checked the supplied evidence; it is not an automatic validation of its truth.
5. Run the assessment and inspect coverage, blockers and limitations. Evidence/requirements changes invalidate the current review.
6. Review/sign off, then export the PDF.
7. In discovery, add authorized listings to inventory, record current direct confirmations, and open **Check property shortlist** in the study to review suitability. Only fully reviewed, currently available matching properties enter the actionable shortlist.

All bundled test records are explicitly synthetic and run in temporary workspaces. They are not seeded into your database. Online OpenStreetMap basemap tiles need internet; app code, geometry layers, analysis, records and reports are local.

## Verification

```sh
PYTHONPATH=.dependencies:. python3 -m unittest discover -s tests -v
node --check app/app.js
```

The backend suite covers authentication, input limits, geographic calculations, import lineage/de-duplication, missing-data propagation, ranking comparability, reproducibility, review invalidation, PDF content/snapshots, property expiry/unavailability, land checks, area discovery, and backup restoration. PDF text assertions use the installed `pdftotext` executable (Ubuntu package `poppler-utils`).

Optional real Chrome smoke check, using a temporary browser profile and synthetic workspace:

```sh
PYTHONPATH=.dependencies:. python3 scripts/browser_check.py
```

This requires an installed Google Chrome at `/usr/bin/google-chrome` and Python `websockets` (already available on this machine). It saves screenshots to `docs/screenshots/`. It does not modify the real workspace. On restricted sandboxes, the test client's thread communication and local browser/server sockets may require execution outside the sandbox.

## Configuration and records

| Environment variable | Purpose |
| --- | --- |
| `PORT` | Local port, default `8000` |
| `BRANCHGAP_TOKEN` | Optional persistent analyst key; otherwise generated each run |
| `BRANCHGAP_STORAGE` | Optional private storage root, default project directory |
| `BRANCHGAP_DB` | Optional SQLite database path; default storage root `data/branchgap.sqlite` |

The default database is `data/branchgap.sqlite`. Uploads through the browser are limited to 3.5 MB to fit the 5 MB request limit after base64 transport. Original imports are under `data/raw/`; historical PDFs are under `reports/`. These directories are not served as web assets. Access keys, database contents, imports, and reports are excluded from source control. The database stores study snapshots, evidence versions, property reviews, source metadata and audit events. Protect the local OS account and disk; the prototype does not provide application-level at-rest encryption.

## Backup and restore

Run backups while the analyst is not changing records to keep the database and artifact set aligned. The SQLite backup API provides a consistent database snapshot. Backup archives contain private data; store them with appropriate access controls and encryption.

```sh
python3 scripts/backup.py create --output /tmp/branchgap-backup.zip
python3 scripts/backup.py restore --archive /tmp/branchgap-backup.zip --destination /tmp/branchgap-restored
```

Restore validates checksums and paths, refuses an existing destination, and checks database integrity. To inspect the restored workspace independently:

```sh
BRANCHGAP_STORAGE=/tmp/branchgap-restored PORT=8001 ./scripts/start.sh
```

Automated off-device backups, scheduled restore drills and monitoring are deployment work, not configured services in this repository.

## Architecture and delivery boundary

This pilot uses **FastAPI + SQLite + a browser-native JavaScript frontend + vendored Leaflet + ReportLab**. It is intentionally light enough to run as one Python process. It implements the blueprint's first analyst workflow, with manually reviewed evidence and property inventory. The original Next.js/PostGIS/managed-auth architecture remains the production target; this checkout does not pretend to implement multi-tenant SaaS, row-level isolation, a customer portal, payment processing, or verified nationwide datasets.

See [implementation scope](docs/IMPLEMENTATION.md) for requirement coverage and the production backlog, [API notes](docs/API.md) for endpoints, and [third-party notices](docs/THIRD_PARTY_NOTICES.md) for Leaflet/OSM information. No hosted deployment was created: the Python backend and private local records need a server deployment rather than static website hosting.

## Basemap shows “403 Access blocked”

The app now sends the page origin with browser tile requests (`strict-origin-when-cross-origin`), as required by OpenStreetMap's tile policy. The previous `same-origin` setting suppressed that identification for external images. Restart the server after updating and reload the page; use the newly printed access key if it changed. If tiles still fail because of a network or provider restriction, the app removes the failed layer and shows a notice; site markers, imported POIs, geometry and analysis continue to work. Do not work around an upstream block with spoofed identities or rotating proxies.

Automated browser checks intercept all OpenStreetMap tile requests, check the real outgoing referrer header, and simulate an access denial. They do not download community-server tiles or verify live provider availability.

## Automatic location discovery

1. Under **Data & sources**, import demand-location GeoJSON or click **Add data location** to save individual sourced locations. Examples include clinics/hospitals for a pharmacy, construction/suppliers for hardware, and offices/markets for a café. These records are reusable across studies. Competitor-only data cannot establish demand.
2. Add any authorized property listings to **Property inventory**, including transaction, price, area and availability evidence.
3. Create a study with **Market & property discovery**, business sector, search scope/radius, budget and requirements. Discovery starts automatically. No candidate properties or zone polygons are required.
4. Review the generated zones on the map and their source-linked explanations. Use **Discover locations** after adding data, changing scope, or refreshing inventory. A changed scope invalidates existing generated-area assessment until discovery reruns.
5. Add manual observations and hard-gate evidence to the generated zones, then **Run assessment**. Repeating discovery preserves manual evidence when the exact zone geometry remains the same. Curated areas are preserved as well.
6. Open **Check property shortlist** to review actual inventory matches separately. A generated zone does not establish an available premises or land parcel.

The local algorithm divides the bounded region into approximate metric grid cells (default 1 km; coarser for large searches), retains cells containing relevant source records or matching inventory leads, and orders exploration by sector-weighted recorded anchor counts, then current property confirmations and lead counts. It does not reward empty cells for having zero recorded competitors. Its weights and anchor counts are proxies, not calibrated demand/sales estimates. All generated observations start unscored; missing hazard, population, access and permissions data remain unknown.

**Data boundary:** this version searches your saved datasets and inventory. It does not automatically download census data, geocode arbitrary town names, query live listing platforms, or invent locations when no usable records exist. Supply an approximate regional search centre for towns other than the Kurunegala preset. The source/version snapshots and geometry-generation parameters are saved with each discovery run.

## Import GN census totals

Back up the workspace before the first GN census import. The importer adds two
tables to the existing SQLite database during the first successful import.

```sh
python3 scripts/backup.py create --output /tmp/branchgap-before-gn-census.zip
python3 scripts/import_gn_census.py \
  data/census/branchgap_verified_2024_census_gn_population.csv \
  --version dcs-2024-v1
```

Use a comma-delimited UTF-8 CSV (an optional BOM is supported) with these
columns in any order:

```csv
district_code,ds_code,gn_code,gn_name,ds_name,total_population,census_year,source
```

Every field is required. Codes are stored as text to retain leading zeros.
Population must be a nonnegative integer and year a positive four-digit year.
Each district/DS/GN code combination may appear once per import. A version
cannot be reused. Use a new version for a revised dataset.

If the CSV is unavailable, import the supplied workbook using the app's Python
environment. It reads the GN-level sheet and requires the workbook's
`MATCHES_BOTH_DCS_2024_TABLES` marker on every row.

```sh
PYTHONPATH=.dependencies:. python3 scripts/import_gn_census.py \
  data/census/branchgap_verified_2024_population_data.xlsx \
  --version dcs-2024-v1
```

The database defaults to `data/branchgap.sqlite` and respects
`BRANCHGAP_STORAGE` and `BRANCHGAP_DB`. Use `--database path/to/branchgap.sqlite`
to target a specific existing workspace database. Save a backup of that
database before importing if it differs from the default. Each import stores
the filename, SHA-256 checksum, timestamp, and row count. Validation or write
failures leave the database unchanged.

These administrative totals are stored in `gn_census_population`, with
version metadata in `gn_census_imports`. They feed no scoring or commercial
report estimates in Phase 1. The importer accepts census rows and does
not use the provisional polygon file.

```sh
PYTHONPATH=.dependencies:. python3 -m unittest discover -s tests -v
```

## Population Intelligence

Start BranchGap with `sh scripts/start.sh` and open
`http://127.0.0.1:8000`. Sign in with the access key printed in the terminal and
select **Population Intelligence**. GN geometry processing requires Python
bindings for GDAL with GEOS and PROJ support. The system Python on this
workspace already provides them. On Ubuntu, use the distribution's
`python3-gdal` package and run the app with its system Python.
`BRANCHGAP_MAX_GN_BOUNDARIES` sets the per-import feature limit (default 5,000).
Uploads are limited to 3.5 MB and each geometry to 20,000 positions.

### Import and review the supplied datasets

1. Back up the workspace before the first import. The SQLite snapshot includes
   the boundary source bytes and all review and calculation tables.
2. For a fresh workspace, import
   `data/census/branchgap_verified_2024_census_gn_population.csv` with the
   census command above. It was exported from
   `data/census/branchgap_verified_2024_population_data.xlsx` and contains
   1,610 census rows across 30 DS divisions. The live workspace already
   contains these same census records from the workbook as `dcs-2024-v1`.
3. In **Population Intelligence**, choose **Import GN polygons** and select
   `data/boundaries/branchgap_kurunegala_population_candidate_TEST_ONLY.geojson`.
   Enter source, license or permission, and retrieval timestamp using your
   source documentation. This file is already in the live workspace as
   `gn-boundaries-84e2c2fa27ce73c2`. Duplicate bytes are rejected.
4. Select both versions and choose **Propose matches**. Review proposals with
   the original GN and DS labels, composite census identity, and history.
   The three DS spelling aliases aid matching. Verification requires an
   analyst to attest to an authoritative boundary-to-census code reference
   and record the reference and evidence. The original polygon population
   fields never contribute to calculations.
5. Choose a saved property or study candidate and radius. Calculate coverage
   and inspect GN contributions. The dev-only switch adds a separate
   candidate-only subtotal for applicable intersections. Overlap and duplicate
   administrative assignments are excluded. Geographic and population
   evidence coverage are measured separately.
6. Review the calculation and attach it to a study. Run the study assessment
   again, then use its ordinary sign-off and export workflow. A PDF can show a
   whole-catchment estimate only when verified evidence covers the full area
   and the attached calculation is approved and current when analyzed.
   Previously generated reports remain historical snapshots.
7. For an industry study, **Population scoring** allows an analyst to supply
   a weight, population range, and documented rationale. It defaults to off
   and applies only to candidates with approved, current, complete verified
   evidence. It retains the original evidence coverage minimum and hard
   constraints. Population context alone does not establish purchasing demand.

The supplied polygons remain provisional. The original file marks 71 links
unresolved. The new proposals use normalized labels independently across the
source and census rows. No proposal is independently verified.

### Interfaces and storage

All API routes use the existing local analyst access key under `/api/v1`.

| Route | Purpose |
| --- | --- |
| `GET /gn/datasets` | Boundary and census versions and provenance |
| `POST /gn/boundaries` | Boundary upload using base64 encoded GeoJSON |
| `GET /gn/boundaries/{version}/original` | Exact source bytes |
| `GET /gn/boundaries/{version}/feature` | One polygon by `identifier` |
| `POST /gn/matches/propose` | Generate proposals for a dataset pair |
| `GET /gn/matches` | Paginated links and their current statuses |
| `GET /gn/matches/history` | Boundary decision history |
| `POST /gn/matches/review` | Append an analyst decision |
| `GET, POST /gn/catchments` | List saved calculations or run a new one |
| `GET /gn/catchments/{id}` | Retrieve an immutable calculation and its approval |
| `POST /gn/catchments/{id}/approve` | Record analyst review |
| `POST /studies/{id}/population-evidence` | Attach an approved calculation |
| `PUT /studies/{id}/population-scoring` | Set an optional rubric or clear it with an empty body |

Additive SQLite migrations create `gn_boundary_datasets`, `gn_boundaries`,
`gn_census_matches`, `population_catchment_runs`, and
`population_evidence_reviews`. The first operation requiring each table
applies its migration in the same transaction as its writes. Match decisions
are append-only. Each completed calculation stores its GN contributions,
projection, dependency versions, and census and boundary lineage as a
snapshot. The existing backup command includes the new tables automatically.

### Authoritative GN boundary verification

Under **Population Intelligence → Authoritative boundary verification**, use
**Import authoritative source**. The standard polygon importer remains
available for provisional datasets.

Supply a publisher-documented GeoJSON FeatureCollection with an `id` (or
`properties.shapeID`) and a Polygon or MultiPolygon per GN. Geometry must be
EPSG:4326 longitude/latitude. Each feature must carry exact digit strings in
`properties.district_code`, `properties.ds_code` and `properties.gn_code`.
Preserve leading zeros and use a documented crosswalk if the source encodes
keys differently. Include `gn_name` and `ds_name` for review display if available.
Provide the publisher, HTTPS source link, release or effective-date reference,
licence or permission reference, retrieval time, and notes documenting the
source lineage and transformation or crosswalk. BranchGap records these
declarations. The analyst checks them against the publisher documentation.
Export only the fields used for reconciliation. The existing 3.5 MB,
feature-count and geometry limits also apply here.

Choose the census version and the provisional boundary version. The import
stores the supplied bytes and creates a separate `gn-authority-…` boundary
version. Every exact composite-key match starts as a candidate. Invalid or
duplicate keys, duplicate source bytes, and geometry errors roll back the
import. Partial releases are allowed, and the reconciliation export lists
census keys without imported authoritative geometry.

The queue compares both versions using local Lambert azimuthal equal-area
overlays. It reports intersection area, the share of each polygon covered, and
intersection over union (IoU). IoU below 90% flags a boundary difference.
Competing overlaps within five percentage points of the top IoU are flagged
as ambiguous. It also flags absent overlap, code conflicts, and multiple
provisional links. These thresholds prioritize review. The analyst determines
whether the publisher's evidence supports verification.

To verify a link, review the publisher, licence, and exact code mapping.
Record the evidence URL, supporting findings, and a resolution for any
comparison flags. Approval applies to the authoritative geometry only.
Rejection and subsequent decisions append history. Export **Reconciliation
JSON** to retain the source references, comparison measurements, current
statuses, and review history. Existing provisional boundaries, their reviews,
and prior catchments remain available. To use approved boundaries in a study,
run a new catchment against the authoritative version and its pinned census
version, then follow the existing catchment approval and study review process.

All routes require the local analyst key. The new endpoints are
`POST /api/v1/gn/authoritative-boundaries`,
`GET /api/v1/gn/authoritative-boundaries/{version}/queue`,
`GET /api/v1/gn/authoritative-boundaries/{version}/report`, and
`POST /api/v1/gn/authoritative-boundaries/{version}/review?boundary_id=…`.
Fetching originals and individual features uses the existing boundary routes.
The first successful import creates the authoritative dataset, queue and
review tables transactionally. The ordinary SQLite backup includes them.

### Kurunegala district verification priorities

Open **Population Intelligence → District verification priorities**. The map
starts with all 22 documented reference points. Select the provisional and
census versions, optionally choose a reconciled authoritative version, then
select **Build district queue**. Filter by priority group or discovered lead.
Town configuration accepts a sourced centre, an adjustable radius, or an
analyst-defined EPSG:4326 polygon. Changes use the existing records and audit log.

The [town registry](data/metadata/kurunegala_priority_centres.json) records
point sources and district evidence. Twenty-one references use the
[GeoNames Sri Lanka extract](https://www.geonames.org/export/) (CC BY 4.0).
Giriulla uses the Kurunegala-side Negombo Road reference in the
[Pannala Pradeshiya Sabha Gazette schedule](https://documents.gov.lk/view/gazettes/2022/10/2022-10-28%28IV-B%29E.pdf).
It supplies a reference point for the research buffer.

The queue lists each provisional boundary once across overlapping zones and
groups proposed assignments by composite census code. Zones linked to studies
with a recorded client are prioritized. The [DCS provisional household
extract](data/census/kurunegala_2024_dcs_households.json) contains all 1,610
district GN records, reconciled by composite key. Individual GN totals are
administrative counts. Whole-zone population and household estimates require
full coverage from approved authoritative geometry and the relevant census
data. Area weighting assumes uniform distribution within a GN division.
[DCS census releases](https://www.statistics.gov.lk/Population/StaticalInformation/CPH2024/)

Additional research leads use administrative census totals, recorded
businesses and anchors, and current availability-confirmed property leads.
Property suitability derives from the existing study shortlist. Point
observations come from incomplete source snapshots. Growth and infrastructure
status require suitable dated evidence. The default priority weights are
25/20/15/15/10/10/5. Scores use documented normalization benchmarks and
require at least 70% observed configured weight. Comparisons group zones
with the same observed factors and commercial snapshot checksums.
Verification priority is independent of commercial site suitability.

Use the authenticated API at `GET /api/v1/gn/priority-zones` for the registry
and `PUT /api/v1/gn/priority-zones/{town_id}` for audited overrides.
`POST /api/v1/gn/priority-zones/report` accepts the boundary and census
versions, optional authority version, town selection, discovery flag, and
weights. For the first-town queue, send `towns: ["kurunegala"]` and
`discover: false`. Add `?download=true` for the report attachment.

For deployment, request a polygon extract covering the Kurunegala 5 km
zone and confirm the publisher, release date, geographic coverage, licence,
and DCS 2024 district/DS/GN crosswalk. Use the existing **Authoritative
boundary verification** workflow to reconcile and review it, then rebuild
the queue with the approved version and run the existing study or property
catchment review. Relevant source portals include:

- [Survey Department geographical names service](https://app.survey.gov.lk/geoname/)
- [NSDI GN polygons and census-code fields](https://www.gisapps.nsdi.gov.lk/server/rest/services/Srilanka/All_Layers/MapServer/140)
- [DCS GN population dashboard](https://cartographydcs.maps.arcgis.com/apps/dashboards/7b775eae6a4144f593e890a349d40a36)
- [Kurunegala District Secretariat](https://www.kurunegala.dist.gov.lk/index.php?lang=en)
- [Divisional Secretariat directory](https://pubad.gov.lk/web/index.php?Itemid=208&id=24&lang=ta&limitstart=10&option=com_content&view=category)
- [Kurunegala UDA development plan](https://www.uda.gov.lk/attachments/devplan_detailed/Development%20Plans%202019-2030/Kurunegala/Kurunegalav1.pdf) for dated planning context

### Versioned multi-industry assessment

Open a study and choose **Assessment profile**. Existing studies continue to
use their current scoring path until a new profile is selected. The assessment
registry in [api/assessment.py](api/assessment.py) defines indicator IDs,
applicability, units, required evidence, freshness windows, review requirements,
weights, and hard constraints. Built-ins cover groceries, pharmacy, food service,
retail, healthcare, education, warehousing, industrial facilities, tourism,
vehicle services, and a customizable industry profile.

The general retail profile uses demand 20%, competition 15%, accessibility 15%,
property/finance 15%, ecosystem 10%, physical risk 10%, infrastructure 5%,
growth 5%, and visibility 5%. Indicators divide their category weight equally.
These defaults are unvalidated business hypotheses. **Revise profile weights**
creates a new version with a parent reference and analyst rationale. Each study
and run keeps its full selected profile snapshot. Re-review observations when
switching profile versions.

**Known property.** Add the site's coordinates or link a saved inventory
listing. Comparison studies accept up to five sites. Record measured
indicators, date and source, the shared rating rubric, and the reviewer.
Use **Record costs** for sourced, itemized terms. Monthly cost combines rent
and operating costs. Lease upfront combines deposit and setup. Acquisition
upfront combines purchase price and setup. A subtotal is unavailable when a
required component is missing. Business income forecasts and financing are
outside these arithmetic summaries.

**No property selected.** Run existing area discovery using the selected
industry's relevant observations. Area scores remain separate from property
scores. In **Browse saved inventory**, filter by location, transaction, search
area, budget, measured area, industry, availability date, study review and
dated access, parking, utility and planning findings. Confirmed, unverified,
expired and unavailable listings appear separately. Link up to five
plausible properties for individual assessment. Discovery reports state
when no assessed inventory candidate has an eligible recommendation.

A numeric score requires at least 60% qualified weighted evidence. The
aggregate divides the weighted score by qualified weight. Stale, future,
unreviewed and missing evidence is excluded. Comparable candidates use the
same set of scored indicators and the same documented rubrics. Sensitivity
varies each scored indicator weight by ±20%. Hard failures override the
score. Unresolved mandatory conditions restrict the result to a conditional
option or insufficient evidence. A not-applicable finding is available for
defined waivable conditions and requires dated evidence. Transaction, price,
measured area, search boundary and linked inventory availability are checked
separately from weighted indicator scores.

Raw competitor counts describe mapped inputs with unknown completeness.
A competition score needs independently reviewed evidence and a documented
rubric. Population, households and demographics are context in these
profiles. Candidate GN estimates and district verification-priority scores
carry zero commercial suitability weight. Reviewed census catchments keep
their separate geographic and evidence-coverage metadata.

Run the assessment and use **Analyst sign-off** to record the reviewer and
recommendation. The PDF includes profile version, constraints, exposure to
missing data, category breakdown, sources and dates, and cost inputs.
Availability or evidence changes invalidate current export eligibility.
Historical PDFs remain available in the archive.

For a real Kurunegala assessment, first record the customer's industry,
transaction, search area, floor or land area and budget. Add an authorized
site or run discovery from recorded sector observations. Obtain current
availability, measured dimensions, dated lease or acquisition terms and
operating/setup costs. Collect comparable competitor and customer surveys,
access and parking inspections, utilities, hazard and safety evidence,
and relevant dated plans. Obtain qualified review of title, zoning,
permissions, engineering and sector licensing as applicable. For a
reportable population catchment, obtain authoritative coded GN polygons
and complete the separate reconciliation and catchment review. Use the
same rubrics when comparing sites.

Core API routes include `GET/POST /api/v1/assessment/profiles`,
`PUT /api/v1/studies/{id}/assessment/profile`, and the assessment
`inventory`, candidate `evidence`, `gates`, and `financial` routes.
The framework uses the existing SQLite records and audit ledger.

### External geographic acquisition and study screening

The connector CLI uses system Python with GDAL/OGR, GEOS, PROJ and the GDAL
OSM driver. Run from this directory with `PYTHONPATH=.dependencies:.`.
Back up the workspace with `python3 scripts/backup.py create --output /tmp/branchgap-before-geodata.zip`
and restore-test the backup before importing into an existing workspace.
To validate a source first, pass `--database /path/to/test.sqlite` before the subcommand.

For a small, analyst-triggered refresh, run:

```sh
PYTHONPATH=.dependencies:. python3 scripts/acquire_geodata.py overpass \
  --source-id kurunegala-overpass-pilot --bbox 80.356 7.480 80.373 7.495 \
  --contact 'operator@example.org' --categories pharmacy bank grocery cafe healthcare education vehicle retail office transit roads
```

Replace the example contact with the operator's contact. The extent is
longitude/latitude in west, south, east, north order. Overpass queries use a
fixed endpoint, bounded area, time and response sizes, a per-workspace
two-minute request interval and a 24-hour cache. `--force` bypasses the
cache and respects the request interval. An incomplete, failed or empty
response cannot replace the active snapshot. The refresh ledger shows the
outcome and retained version. Public-service outages and request limits
can prevent a refresh.

For wider areas, obtain the [Geofabrik Sri Lanka OSM extract](https://download.geofabrik.de/asia/sri-lanka.html)
or an appropriately clipped XML/PBF export. For example, after obtaining the
file and checking its exact source timestamp:

```sh
PYTHONPATH=.dependencies:. python3 scripts/acquire_geodata.py extract data/sri-lanka.osm.pbf \
  --source-id kurunegala-osm-extract --bbox 80.356 7.480 80.373 7.495 \
  --source-date '2026-11-18T21:21:02Z' --release 'Publisher release identifier' \
  --source-url https://download.geofabrik.de/asia/sri-lanka.html
```

Use the file's actual source timestamp and release. To make repeat imports
smaller, prepare a padded clip with the optional Osmium utility, then
import that PBF using the narrower study extent. The initial pilot used
this preparation step:

```sh
osmium extract --strategy smart --bbox 80.35,7.474,80.379,7.501 \
  sri-lanka.osm.pbf -o kurunegala-pilot.osm.pbf
```

Record the parent extract's checksum, replication sequence, clipping extent
and command in the release provenance. The pilot source ID is
`kurunegala-osm-extract-pilot` and the source release is Geofabrik Sri Lanka
sequence 4688. [Osmium extract documentation](https://docs.osmcode.org/osmium/latest/osmium-extract.html)

The extract pipeline
reconstructs features before selecting the area so ways crossing the
extent retain their complete geometry. Original inputs are stored in SQLite
with the source checksum. Large originals increase disk and backup size.
Use clipped extracts for recurring district refreshes and check restore
capacity. The source ID pins the connector, extent and category rules.
Change it when changing those inputs. Use `list` to inspect versions and
`activate SOURCE_ID VERSION` to roll the active pointer back. Archived
versions and study evidence remain available. Changes are recorded by OSM
node, way or relation ID. A removed feature only means it was absent from
the next equivalent snapshot.

The built-in tag registry covers pharmacy, banking/ATMs, grocery,
food service, healthcare, education, vehicle, retail, office, transit and
roads/junctions. To add categories, provide a JSON mapping of category name
to tag pairs via `--tag-rules`, for example
`{"libraries":[["amenity","library"]]}`, and include that name in
`--categories`. OSM source geometries, IDs and original tags retain their
[OpenStreetMap credit and ODbL provenance](https://www.openstreetmap.org/copyright).

#### Controlled publisher layers

Use `controlled layer.geojson --metadata publisher.json --epsg 4326` for a
permitted publisher vector layer. Use unique feature IDs. A metadata file
must contain `source_id`, `publisher`, `kind`, `release`, `source_url`,
`source_at`, `retrieved_at`, `license`, `license_url`, `attribution`,
`bbox`, `resolution_m`, `coverage_note` and `reuse_confirmed: true`.
Use past timezone-aware ISO timestamps and an extent in EPSG:4326. The
connector accepts input CRS 4326, 3857, 32644 and 5235 and normalizes the
working geometry to EPSG:4326. Supported kinds are flood, landslide,
drainage, waterbody, land_use, industrial and infrastructure. Hazard,
land-use and industrial layers require polygons. Raster ingestion and
network travel times are outside this implementation.

#### Use geographic evidence in a study

Open **Data & sources → External geographic sources** for the snapshot
ledger, refresh history and publisher registry. In a study, choose
**External geographic evidence**, select a saved site or property and
dataset versions, and calculate a preview. It shows observed mapped
counts, road and transport distances, hazard intersections, source dates
and extent limitations. Shared road endpoints are geometry observations.
They do not establish traversable connections, traffic or travel time.
Hazard assessments remain **not assessed** pending site-level evidence,
including when no map features intersect. Census context requires an
attached, approved authoritative catchment at the same location and radius.

Review and attach a screen before it can appear in an assessment snapshot
or PDF. It remains contextual evidence. It does not pass gates, edit
manual observations or change commercial scoring. Re-run the assessment
and use the existing study sign-off to publish a report.

For Kurunegala, obtain a documented GIS release and written reuse terms
for site-scale hazard and planning layers. The public sources below
identify publishers and possible products. BranchGap uses them as an
acquisition registry rather than importing their visual maps.

- [DMC hazard profiles](https://www.dmc.gov.lk/hazard/hazard/Report.html)
- [NSDI data services](https://www.gisapps.nsdi.gov.lk/server/rest/services)
- [NBRO](https://nbro.gov.lk/)
- [UDA planning map](https://www.uda.gov.lk/myzoneuda.html)

Refresh is operator-triggered. The local deployment does not depend on a
scheduler. Test with `PYTHONPATH=.dependencies:. python3 -m unittest discover -s tests -v`.

### Using mapped observations in pharmacy assessment

A reviewed external screen for the same study candidate, coordinates,
industry and radius supplies competitor context in the assessment and PDF.
The legacy Point GeoJSON count remains a separate input. Counts from the
two pipelines are kept separate to avoid double counting.

Dated, independently corroborated pharmacy competition, road access and
pedestrian/transit observations can reference the reviewed screen in the
existing **Add evidence** dialog. Select the matching indicator, document
field findings and survey scope, enter a source and observation date, and
explain the rating. The versioned templates are
`pharmacy-competition-v1`, `pharmacy-road-access-v1` and
`pharmacy-transit-v1`. Use the shared anchors of 0 unacceptable,
25 major deficiencies, 50 mixed, 75 suitable with minor gaps and 100 fully
meets documented requirements. Define comparable indicator requirements
in the study rubric before applying those ratings. A mapped count or
distance alone does not generate a rating.

The source must match the indicator, cover the selected extent, and pass
the freshness checks. A reviewer must explicitly approve the indicator
observation. The score and PDF use the same snapshot, including the review
and version references. The 60% coverage minimum and hard constraints
continue to apply. A geographic observation supplies no automatic pass
for hazards, permissions, ownership or pharmacy operations.

### Clients, projects and data readiness

This increment adds private client records, a project register, project-to-study
links, and a read-only readiness view. See the [baseline audit](docs/BUSINESS_WORKFLOW_AUDIT.md)
for the existing, partial and missing capabilities before this increment.

1. Restart the server and sign in with the analyst key. Under **Clients**,
   choose **Add client**, enter the organisation and industry, and save.
   Use **Search** and **View client profile** to find the client. **Edit client**
   updates contact details and lead status. If you start from **Create New
   Client Project** with an empty client list, the app opens **Add client**.
   After saving, choose **Create Project for This Client** on the client card
   or profile to open the project form with that client selected.
2. Under **Projects**, choose **Create New Client Project**. Select the client,
   choose the industry, package and decision workflow, and enter the scope,
   deadline and project-specific requirements. For the Kurunegala pharmacy
   discovery scenario, choose Pharmacy, Location discovery and Find locations.
3. Create or open a compatible **Location Study**. Use **Edit requirements**
   for assessment inputs like the search centre, rent ceiling, transaction
   and minimum usable area. The project references the study rather than
   copying those requirements. Select a versioned **Assessment profile**
   if the study should use the new profile instead of legacy scoring.
4. Return to the project and choose **Link existing study**, then **Link study**.
   The same study cannot be assigned to another project. A project may
   link multiple compatible studies. **Change project status** advances
   the allowed intake and research steps.
5. Choose **Check evidence readiness** and expand a candidate to view
   qualified coverage, evidence states and next actions, blocking and
   unresolved constraints, and attached source dates, licences and extent.
   With no candidates, the view shows the next study action. A reviewed
   geographic screen is context and does not automatically qualify a factor.

Business records use the existing SQLite records ledger and authenticated
client/project endpoints. Private contacts are excluded from study snapshots,
shared source records and the general workspace payload. Readiness evaluates
the current study with the existing assessment engine and does not save a
run, mark evidence reviewed, or approve a report. No schema migration is
required. Project report delivery, billing, research tasks, and reusable
project evidence policies are later increments. Delivery statuses are
blocked until an approved report link and acknowledgement workflow exist.

### Research Tasks

Open **Projects**, select a project with a linked Location Study, and choose
**Check evidence readiness**. Under **Research Tasks**, click **Generate
Research Tasks**. The generator reads current factors and constraints and
groups gaps by candidate and type of work. Add candidates or run discovery
first when readiness has no candidate-level results. Critical tasks cover
unresolved or failed mandatory constraints. The default due date is the
agreed project delivery date, falling back to requested completion.

Use **Add task** for manual work. **Edit task** updates assignment, due date,
notes, and references. Filter by status, priority, or category. The summary
shows completed and outstanding work, due-soon and overdue tasks, critical
blockers, and submissions. A task is due soon within three days. Overdue
critical tasks call for a scope review or documented limitation, without
changing the agreed delivery date.

Record observations through the existing assessment evidence form. In a task,
select the linked **Location study** and **Candidate**, then choose the
**Saved evidence item**. Select **Submit for review** to move the task to
Submitted. Review the actual observation in the study. If the review creates
a new evidence revision, return the task to **In progress** if necessary and
link the new revision. **Complete task** records that the work is done.
Evidence status is shown separately and comes from the study. Task completion
does not qualify an observation or change scoring. A **Shared geographic source
version** references an existing snapshot without copying data or changing its
licence.

The additive `research_tasks` table and index are created transactionally on
the first task write. Project, study, and evidence IDs reference the existing
records ledger. The API validates candidate and project ownership. Repeating
generation retains the original tasks, including notes, assignments, and
statuses. A grouped task is one work item even if it documents several gaps.
Task data is private to the local analyst workspace. It does not publish or
promote observations into the shared geographic library.

Authenticated API routes under `/api/v1/projects/{project_id}/tasks`:

- `GET` lists tasks with optional status, priority, and category filters.
- `POST` creates a task.
- `POST /generate` generates tasks from current study readiness.
- `GET /evidence-options` lists saved study or candidate evidence IDs.
- `GET /{task_id}` reads a task and `PUT /{task_id}` edits it.
- `PUT /{task_id}/status` submits, completes, cancels, or changes task status.
