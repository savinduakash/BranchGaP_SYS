# Verification — 13 November 2026 (Asia/Colombo)

- Python API, scoring, spatial, import, report, property, discovery and recovery checks: **39 tests passed**.
- JavaScript syntax: `node --check app/app.js` passed.
- Python source compilation: API, scripts and tests passed.
- Real Google Chrome smoke workflow passed with an isolated synthetic workspace and temporary browser profile: login; study and site entry; Leaflet map/geometry rendering; analysis; evidence; review/sign-off; PDF; report archive; property and availability entry; file import; curated discovery polygon; sparse-evidence abstention; mobile width; and workspace lock.
- Desktop, study, discovery and mobile screenshots are in `docs/screenshots/`.
- SQLite backup/restore checked database contents, private report bytes, source files, checksums, path traversal rejection and existing-destination refusal.
- No actual commercial listings or POI datasets were seeded. Browser/automated fixtures are explicitly synthetic and kept in temporary storage.
- Browser test servers and temporary Chrome processes were stopped after checks.

## Verification limits

Online basemap tiles were unavailable on this network; coordinate layers, polygons and backend spatial calculations were verified independently. No external census/hazard data, owner/agent confirmation, regulator approval, commercial viability, production deployment, cross-tenant access, or enterprise availability was verified. The local-key installation does not implement multiple organizations.

A deprecation warning from the locked Starlette test client notes a future change to its HTTP testing adapter; the current locked test suite passes.

## Basemap access fix

Replaced the restrictive same-origin referrer policy with strict-origin-when-cross-origin and explicitly configured Leaflet tile requests to match. The Chrome check verified the outgoing Referer contains the actual local page origin. Automated tile requests are intercepted before reaching OpenStreetMap; simulated access denial verifies failed-layer removal, an accessible status message, and continued candidate/analysis operation. Live provider unblocking is not asserted.

## Automatic discovery delivery

The expanded suite checks automatic grid generation without candidate input, empty/competitor-only abstention, search radius, sector-specific anchors, duplicate anchor roles, bounded grid size, property transaction/area/budget/availability filters, unknown-town handling, reusable manual locations, authorization/validation, source snapshots, retained manual observations, review invalidation, changed-scope regeneration and generated-area PDF export. Real Chrome exercised the new Add data location form and automatic zone generation on new study creation, followed by an explicit discovery refresh. Tests used only isolated synthetic fixtures; no real workspace data was seeded or changed.

This feature searches saved datasets and authorized inventory. It does not acquire live web listings, geocode arbitrary towns or download demographic/hazard datasets. Suggested zones remain exploration leads until qualified evidence supports a recommendation.
