# BranchGap system status

Snapshot checked against the project database and source on **19 November 2026**.

BranchGap is a local, single-analyst location-assessment system focused on Sri Lanka. It goes from evidence collection to study review and PDF export. Its geographic and inventory features support fieldwork. A location recommendation depends on evidence collected and reviewed for that site.

## Live workspace

| Component | Current status |
| --- | --- |
| Studies | 1 single-site pharmacy study awaiting review, with 2 saved analysis runs |
| Property inventory and reports | 0 saved properties and 0 exported report records |
| Census | `dcs-2024-v1`, 1,610 Kurunegala GN records, 30 DS divisions, 1,768,156 residents |
| Households | DCS 2024 provisional household totals for 1,610 composite GN keys in the repository |
| GN boundaries | `gn-boundaries-84e2c2fa27ce73c2`, 1,610 provisional polygons |
| GN links | 1,572 candidates, 5 ambiguous, 33 unmatched, 0 verified and 0 rejected |
| Authoritative GN reconciliation | Code and review workflow available. No authoritative release loaded in the live database |
| Population catchments | 3 saved runs, including 2 fixtures and 1 study-site run. No population evidence approvals |
| District verification | 22 sourced town reference points, configurable research zones and queue export |
| External GIS | `kurunegala-osm-extract-pilot`, active version `geo-822f1741165a457e035cd75f`, 305 mapped features. Source timestamp 18 November 2026, 21:21:02 UTC |
| Audit | 10 live events. Database integrity check passed and foreign-key check was clean |

Port **8000** is the project workspace, **8001** is the original demo workspace with the demo study/property/report rows removed, and **8002** is the isolated synthetic pharmacy workspace. All three responded HTTP 200 on the health endpoint when checked. These are separate databases. The 8001 database retains 19 audit events and the OSM pilot. The 8002 database contains the two-candidate training study and 15 unreviewed test observations. Example PDFs under `docs/demo/` are standalone files.

## Architecture

```mermaid
flowchart LR
  Sources["Census, GN polygons, OSM and field evidence"] --> Storage["SQLite versions, originals and analyst records"]
  UI["Browser UI and Leaflet map"] --> API["FastAPI /api/v1"]
  API --> Storage
  Storage --> Analysis["Discovery, GIS overlays and assessment"]
  Analysis --> Review["Saved run and analyst sign-off"]
  Review --> Reports["Archived PDF and input snapshot"]
```

- **Frontend.** Static HTML, CSS and JavaScript. Leaflet handles map layers, polygons, points and catchment previews. The separate assessment, population and geographic evidence scripts build on the existing study screens. Trusted online basemap tiles require internet access.
- **Backend.** Python 3.12.3, FastAPI 0.162.5, Uvicorn 0.54.0 and Pydantic 2.14.3 in this workspace. API requests validate inputs and require a local analyst key except for public application surfaces such as health.
- **Database.** SQLite 3.45.1 with foreign keys on the dedicated GIS connections. The generic `records` ledger stores JSON bodies for studies, listings, assessments, evidence, audit events and report metadata. Candidates and current review state are embedded in study records. Study and property links are managed by the application. Dedicated relational tables hold the GN, catchment and external GIS versions.
- **GIS.** GDAL/OGR 3.8.4, GEOS 3.12.1 and PROJ 9.4.0. Working geographic coordinates are EPSG:4326, stored longitude first. Simple POI coverage uses radial geodesic distances or polygon intersection. Population uses a local azimuthal equidistant buffer and a Lambert azimuthal equal-area overlay.
- **Reports and operations.** ReportLab 5.1.0 generates PDFs. Source checksums and study snapshots support reproducibility. The backup tool captures SQLite plus workspace raw files and archived reports and verifies the restore before use. The server listens on loopback. The launch key is regenerated at restart unless configured.

## Features and mechanisms

| Area | Mechanism and current boundary |
| --- | --- |
| Studies | Single known site, comparison of up to five candidates, or a discovery study. The study records industry, customer, search area, transaction, budget and space needs. |
| Property inventory | Analysts enter supplied listings. Dated confirmations record method, evidence and expiry. Inventory separates confirmed, unverified, expired and unavailable listings. Studies check location, price, area and constraints. Ownership and planning compliance require separate evidence. |
| Area discovery | Builds bounded search zones from mapped/imported sector anchors and stored property leads. The exploration rank prioritizes fieldwork. Final site suitability uses its own model. |
| Point imports | Validated Point GeoJSON has source and retrieval metadata, exact originals on disk and SHA-256 checksums. Nearby feature counts describe observed inputs with unknown completeness. |
| External geographic acquisition | Analyst-triggered CLI supports bounded Overpass, downloaded OSM XML/PBF and controlled publisher GeoJSON for points, lines or polygons. Versions retain originals, tags, licences and feature IDs. Equivalent scopes track added, changed and removed features. An active pointer can be rolled back while history is retained. |
| Geographic screening | A saved site and selected GIS versions produce a map, observed counts, geometric road and transit distances, and possible mapped hazard intersections. The analyst can attach the reviewed screen as context. This leaves suitability scores and hard constraints unchanged by itself. Road geometry does not establish travel time, traffic or access rights. |
| Versioned assessment | Eleven opt-in industry profiles define weighted indicators, required sources, freshness windows and applicable hard constraints. The legacy assessment remains available for existing studies. Revised weights produce a new documented profile version. |
| Qualification and scoring | Reviewed, dated, applicable evidence with a comparable rubric earns coverage. Weighted rating uses qualified factors only and requires at least 60% of configured weight. Failed mandatory constraints block positive recommendations and unresolved constraints prevent unconditional eligibility. Comparable candidates can be ranked and tested at ±20% factor weight. Reviewed pharmacy GIS context can support corroborated competition, road or transit evidence. Counts and distances alone earn no score. |
| Census and household records | Composite district/DS/GN keys connect source totals to the applicable GN. GN totals describe administrative units. A town or property catchment requires its own spatial estimate. |
| GN verification | Provisional polygon import, name-based proposals, and analyst review have separate records. Authoritative intake uses exact composite codes, declared publisher and licence evidence and a comparison against the provisional polygons. The review queue flags weak overlap, ambiguity and code conflict. Approval retains the supporting evidence. |
| Population catchments | 500 m, 1 km or 3 km area-weighted estimates separate polygon extent from verified-link coverage. Overlapping areas and duplicate assignments are handled conservatively. Uniform density is an approximation. The current live data has no approved population evidence and supplies no qualified population-based suitability score. |
| District priorities | Twenty-two A/B/C town reference points with sourced coordinates, configurable buffers or analyst polygons, optional evidence-led research zones, and deduplicated export queues. The verification priority score serves fieldwork and is separate from suitability. |
| Reports | Analysis saves its input snapshot and results. Analyst sign-off enables export. PDFs show provenance, coverage, limitations, blocking conditions and calculations. The archive retains earlier versions. New analysis is needed after changes to evidence or requirements. |

## Current evidence and deployment gaps

- The active OSM version covers the small Kurunegala pilot. District-wide competitor and accessibility coverage needs a documented extract or additional equivalent snapshots. Mapped observations need current field checks where they inform a recommendation.
- No verified authoritative GN polygon release or publisher-confirmed 2024 code mapping is loaded. Verification, census geography and commercial scoring remain separate.
- The live inventory is empty. A real customer study needs actual premises or an authorized listing, current terms, measured areas, field observations and applicable professional checks.
- Site-scale flood, landslide and planning availability depends on a suitable licensed publisher layer and field interpretation. The controlled vector workflow exists. Raster ingestion and live network travel-time routing are outside this implementation.
- Refresh is analyst-triggered. The deployment has a single local access key and separate workspace files. Multi-user roles, hosted production operations and scheduled refresh are not configured.

## Verification

The latest full regression run passed all 82 tests. JavaScript syntax checks
passed for all four first-party scripts during this status review.

## Where to inspect or run

- [Startup, backups and workflow commands](../README.md)
- [API overview](API.md)
- [Application entry point and persistence](../api/main.py)
- [Assessment registry](../api/assessment.py), [legacy scoring and comparison](../api/engine.py), and [area discovery](../api/discovery.py)
- [Geographic storage and screening](../api/geodata.py), [source connectors](../api/geodata_sources.py), and [acquisition CLI](../scripts/acquire_geodata.py)
- [Authoritative reconciliation](../api/gn_authority.py), [catchment analysis](../api/gn_catchment.py), and [district priority queues](../api/gn_priority.py)
- [Report generation](../api/reporting.py), [backup utility](../scripts/backup.py), and [synthetic pharmacy walkthrough](demo/pharmacy-test-walkthrough.md)
