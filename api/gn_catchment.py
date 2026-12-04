"""Reproducible area-weighted GN census estimates."""
import json
import math
import uuid
from collections import Counter

from api.gn_boundaries import database, geometry_library, now
from api.gn_matches import census_key, current, exists, require_versions

METHOD = 'area-weighted population estimate'
VERSION = 'gn-area-weighted-v1'
RADII = {500, 1000, 3000}
LIMITATIONS = [
    'Area weighting assumes uniform population within each GN division. It does not measure the number of people within the radius.',
    'Boundary identity and overlaps can leave geographic coverage without verified population evidence.',
    'Missing census matches and geographic gaps are excluded without extrapolation.',
    'Census totals reflect the reference year and cannot establish current population, purchasing demand or sales.',
]


def migrate(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS population_catchment_runs (
            id TEXT PRIMARY KEY NOT NULL,
            boundary_version TEXT NOT NULL REFERENCES gn_boundary_datasets(version),
            census_version TEXT NOT NULL REFERENCES gn_census_imports(import_version),
            snapshot TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS population_evidence_reviews (
            id TEXT PRIMARY KEY NOT NULL, run_id TEXT NOT NULL REFERENCES population_catchment_runs(id),
            reviewer TEXT NOT NULL, evidence TEXT NOT NULL, reviewed_at TEXT NOT NULL
        )
    """)
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS population_reviews_unique_run ON population_evidence_reviews(run_id)')


def transforms(coordinates):
    from osgeo import osr

    lon, lat = coordinates
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    distance = osr.SpatialReference()
    distance.ImportFromProj4(f'+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m')
    area = osr.SpatialReference()
    area.ImportFromProj4(f'+proj=laea +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m')
    return (osr.CoordinateTransformation(distance, wgs),
            osr.CoordinateTransformation(wgs, area))


def transformed(geom, transform):
    projected = geom.Clone()
    if projected.Transform(transform) != 0 or not projected.IsValid():
        raise ValueError('Geometry could not be transformed for this catchment')
    return projected


def operation(left, right, method):
    result = getattr(left, method)(right)
    if result is None:
        raise ValueError('Polygon overlay failed')
    return result


def area(geometry):
    # A touching edge may produce a line or a mixed geometry collection.
    kind = geometry.GetGeometryName()
    if kind in {'POLYGON', 'MULTIPOLYGON'}:
        return geometry.GetArea()
    if kind == 'GEOMETRYCOLLECTION':
        return sum(area(part) for part in geometry)
    return 0.0


def eligible_key(match):
    return census_key(match) if match and match['status'] in {'candidate', 'verified'} else None


def calculate(path, boundary_version, census_version, target, radius, include_candidates=False):
    if radius not in RADII:
        raise ValueError('Radius must be 500, 1000 or 3000 metres')
    coordinates = target['coordinates']
    if not (len(coordinates) == 2 and all(math.isfinite(x) for x in coordinates)
            and 79 <= coordinates[0] <= 82.5 and 5.8 <= coordinates[1] <= 10):
        raise ValueError('Target coordinates must be within the BranchGap Sri Lanka workspace')
    ogr = geometry_library()
    from osgeo import gdal, osr
    to_wgs, to_area = transforms(coordinates)
    origin = ogr.Geometry(ogr.wkbPoint)
    origin.AddPoint_2D(0, 0)
    catchment_wgs = transformed(origin.Buffer(radius, 96), to_wgs)
    catchment = transformed(catchment_wgs, to_area)
    catchment_area = area(catchment)
    west, east, south, north = catchment_wgs.GetEnvelope()
    with database(path, write=True) as db:
        require_versions(db, boundary_version, census_version)
        migrate(db)
        boundaries = db.execute("""
            SELECT * FROM gn_boundaries WHERE version=?
            AND west<=? AND east>=? AND south<=? AND north>=? ORDER BY boundary_id
        """, (boundary_version, east, west, north, south)).fetchall()
        matches = current(db, boundary_version, census_version)
        census = {census_key(row): dict(row) for row in db.execute(
            'SELECT * FROM gn_census_population WHERE import_version=?', (census_version,))}
        verified_use = Counter(eligible_key(m) for m in matches.values() if m['status'] == 'verified')
        candidate_use = Counter(eligible_key(m) for m in matches.values() if m['status'] == 'candidate')
        covered = ogr.Geometry(ogr.wkbPolygon)
        overlap = ogr.Geometry(ogr.wkbPolygon)
        pieces = []
        for boundary in boundaries:
            geom = transformed(ogr.CreateGeometryFromJson(boundary['geometry']), to_area)
            piece = operation(catchment, geom, 'Intersection')
            if area(piece) <= 0:
                continue
            shared = operation(covered, piece, 'Intersection')
            if area(shared) > 0:
                overlap = operation(overlap, shared, 'Union')
            covered = operation(covered, piece, 'Union')
            pieces.append((boundary, area(geom), piece))
        records = []
        verified_area = candidate_area = 0.0
        confirmed = candidate = None
        for boundary, total_area, piece in pieces:
            identifier = boundary['boundary_id']
            match = matches.get(identifier)
            key = eligible_key(match)
            record = census.get(key)
            status = match['status'] if match else 'unmatched'
            exclusive = min(total_area, area(operation(piece, overlap, 'Difference')))
            contribution = None
            excluded_reason = None
            if not record:
                excluded_reason = 'Census link missing or unresolved'
            elif exclusive <= 0:
                excluded_reason = 'No non-overlapping intersection area'
            elif status == 'verified' and verified_use[key] == 1:
                contribution = record['total_population'] * exclusive / total_area
                verified_area += exclusive
                confirmed = (confirmed or 0) + contribution
            elif status == 'candidate' and not verified_use[key] and candidate_use[key] == 1:
                candidate_area += exclusive
                if include_candidates:
                    contribution = record['total_population'] * exclusive / total_area
                    candidate = (candidate or 0) + contribution
            else:
                excluded_reason = 'Multiple active polygons share this census key'
            records.append(dict(boundary_id=identifier, gn_name=boundary['gn_name'],
                                ds_name=boundary['ds_name'], match=match, census=record,
                                status=status, overlay=json.loads(piece.ExportToJson()),
                                gn_area_m2=total_area, intersection_area_m2=area(piece),
                                exclusive_area_m2=exclusive, population_contribution=contribution,
                                excluded_reason=excluded_reason))
        geographic_area = min(catchment_area, area(covered))
        verified_area = min(geographic_area, verified_area)
        # Millimetre-scale area tolerance absorbs floating-point overlay noise.
        complete = catchment_area - verified_area <= 0.001
        boundary_source = dict(db.execute("""
            SELECT version,filename,checksum,source,license,retrieved_at,imported_at,feature_count
            FROM gn_boundary_datasets WHERE version=?
        """, (boundary_version,)).fetchone())
        census_source = dict(db.execute('SELECT * FROM gn_census_imports WHERE import_version=?',
                                        (census_version,)).fetchone())
        result = dict(id=str(uuid.uuid4()), method=METHOD, calculation_version=VERSION,
                      calculated_at=now(), target=target, radius_m=radius, include_candidates=include_candidates,
                      boundary_version=boundary_version, census_version=census_version,
                      match_revision=max((m['revision'] for m in matches.values()), default=0),
                      boundary_source=boundary_source, census_source=census_source,
                      census_years=sorted({r['census_year'] for r in census.values()}),
                      census_publishers=sorted({r['source'] for r in census.values()}),
                      projection='Local WGS84 azimuthal equidistant buffer, Lambert azimuthal equal-area overlay',
                      libraries={'gdal':gdal.VersionInfo('RELEASE_NAME'),
                                 'proj':f'{osr.GetPROJVersionMajor()}.{osr.GetPROJVersionMinor()}.{osr.GetPROJVersionMicro()}',
                                 'geos':f'{ogr.GetGEOSVersionMajor()}.{ogr.GetGEOSVersionMinor()}.{ogr.GetGEOSVersionMicro()}'},
                      buffer_segments_per_quadrant=96, catchment_geometry=json.loads(catchment_wgs.ExportToJson()),
                      catchment_area_m2=catchment_area, geographic_area_m2=geographic_area,
                      verified_area_m2=verified_area, candidate_area_m2=candidate_area,
                      unresolved_area_m2=max(0, geographic_area - verified_area - candidate_area),
                      geographic_gap_m2=max(0, catchment_area - geographic_area), overlap_area_m2=area(overlap),
                      geographic_coverage=geographic_area / catchment_area,
                      evidence_coverage=verified_area / catchment_area,
                      complete=complete, verified_estimate=confirmed,
                      development_only_candidate_estimate=candidate, contributions=records,
                      limitations=LIMITATIONS)
        db.execute('INSERT INTO population_catchment_runs VALUES (?,?,?,?)',
                   (result['id'], boundary_version, census_version, json.dumps(result, allow_nan=False)))
    return result


def get_run(db, identifier):
    if exists(db, 'population_catchment_runs'):
        row = db.execute('SELECT snapshot FROM population_catchment_runs WHERE id=?', (identifier,)).fetchone()
        if row:
            review = db.execute('SELECT * FROM population_evidence_reviews WHERE run_id=?',
                                (identifier,)).fetchone()
            return dict(json.loads(row['snapshot']), approval=dict(review) if review else None)
    raise ValueError('Catchment calculation was not found')


def is_fresh(db, run):
    decisions = current(db, run['boundary_version'], run['census_version'])
    if 'match_revision' in run:
        return run['match_revision'] == max((m['revision'] for m in decisions.values()), default=0)
    for piece in run['contributions']:
        saved = piece['match']
        latest = decisions.get(piece['boundary_id'])
        if (saved or {}).get('revision') != (latest or {}).get('revision'):
            return False
    return True


def approve(path, identifier, reviewer, evidence):
    if not reviewer.strip() or not evidence.strip():
        raise ValueError('Reviewer and supporting evidence are required')
    with database(path, write=True) as db:
        run = get_run(db, identifier)
        if not is_fresh(db, run):
            raise ValueError('GN decisions have changed; recalculate before approval')
        if not run['approval']:
            db.execute('INSERT INTO population_evidence_reviews VALUES (?,?,?,?,?)',
                       (str(uuid.uuid4()), identifier, reviewer, evidence, now()))
        return get_run(db, identifier)
