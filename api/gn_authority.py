"""Authoritative-source intake and auditable, analyst-gated GN reconciliation."""
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from urllib.parse import urlsplit

from api import gn_boundaries as boundaries, gn_matches as matches
from api.gn_catchment import area, operation, transformed, transforms

RULE = 'laea-gn-iou-v1'
MIN_IOU = 0.90
AMBIGUITY_GAP = 0.05


def migrate(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS gn_authoritative_datasets (
            version TEXT PRIMARY KEY REFERENCES gn_boundary_datasets(version),
            provisional_version TEXT NOT NULL REFERENCES gn_boundary_datasets(version),
            census_version TEXT NOT NULL REFERENCES gn_census_imports(import_version),
            release_reference TEXT NOT NULL, source_url TEXT NOT NULL, provenance TEXT NOT NULL,
            comparison_rule TEXT NOT NULL, minimum_iou REAL NOT NULL, ambiguity_gap REAL NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS gn_authoritative_queue (
            version TEXT NOT NULL REFERENCES gn_authoritative_datasets(version),
            boundary_id TEXT NOT NULL, proposal_revision INTEGER NOT NULL UNIQUE REFERENCES gn_census_matches(revision),
            comparison TEXT NOT NULL,
            PRIMARY KEY (version, boundary_id),
            FOREIGN KEY (version,boundary_id) REFERENCES gn_boundaries(version,boundary_id)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS gn_authoritative_reviews (
            revision INTEGER PRIMARY KEY REFERENCES gn_census_matches(revision),
            version TEXT NOT NULL, boundary_id TEXT NOT NULL, evidence_url TEXT NOT NULL,
            discrepancy_resolution TEXT,
            FOREIGN KEY (version,boundary_id) REFERENCES gn_authoritative_queue(version,boundary_id)
        )
    """)


def https_reference(value):
    parts = urlsplit(value)
    if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
            or any(c.isspace() or ord(c) < 32 for c in value)):
        raise ValueError('Supply an HTTPS source or evidence reference without credentials')


def overlap_rows(db, ogr, record, provisional_version, same_key, decisions):
    _, _, _, geometry, west, south, east, north, _ = record
    _, projection = transforms([(west + east) / 2, (south + north) / 2])
    official = transformed(ogr.CreateGeometryFromJson(geometry), projection)
    official_area = area(official)
    selected = {row['boundary_id']: row for row in db.execute("""
        SELECT * FROM gn_boundaries WHERE version=? AND west<=? AND east>=?
        AND south<=? AND north>=? LIMIT 251
    """, (provisional_version, east, west, north, south))}
    for identifier in same_key - selected.keys():
        selected[identifier] = db.execute(
            'SELECT * FROM gn_boundaries WHERE version=? AND boundary_id=?',
            (provisional_version, identifier)).fetchone()
    if len(selected) > 250:
        raise ValueError('More than 250 provisional polygons compete for one official boundary')
    comparisons = []
    for identifier, row in selected.items():
        other = transformed(ogr.CreateGeometryFromJson(row['geometry']), projection)
        other_area = area(other)
        overlap = min(area(operation(official, other, 'Intersection')), official_area, other_area)
        if not overlap and identifier not in same_key:
            continue
        decision = decisions.get(identifier)
        comparisons.append(dict(
            boundary_id=identifier, gn_name=row['gn_name'], ds_name=row['ds_name'],
            provisional_match_revision=decision['revision'] if decision else None,
            provisional_census_key=matches.census_key(decision) if decision else None,
            official_area_m2=official_area, provisional_area_m2=other_area, intersection_area_m2=overlap,
            official_coverage=overlap / official_area, provisional_coverage=overlap / other_area,
            iou=overlap / (official_area + other_area - overlap),
        ))
    return sorted(comparisons, key=lambda obj: (-obj['iou'], obj['boundary_id']))


def compare(db, ogr, record, provisional_version, key, same_key, decisions):
    items = overlap_rows(db, ogr, record, provisional_version, same_key, decisions)
    positive = [item for item in items if item['intersection_area_m2'] > 0]
    flags = []
    if not positive:
        flags.append('no_overlap')
    else:
        best = positive[0]
        if best['iou'] < MIN_IOU:
            flags.append('boundary_difference')
        if len(positive) > 1 and best['iou'] - positive[1]['iou'] <= AMBIGUITY_GAP:
            flags.append('ambiguous_overlap')
        linked = best['provisional_census_key']
        if (linked and all(linked) and linked != key) or (same_key and best['boundary_id'] not in same_key):
            flags.append('identity_conflict')
    if len(same_key) > 1:
        flags.append('multiple_provisional_links')
    return dict(flags=flags, provisional_polygons=items)


def import_authoritative(path, raw, *, filename, source, license, retrieved_at, source_url,
                         release_reference, provenance, census_version, provisional_version):
    https_reference(source_url)
    if any(not v.strip() for v in (source, license, release_reference, provenance)):
        raise ValueError('Publisher, licence, release reference and provenance are required')
    retrieved = datetime.fromisoformat(retrieved_at)
    if retrieved.tzinfo is None or retrieved > datetime.now(timezone.utc):
        raise ValueError('Retrieval time must be past and timezone-aware')
    records = boundaries.parse_boundaries(raw, authoritative=True)
    ogr = boundaries.geometry_library()
    with boundaries.database(path, write=True) as db:
        matches.require_versions(db, provisional_version, census_version)
        if matches.official_census_version(db, provisional_version) is not None:
            raise ValueError('Select a provisional boundary version for comparison')
        keys = {matches.census_key(row) for row in db.execute(
            'SELECT district_code,ds_code,gn_code FROM gn_census_population WHERE import_version=?',
            (census_version,))}
        keyed = [(record, matches.census_key(json.loads(record[-1]))) for record in records]
        for record, key in keyed:
            if key not in keys:
                raise ValueError(f'Boundary {record[0]}: census key {" / ".join(key)} is absent from {census_version}')
        metadata = boundaries.store_boundaries(
            db, raw, records, filename=filename, source=source, license=license,
            retrieved_at=retrieved_at, prefix='gn-authority-',
        )
        version = metadata['version']
        matches.migrate(db)
        migrate(db)
        db.execute('INSERT INTO gn_authoritative_datasets VALUES (?,?,?,?,?,?,?,?,?)',
                   (version, provisional_version, census_version, release_reference, source_url,
                    provenance, RULE, MIN_IOU, AMBIGUITY_GAP))
        decisions = matches.current(db, provisional_version, census_version)
        by_key = defaultdict(set)
        for identifier, decision in decisions.items():
            if decision['status'] in {'candidate', 'verified'}:
                by_key[matches.census_key(decision)].add(identifier)
        counts = Counter()
        for record, key in keyed:
            comparison = compare(db, ogr, record, provisional_version, key, by_key[key], decisions)
            proposal = matches.insert(db, (version, record[0], census_version, *key, 'candidate',
                                           'exact census composite key', source_url, None, None, None,
                                           None, '[]', boundaries.now()))
            db.execute('INSERT INTO gn_authoritative_queue VALUES (?,?,?,?)',
                       (version, record[0], proposal['revision'], json.dumps(comparison, allow_nan=False)))
            counts.update(comparison['flags'] or ['aligned'])
    return dict(metadata, census_version=census_version, provisional_version=provisional_version,
                comparison_counts=dict(counts))


def datasets(db):
    if not matches.exists(db, 'gn_authoritative_datasets'):
        return []
    return [dict(row) for row in db.execute("""
        SELECT a.*, b.filename, b.source, b.license, b.checksum, b.feature_count,
               b.retrieved_at, b.imported_at
        FROM gn_authoritative_datasets a JOIN gn_boundary_datasets b USING(version)
        ORDER BY b.imported_at DESC, a.version
    """)]


def queue(db, version, *, limit=None, offset=0):
    dataset = next((row for row in datasets(db) if row['version'] == version), None)
    if dataset is None:
        raise ValueError('Unknown authoritative boundary version')
    decisions = matches.current(db, version, dataset['census_version'])
    sql = """
        SELECT q.boundary_id,q.comparison,b.gn_name,b.ds_name
        FROM gn_authoritative_queue q JOIN gn_boundaries b USING(version,boundary_id)
        WHERE q.version=? ORDER BY q.boundary_id
    """
    args = (version,)
    if limit is not None:
        sql += ' LIMIT ? OFFSET ?'
        args += (limit, offset)
    items = []
    for row in db.execute(sql, args):
        decision = decisions[row['boundary_id']]
        items.append(dict(row, comparison=json.loads(row['comparison']), match=decision))
    report = dict(dataset=dataset, total=dataset['feature_count'],
                  status_counts=dict(Counter(m['status'] for m in decisions.values())), items=items)
    if limit is None:
        report['review_history'] = [dict(row) for row in db.execute("""
            SELECT r.*, m.status,m.reviewer,m.reviewed_at,m.evidence
            FROM gn_authoritative_reviews r JOIN gn_census_matches m USING(revision)
            WHERE r.version=? ORDER BY revision
        """, (version,))]
        report['census_without_official_boundary'] = [matches.census_key(row) for row in db.execute("""
            SELECT district_code,ds_code,gn_code FROM gn_census_population WHERE import_version=?
            EXCEPT SELECT district_code,ds_code,gn_code FROM gn_census_matches WHERE boundary_version=?
            ORDER BY 1,2,3
        """, (dataset['census_version'], version))]
    return report


def review(path, version, boundary_id, *, decision, expected_revision, reviewer, evidence,
           evidence_url, source_confirmed, discrepancy_resolution=None):
    https_reference(evidence_url)
    if decision not in {'verified', 'rejected'} or not reviewer.strip() or len(evidence.strip()) < 10:
        raise ValueError('A decision, analyst and retained supporting evidence are required')
    if decision == 'verified' and not source_confirmed:
        raise ValueError('Confirm the publisher, licence and selected census code mapping before approval')
    with boundaries.database(path, write=True) as db:
        census_version = matches.official_census_version(db, version)
        if census_version is None:
            raise ValueError('Unknown authoritative boundary version')
        row = db.execute('SELECT comparison FROM gn_authoritative_queue WHERE version=? AND boundary_id=?',
                         (version, boundary_id)).fetchone()
        if row is None:
            raise ValueError('Unknown reconciliation entry')
        prior = db.execute("""
            SELECT * FROM gn_census_matches WHERE boundary_version=? AND census_version=?
            AND boundary_id=? ORDER BY revision DESC LIMIT 1
        """, (version, census_version, boundary_id)).fetchone()
        if prior['revision'] != expected_revision:
            raise ValueError('Match was updated; reload the reconciliation queue')
        if decision == 'verified' and json.loads(row['comparison'])['flags'] and (
                not discrepancy_resolution or len(discrepancy_resolution.strip()) < 10):
            raise ValueError('Document how the flagged boundary differences were resolved')
        timestamp = boundaries.now()
        result = matches.insert(db, (version, boundary_id, census_version, *matches.census_key(prior),
                                     decision, 'authoritative reconciliation review', evidence_url,
                                     reviewer, timestamp, evidence, None, '[]', timestamp))
        db.execute('INSERT INTO gn_authoritative_reviews VALUES (?,?,?,?,?)',
                   (result['revision'], version, boundary_id, evidence_url, discrepancy_resolution))
    return result
