"""Append-only analyst decisions linking boundary and census versions."""
import json
import unicodedata
from collections import Counter, defaultdict

from api.gn_boundaries import database, now

ALIASES = {'kotavehera': 'kotawehera', 'weerambugedara': 'weerabugedara',
           'polpithigama': 'polpitigama'}
KEY = ('district_code', 'ds_code', 'gn_code')


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value).casefold() if c.isalnum())


def name_key(gn, ds):
    division = normalize(ds)
    return normalize(gn), ALIASES.get(division, division)


def census_key(row):
    return tuple(row[k] for k in KEY)


def migrate(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS gn_census_matches (
            revision INTEGER PRIMARY KEY, boundary_version TEXT NOT NULL,
            boundary_id TEXT NOT NULL, census_version TEXT NOT NULL
                REFERENCES gn_census_imports(import_version),
            district_code TEXT, ds_code TEXT, gn_code TEXT,
            status TEXT NOT NULL CHECK(status IN ('candidate','ambiguous','unmatched','rejected','verified')),
            method TEXT NOT NULL, source TEXT NOT NULL, reviewer TEXT, reviewed_at TEXT,
            evidence TEXT, exception_reason TEXT, alternatives TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            FOREIGN KEY(boundary_version,boundary_id) REFERENCES gn_boundaries(version,boundary_id),
            FOREIGN KEY(census_version,district_code,ds_code,gn_code)
                REFERENCES gn_census_population(import_version,district_code,ds_code,gn_code)
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS gn_match_latest
        ON gn_census_matches(boundary_version,census_version,boundary_id,revision DESC)
    """)


def exists(db, table):
    return bool(db.execute('SELECT 1 FROM sqlite_master WHERE type=? AND name=?', ('table', table)).fetchone())


def official_census_version(db, boundary_version):
    if exists(db, 'gn_authoritative_datasets'):
        row = db.execute('SELECT census_version FROM gn_authoritative_datasets WHERE version=?',
                         (boundary_version,)).fetchone()
        if row:
            return row['census_version']
    return None


def require_versions(db, boundary_version, census_version):
    for table, column, version in [
        ('gn_boundary_datasets', 'version', boundary_version),
        ('gn_census_imports', 'import_version', census_version),
    ]:
        if not exists(db, table) or not db.execute(
                f'SELECT 1 FROM {table} WHERE {column}=?', (version,)).fetchone():
            raise ValueError(f'Unknown dataset version {version}')
    pinned = official_census_version(db, boundary_version)
    if pinned is not None and pinned != census_version:
        raise ValueError('This authoritative boundary version is pinned to a different census version')


def current(db, boundary_version, census_version):
    if not exists(db, 'gn_census_matches'):
        return {}
    return {r['boundary_id']: dict(r) for r in db.execute("""
        SELECT * FROM gn_census_matches WHERE revision IN (
            SELECT max(revision) FROM gn_census_matches
            WHERE boundary_version=? AND census_version=? GROUP BY boundary_id
        )
    """, (boundary_version, census_version))}


def insert(db, values):
    cursor = db.execute("""
        INSERT INTO gn_census_matches (
            boundary_version,boundary_id,census_version,district_code,ds_code,gn_code,
            status,method,source,reviewer,reviewed_at,evidence,exception_reason,alternatives,recorded_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, values)
    return dict(db.execute('SELECT * FROM gn_census_matches WHERE revision=?',
                           (cursor.lastrowid,)).fetchone())


def propose(path, boundary_version, census_version):
    with database(path, write=True) as db:
        require_versions(db, boundary_version, census_version)
        migrate(db)
        existing = current(db, boundary_version, census_version)
        census = db.execute('SELECT * FROM gn_census_population WHERE import_version=?',
                            (census_version,)).fetchall()
        names = defaultdict(list)
        for row in census:
            names[name_key(row['gn_name'], row['ds_name'])].append(census_key(row))
        count = Counter()
        for row in db.execute('SELECT * FROM gn_boundaries WHERE version=?', (boundary_version,)):
            identifier = row['boundary_id']
            if identifier in existing:
                count[existing[identifier]['status']] += 1
                continue
            name = name_key(row['gn_name'], row['ds_name'])
            options = names.get(name, []) if all(name) else []
            hint = census_key(json.loads(row['hint']))
            if len(options) == 1 and (not all(hint) or hint == options[0]):
                status, key = 'candidate', options[0]
            else:
                status, key = ('ambiguous' if options else 'unmatched'), (None,) * 3
            insert(db, (boundary_version, identifier, census_version, *key, status,
                        'normalized GN and DS names with aliases', 'Boundary labels and census register',
                        None, None, None, None, json.dumps(options), now()))
            count[status] += 1
    return dict(count)


def review(path, boundary_version, census_version, boundary_id, *, status, key,
           reviewer, source, evidence, exception_reason=None, expected_revision=None):
    if status not in {'verified', 'candidate', 'rejected', 'unmatched', 'ambiguous'}:
        raise ValueError('Unsupported review status')
    if not all(isinstance(x, str) and x.strip() for x in (reviewer, source, evidence)):
        raise ValueError('Reviewer, source and supporting evidence are required')
    if key is not None and (len(key) != 3 or not all(key)):
        raise ValueError('A complete census key is required')
    if status in {'verified', 'candidate'} and not key:
        raise ValueError('A complete census key is required')
    with database(path, write=True) as db:
        require_versions(db, boundary_version, census_version)
        migrate(db)
        if not db.execute('SELECT 1 FROM gn_boundaries WHERE version=? AND boundary_id=?',
                          (boundary_version, boundary_id)).fetchone():
            raise ValueError('Unknown boundary identifier')
        if official_census_version(db, boundary_version) is not None:
            raise ValueError('Use the authoritative reconciliation queue to review this boundary')
        matches = current(db, boundary_version, census_version)
        previous = matches.get(boundary_id)
        if expected_revision is not None and (previous or {}).get('revision', 0) != expected_revision:
            raise ValueError('Match was updated; reload the review before saving')
        if key and not db.execute("""
            SELECT 1 FROM gn_census_population WHERE import_version=?
            AND district_code=? AND ds_code=? AND gn_code=?
        """, (census_version, *key)).fetchone():
            raise ValueError('Census record was not found')
        if status == 'verified' and any(
            other != boundary_id and match['status'] == 'verified' and census_key(match) == key
            for other, match in matches.items()
        ) and not (exception_reason and exception_reason.strip()):
            raise ValueError('This census record already has a verified polygon; a reviewed exception is required')
        timestamp = now()
        return insert(db, (boundary_version, boundary_id, census_version, *(key or (None,) * 3),
                           status, 'authoritative code review' if status == 'verified' else 'analyst review', source, reviewer, timestamp, evidence,
                           exception_reason, previous['alternatives'] if previous else '[]', timestamp))
