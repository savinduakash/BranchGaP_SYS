# Client-driven workflow baseline

Inspected before the business workflow increment on 19 November 2026.

| Capability | Baseline | Finding |
| --- | --- | --- |
| Browser workspace and access control | EXISTING | Static HTML/JavaScript navigation, local access key, failed-auth throttling, loopback binding and authenticated APIs. Single analyst access model. |
| Property inventory | EXISTING | Authorized leads, availability checks and expiry, study shortlist and eligibility review. |
| Location studies | EXISTING | Known site, comparison and discovery. Customer label is free text. Study requirements, runs and sign-off are already persisted. |
| Source and GIS evidence | EXISTING | Point imports, external versioned geographic acquisition, reviewed context, source dates and provenance. |
| Population Intelligence | EXISTING | Census and household inputs, provisional polygons, authoritative reconciliation, catchments and district verification priorities. |
| Scoring and constraints | EXISTING | Legacy and versioned industry profiles, dated evidence, geospatial corroboration safeguards, hard constraints and 60% qualified weight requirement. |
| Client records and lead status | MISSING | Study labels lack stable client IDs, contacts and lead lifecycle. |
| Projects and study associations | MISSING | No commercial project record or project-to-study relationship. |
| Customer requirements intake | PARTIAL | Study owns spatial, budget, transaction and area inputs. Commercial scope and request context have no dedicated entry point. |
| Project data-readiness summary | PARTIAL | Assessment diagnostics exist by candidate. No project-level readiness view across linked studies. |
| Research and verification tasks | MISSING | Evidence gaps are visible. No task lifecycle or deduplicated task generation. |
| Evidence collection policy | PARTIAL | Study observations and source metadata exist. Project evidence classification and reuse approvals are absent. |
| Reports and delivery | PARTIAL | Reviewed study PDF export and versioned report archive exist. Project delivery, acknowledgement and feedback are absent. |
| Billing and payment | MISSING | No payment ledger or billing workflow. |
| Shared intelligence | PARTIAL | Reusable GIS sources are versioned. Project evidence reuse permissions and promotion are absent. |
| Backup and recovery | EXISTING | Consistent SQLite backup with raw files, reports and restore checks. |

Storage uses the SQLite JSON records ledger for studies and related business
objects, with separate relational tables for geographic and census workflows.
The live database contained one unrelated study and no client/project ledger
records. No data migration is required for new record kinds. The baseline
database and its raw files and reports were restore-tested before code changes.
