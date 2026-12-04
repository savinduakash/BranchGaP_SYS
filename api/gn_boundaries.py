"""Versioned GN boundary storage, independent of the Point importer."""
import hashlib
import json
import math
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

MAX_BYTES = 3_500_000
CRS_NAMES = {'EPSG:4326', 'urn:ogc:def:crs:EPSG::4326', 'urn:ogc:def:crs:OGC:1.3:CRS84',
             'OGC:CRS84'}


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def database(path, *, write=False):
    with closing(sqlite3.connect(path, timeout=15)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield db


def migrate(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS gn_boundary_datasets (
            version TEXT PRIMARY KEY NOT NULL, checksum TEXT NOT NULL UNIQUE,
            filename TEXT NOT NULL, source TEXT NOT NULL, license TEXT NOT NULL,
            retrieved_at TEXT NOT NULL, imported_at TEXT NOT NULL,
            feature_count INTEGER NOT NULL, original BLOB NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS gn_boundaries (
            version TEXT NOT NULL REFERENCES gn_boundary_datasets(version),
            boundary_id TEXT NOT NULL, gn_name TEXT, ds_name TEXT,
            geometry TEXT NOT NULL, west REAL NOT NULL, south REAL NOT NULL,
            east REAL NOT NULL, north REAL NOT NULL, hint TEXT NOT NULL,
            PRIMARY KEY (version, boundary_id)
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS gn_boundary_extent
        ON gn_boundaries(version, west, east, south, north)
    """)


def geometry_library():
    try:
        from osgeo import ogr
    except ImportError as error:
        raise RuntimeError('GN polygons require the GDAL Python bindings with GEOS support') from error
    if not ogr.GetGEOSVersionMajor():
        raise RuntimeError('GN polygons require GDAL built with GEOS support')
    return ogr


def polygon_geometry(value, ogr):
    if not isinstance(value, dict) or value.get('type') not in {'Polygon', 'MultiPolygon'}:
        raise ValueError('expected Polygon or MultiPolygon geometry')
    coordinates = value.get('coordinates')
    polygons = [coordinates] if value['type'] == 'Polygon' else coordinates
    if not isinstance(polygons, list) or not polygons:
        raise ValueError('empty polygon geometry')
    vertices = 0
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            raise ValueError('polygon must have an exterior ring')
        for ring in polygon:
            if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError('rings must be closed with at least four positions')
            vertices += len(ring)
            if vertices > 20_000:
                raise ValueError('polygon exceeds 20,000 positions')
            for xy in ring:
                if (not isinstance(xy, list) or len(xy) != 2
                        or any(type(n) not in (int, float) for n in xy)
                        or not (-180 <= xy[0] <= 180 and -90 <= xy[1] <= 90)):
                    raise ValueError('expected finite longitude and latitude in EPSG:4326')
    geometry = ogr.CreateGeometryFromJson(json.dumps({'type': value['type'], 'coordinates': coordinates}))
    if geometry is None or not geometry.IsValid() or not math.isfinite(geometry.GetArea()) or geometry.GetArea() <= 0:
        raise ValueError('invalid polygon topology or zero area')
    return geometry


def text(value):
    return value.strip()[:300] if isinstance(value, str) else ''


def parse_boundaries(raw, *, authoritative=False):
    if len(raw) > MAX_BYTES:
        raise ValueError('GN boundary file exceeds 3.5 MB')
    try:
        geo = json.loads(raw.decode('utf-8-sig'))
    except (ValueError, RecursionError) as error:
        raise ValueError('malformed GeoJSON') from error
    if not isinstance(geo, dict) or geo.get('type') != 'FeatureCollection':
        raise ValueError('GN boundaries require a GeoJSON FeatureCollection')
    metadata = geo.get('metadata')
    if authoritative and isinstance(metadata, dict) and metadata.get('status') == 'PROVISIONAL_TEST_ONLY':
        raise ValueError('This source declares its boundaries provisional')
    crs = geo.get('crs')
    if crs is not None and (
        not isinstance(crs, dict) or crs.get('type') != 'name'
        or not isinstance(crs.get('properties'), dict)
        or crs['properties'].get('name') not in tuple(CRS_NAMES)
    ):
        raise ValueError('GN boundary coordinates must use EPSG:4326 longitude/latitude')
    features = geo.get('features')
    limit = int(os.environ.get('BRANCHGAP_MAX_GN_BOUNDARIES', '5000'))
    if not isinstance(features, list) or not 1 <= len(features) <= limit:
        raise ValueError(f'expected 1 to {limit} GN features')
    ogr = geometry_library()
    seen = set()
    keys = set()
    result = []
    for index, feature in enumerate(features, 1):
        if not isinstance(feature, dict) or feature.get('type') != 'Feature':
            raise ValueError(f'Feature {index}: expected a GeoJSON Feature')
        properties = feature.get('properties')
        if not isinstance(properties, dict):
            raise ValueError(f'Feature {index}: expected properties')
        identifier = feature.get('id', properties.get('shapeID'))
        if type(identifier) is int:
            identifier = str(identifier)
        if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 300:
            raise ValueError(f'Feature {index}: boundary identifier required')
        identifier = identifier.strip()
        if identifier in seen:
            raise ValueError(f'Feature {index}: duplicate boundary identifier {identifier}')
        seen.add(identifier)
        try:
            geom = polygon_geometry(feature.get('geometry'), ogr)
        except ValueError as error:
            raise ValueError(f'Feature {index}: {error}') from error
        west, east, south, north = geom.GetEnvelope()
        code_fields = ('district_code', 'ds_code', 'gn_code')
        if authoritative:
            key = tuple(properties.get(name) for name in code_fields)
            if any(not isinstance(code, str) or not re.fullmatch(r'[0-9]{1,32}', code) for code in key):
                raise ValueError(f'Feature {index}: district, DS and GN codes must be exact digit strings')
            if key in keys:
                raise ValueError(f'Feature {index}: duplicate census key {" / ".join(key)}')
            keys.add(key)
            if not (79 <= west <= east <= 82.5 and 5.8 <= south <= north <= 10):
                raise ValueError(f'Feature {index}: coordinates fall outside the Sri Lanka workspace')
            hint = dict(zip(code_fields, key))
        else:
            hint = {name: text(properties.get('candidate_' + name)) for name in code_fields}
        result.append((identifier, text(properties.get('gn_name') if authoritative else properties.get('shapeName') or properties.get('gn_name')),
                       text(properties.get('ds_name') if authoritative else properties.get('candidate_ds') or properties.get('ds_name')),
                       geom.ExportToJson(), west, south, east, north, json.dumps(hint)))
    return result


def store_boundaries(db, raw, records, *, filename, source, license, retrieved_at,
                     prefix='gn-boundaries-'):
    migrate(db)
    checksum = hashlib.sha256(raw).hexdigest()
    if db.execute('SELECT 1 FROM gn_boundary_datasets WHERE checksum=?', (checksum,)).fetchone():
        raise ValueError('This GN boundary file has already been imported')
    version = prefix + checksum[:16]
    metadata = dict(version=version, checksum=checksum,
                    filename=Path(filename.replace('\\', '/')).name,
                    source=source, license=license, retrieved_at=retrieved_at,
                    imported_at=now(), feature_count=len(records), crs='EPSG:4326',
                    verification='unreviewed')
    db.execute("""
        INSERT INTO gn_boundary_datasets
        (version, checksum, filename, source, license, retrieved_at, imported_at, feature_count, original)
        VALUES (:version, :checksum, :filename, :source, :license, :retrieved_at, :imported_at, :feature_count, :original)
    """, dict(metadata, original=raw))
    db.executemany('INSERT INTO gn_boundaries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                   ((version, *record) for record in records))
    return metadata


def import_boundaries(path, raw, *, filename, source, license, retrieved_at):
    records = parse_boundaries(raw)
    with database(path, write=True) as db:
        return store_boundaries(db, raw, records, filename=filename, source=source,
                                license=license, retrieved_at=retrieved_at)
