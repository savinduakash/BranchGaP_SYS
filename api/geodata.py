"""Immutable external geographic snapshots and reproducible catchment screening."""
import hashlib
import json
import math
import re
from collections import Counter
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

from api.gn_boundaries import database, geometry_library, now
from api.gn_catchment import transforms, transformed

OSM_LICENSE = 'ODbL 1.0'
OSM_ATTRIBUTION = '© OpenStreetMap contributors'
OSM_URL = 'https://www.openstreetmap.org/copyright'
TAGS = {
    'pharmacy': [('amenity','pharmacy')],
    'bank': [('amenity','bank'),('amenity','atm')],
    'grocery': [('shop','supermarket'),('shop','grocery'),('shop','convenience')],
    'cafe': [('amenity','restaurant'),('amenity','cafe'),('amenity','fast_food')],
    'healthcare': [('amenity','hospital'),('amenity','clinic'),('healthcare','clinic'),('healthcare','hospital')],
    'education': [('amenity','school'),('amenity','university'),('amenity','college')],
    'vehicle': [('amenity','fuel'),('shop','car_repair'),('shop','tyres'),('amenity','car_wash')],
    'retail': [('shop','mall'),('shop','department_store'),('shop','clothes'),('shop','hardware'),('shop','general')],
    'office': [('office','*'),('amenity','townhall'),('amenity','post_office'),('amenity','courthouse')],
    'transit': [('highway','bus_stop'),('amenity','bus_station'),('railway','station'),('railway','halt')],
    'roads': [('highway','*'),('junction','*')],
}
CONTROLLED = {'flood','landslide','drainage','waterbody','land_use','industrial','infrastructure'}
HAZARDS = {'flood','landslide'}
ROAD_CLASSES = {'motorway','trunk','primary','secondary','tertiary','unclassified','residential',
                'living_street','service','road','track'}
LIMIT_BYTES = 180_000_000
MAX_FEATURES = 300_000
SOURCE_KEY = re.compile(r'[a-z0-9][a-z0-9._-]{0,79}\Z')
GEOMETRIES = {'Point','MultiPoint','LineString','MultiLineString','Polygon','MultiPolygon'}


def validate_bbox(value):
    if (not isinstance(value, (list,tuple)) or len(value)!=4
        or any(type(v) not in (float,int) or not math.isfinite(v) for v in value)):
        raise ValueError('Extent must be [west, south, east, north]')
    w,s,e,n = value
    if not (79 <= w < e <= 82.5 and 5.8 <= s < n <= 10):
        raise ValueError('Extent must be within the Sri Lanka workspace')
    return tuple(value)


def validate_time(value, today=None):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed > (today or datetime.now(timezone.utc)):
        raise ValueError('Supply a published past date and time with time zone')
    return parsed


def metadata_valid(info):
    if not SOURCE_KEY.fullmatch(info['source_id']):
        raise ValueError('Invalid source identifier')
    for key in ('publisher','license','release','attribution'):
        value = info.get(key)
        if not isinstance(value,str) or not value.strip() or len(value)>1000 or value.lower().strip() in {'unknown','n/a','unspecified'}:
            raise ValueError(f'Supply documented {key}')
    for key in ('source_url','license_url'):
        parts = urlsplit(info.get(key,''))
        if parts.scheme!='https' or not parts.hostname or parts.username is not None:
            raise ValueError(f'Supply an HTTPS {key}')
    validate_bbox(info['bbox'])
    source_date = validate_time(info['source_at'])
    retrieved = validate_time(info['retrieved_at'])
    if source_date > retrieved:
        raise ValueError('Source date follows retrieval')
    if info['kind'] not in CONTROLLED | {'osm'}:
        raise ValueError('Unsupported dataset kind')
    if info['kind'] != 'osm':
        resolution = info.get('resolution_m')
        if type(resolution) not in (int,float) or not math.isfinite(resolution) or resolution<=0:
            raise ValueError('Document the publisher stated horizontal resolution in metres')
        if (not isinstance(info.get('coverage_note'),str) or len(info['coverage_note'].strip())<10
                or info.get('reuse_confirmed') is not True):
            raise ValueError('Confirm documented reuse permission and geographic coverage')


def positions(geometry):
    def walk(value):
        if not isinstance(value,list) or not value:
            raise ValueError('Empty or malformed geometry coordinates')
        if type(value[0]) in (int,float):
            if len(value)!=2 or any(type(n) not in (int,float) or not math.isfinite(n) for n in value):
                raise ValueError('Expected finite two-dimensional positions')
            yield value
        else:
            for part in value:
                yield from walk(part)
    yield from walk(geometry['coordinates'])


def geometry_record(geometry, ogr, source_epsg=4326):
    if not isinstance(geometry,dict) or geometry.get('type') not in GEOMETRIES or 'coordinates' not in geometry:
        raise ValueError('Unsupported or malformed geometry')
    if sum(1 for _ in positions(geometry)) > 100_000:
        raise ValueError('Geometry exceeds the vertex limit')
    if geometry['type'] in {'Polygon','MultiPolygon'}:
        polygons = [geometry['coordinates']] if geometry['type']=='Polygon' else geometry['coordinates']
        if any(len(r)<4 or r[0]!=r[-1] for polygon in polygons for r in polygon):
            raise ValueError('Polygon rings must be explicitly closed')
    geom = ogr.CreateGeometryFromJson(json.dumps(geometry, allow_nan=False))
    if geom is None or geom.IsEmpty() or not geom.IsValid():
        raise ValueError('Invalid geometry topology')
    if source_epsg != 4326:
        from osgeo import osr
        if source_epsg not in (3857,32644,5235):
            raise ValueError('Unsupported CRS; supply EPSG:4326, 3857, 32644 or 5235')
        source = osr.SpatialReference()
        target = osr.SpatialReference()
        if source.ImportFromEPSG(source_epsg) or target.ImportFromEPSG(4326):
            raise ValueError('CRS is unavailable')
        for reference in (source,target):
            reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        geom = transformed(geom,osr.CoordinateTransformation(source,target))
    elif any(not (-180<=x<=180 and -90<=y<=90) for x,y in positions(geometry)):
        raise ValueError('Invalid longitude or latitude')
    geom = geom.ExportToJson()
    value = json.loads(geom)
    if any(not (-180<=x<=180 and -90<=y<=90) for x,y in positions(value)):
        raise ValueError('Transformed coordinates are outside longitude/latitude bounds')
    return value


def candidate_complements(industry):
    from api.discovery import ANCHOR_WEIGHTS, EXTENDED_WEIGHTS
    aliases = {'clinic':'healthcare','hospital':'healthcare','school':'education','market':'grocery',
               'office':'office','transit':'transit','supplier':'retail'}
    weights = ANCHOR_WEIGHTS.get(industry,EXTENDED_WEIGHTS.get(industry,{}))
    return {aliases[key] for key in weights if key in aliases} - {industry}


def feature(identifier, geometry, tags, categories, ogr, epsg=4326):
    if not isinstance(identifier,str) or not identifier.strip() or len(identifier)>300 or not isinstance(tags,dict):
        raise ValueError('Stable feature ID and object properties required')
    if not all(isinstance(key,str) for key in tags) or len(json.dumps(tags, allow_nan=False))>50_000:
        raise ValueError('Feature properties exceed limits')
    shape = geometry_record(geometry,ogr,epsg)
    xs,ys = zip(*positions(shape))
    return dict(id=identifier, geometry=shape, tags=tags, categories=sorted(set(categories)),
                bbox=[min(xs),min(ys),max(xs),max(ys)])


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS geo_sources (
        source_id TEXT PRIMARY KEY, scope TEXT NOT NULL, active_version TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS geo_versions (
        id TEXT PRIMARY KEY, source_id TEXT REFERENCES geo_sources(source_id), metadata TEXT NOT NULL,
        sha256 TEXT NOT NULL, original BLOB NOT NULL, change_summary TEXT NOT NULL,
        created_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS geo_features (
        version TEXT REFERENCES geo_versions(id), id TEXT, payload TEXT NOT NULL, hash TEXT NOT NULL,
        west REAL,south REAL,east REAL,north REAL,PRIMARY KEY(version,id))""")
    db.execute('CREATE INDEX IF NOT EXISTS geo_extent ON geo_features(version,west,east,south,north)')
    db.execute("""CREATE TABLE IF NOT EXISTS geo_refresh_log (
        id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, status TEXT NOT NULL,
        detail TEXT NOT NULL, at TEXT NOT NULL)""")


def has_tables(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='geo_versions'").fetchone() is not None


def log(db, source, status, detail):
    db.execute('INSERT INTO geo_refresh_log (source_id,status,detail,at) VALUES (?,?,?,?)',
               (source,status,detail[:500],now()))


def import_snapshot(path, source_file, features, metadata):
    metadata_valid(metadata)
    raw_size = source_file.stat().st_size
    if not 0 < raw_size <= LIMIT_BYTES:
        raise ValueError('Source file is empty or exceeds 180 MB')
    with source_file.open('rb') as stream:
        digest = hashlib.file_digest(stream,'sha256').hexdigest()
    source = metadata['source_id']
    scope = json.dumps({k:metadata.get(k) for k in ('kind','bbox','categories','tag_rules','crop','connector','source_url')},sort_keys=True)
    with database(path, write=True) as db:
        migrate(db)
        current = db.execute('SELECT * FROM geo_sources WHERE source_id=?',(source,)).fetchone()
        if current and current['scope']!=scope:
            raise ValueError('Source identifier is already used for another geographic scope or connector')
        previous = current['active_version'] if current else None
        # A repeat response only refreshes the audit log. Previously rolled-back versions stay archived.
        prior = db.execute('SELECT sha256,metadata FROM geo_versions WHERE id=?',(previous,)).fetchone()
        if prior and prior['sha256']==digest and json.loads(prior['metadata'])['release']==metadata['release']:
            log(db,source,'unchanged',previous)
            return dict(version=previous,unchanged=True)
        version = 'geo-' + hashlib.sha256((source+now()+digest).encode()).hexdigest()[:24]
        if not current:
            db.execute('INSERT INTO geo_sources VALUES (?,?,NULL)',(source,scope))
        rowid = db.execute('INSERT INTO geo_versions VALUES (?,?,?,?,zeroblob(?),?,?)',
                           (version,source,json.dumps(metadata,allow_nan=False),digest,raw_size,'{}',now())).lastrowid
        incoming = {}
        for record in features:
            identifier = record['id']
            data = json.dumps(record,sort_keys=True,allow_nan=False)
            signature = hashlib.sha256(data.encode()).hexdigest()
            if identifier in incoming:
                if incoming[identifier]!=signature:
                    raise ValueError(f'Conflicting duplicate source identity {identifier}')
                continue
            if len(incoming)>=MAX_FEATURES:
                raise ValueError('Too many features; choose a smaller regional extract')
            incoming[identifier] = signature
            db.execute('INSERT INTO geo_features VALUES (?,?,?,?,?,?,?,?)',
                       (version,identifier,data,signature,*record['bbox']))
        if not incoming:
            raise ValueError('No usable features found; keeping the active snapshot')
        old = dict(db.execute('SELECT id,hash FROM geo_features WHERE version=?',(previous,)))
        changed = sorted(k for k in old.keys() & incoming.keys() if old[k]!=incoming[k])
        changes = dict(added=sorted(incoming.keys()-old.keys()),changed=changed,
                       removed=sorted(old.keys()-incoming.keys()),previous=previous)
        with source_file.open('rb') as stream, db.blobopen('geo_versions','original',rowid) as blob:
            persisted = hashlib.sha256()
            for chunk in iter(lambda:stream.read(1_048_576),b''):
                blob.write(chunk)
                persisted.update(chunk)
            if persisted.hexdigest()!=digest:
                raise ValueError('Source file changed during import')
        db.execute('UPDATE geo_versions SET change_summary=? WHERE id=?',(json.dumps(changes),version))
        db.execute('UPDATE geo_sources SET active_version=? WHERE source_id=?',(version,source))
        log(db,source,'imported',version)
        return dict(version=version,count=len(incoming),changes={k:len(changes[k]) for k in ('added','changed','removed')})


def activate(path, source, version):
    with database(path,write=True) as db:
        if not has_tables(db) or not db.execute('SELECT 1 FROM geo_versions WHERE source_id=? AND id=?',(source,version)).fetchone():
            raise ValueError('Unknown version for this source')
        db.execute('UPDATE geo_sources SET active_version=? WHERE source_id=?',(version,source))
        log(db,source,'activated',version)


def versions(db):
    if not has_tables(db):
        return []
    return [dict(version=r['id'],active=r['id']==r['active_version'],checksum=r['sha256'],
                 **json.loads(r['metadata'])) for r in db.execute("""
        SELECT v.id,v.metadata,v.sha256,s.active_version FROM geo_versions v JOIN geo_sources s USING(source_id)
        ORDER BY v.created_at DESC
    """)]


def screen(path, coordinates, radius, selected, industry, *, at=None):
    if type(radius) is not int or not 100<=radius<=5000:
        raise ValueError('Catchment radius must be 100–5,000 m')
    if (not isinstance(coordinates,list) or len(coordinates)!=2
        or any(type(v) not in (int,float) or not math.isfinite(v) for v in coordinates)
        or not (79<=coordinates[0]<=82.5 and 5.8<=coordinates[1]<=10)):
        raise ValueError('Use Sri Lanka [longitude, latitude] coordinates')
    ogr = geometry_library()
    to_wgs, to_area = transforms(coordinates)
    # Use the local metric projection shared with census overlays for geometry distance.
    to_metric = to_area
    origin = ogr.Geometry(ogr.wkbPoint)
    origin.AddPoint_2D(0,0)
    ring = transformed(origin.Buffer(radius,96),to_wgs)
    west,east,south,north = ring.GetEnvelope()
    evidence, items = [], {}
    at = at or datetime.now(timezone.utc)
    assessed_hazards = {}
    with database(path) as db:
        lookup = {item['version']:item for item in versions(db)}
        if set(selected)-lookup.keys():
            raise ValueError('Unknown geographic dataset version')
        if len({lookup[key]['source_id'] for key in selected}) != len(selected):
            raise ValueError('Choose one version per source')
        for key in selected:
            source = lookup[key]
            w,s,e,n = source['bbox']
            covered = w<=west and s<=south and e>=east and n>=north
            stale = (at-datetime.fromisoformat(source['source_at'])).days > (90 if source['kind']=='osm' else 365)
            hits = 0
            for row in db.execute("""SELECT payload FROM geo_features WHERE version=? AND west<=? AND east>=?
                AND south<=? AND north>=?""",(key,east,west,north,south)):
                record = json.loads(row[0])
                shape = transformed(ogr.CreateGeometryFromJson(json.dumps(record['geometry'])),to_metric)
                distance = shape.Distance(origin)
                if distance<0 or distance>radius:
                    continue
                hits += 1
                record['distance_m'] = round(distance,2)
                record['version'] = key
                identity = ('osm' if source['kind']=='osm' else source['source_id'],record['id'])
                if identity in items:
                    retained = items[identity]
                    if record['geometry']!=retained['geometry'] or record['tags']!=retained['tags']:
                        retained['source_conflict'] = True
                    retained['versions'].append(key)
                    continue
                record['versions'] = [key]
                items[identity] = record
            evidence.append(dict(source, extent_contains_catchment=covered, stale=stale, mapped_hits=hits))
            if source['kind'] in HAZARDS:
                assessed_hazards.setdefault(source['kind'],[]).append(dict(version=key,
                    status='not assessed', mapped_features=hits, mapped_intersection=bool(hits),
                    extent_contains_catchment=covered, stale=stale, resolution_m=source['resolution_m'],
                    verification='Check resolution, model date, coverage and site conditions with the publisher'))
    categories = Counter(category for record in items.values() for category in record['categories'])
    roads = [r for r in items.values() if 'roads' in r['categories'] and r['geometry']['type'] in ('LineString','MultiLineString')]
    road_distances = [r['distance_m'] for r in roads
                      if r['tags'].get('highway','').removesuffix('_link') in ROAD_CLASSES]
    transit = [r for r in items.values() if 'transit' in r['categories']]
    endpoint_counts = Counter()
    for row in roads:
        geometry = row['geometry']
        lines = geometry['coordinates'] if geometry['type']=='MultiLineString' else [geometry['coordinates']]
        for line in lines:
            endpoint_counts.update((tuple(xy),row['tags'].get('layer','0'),row['tags'].get('bridge',''),row['tags'].get('tunnel',''))
                                   for xy in {tuple(line[0]),tuple(line[-1])})
    preview = []
    for record in sorted(items.values(),key=lambda r:(r['distance_m'],r['id']))[:250]:
        shape = record['geometry']
        if sum(1 for _ in positions(shape))>1500:
            simplified = ogr.CreateGeometryFromJson(json.dumps(shape)).SimplifyPreserveTopology(0.00002)
            shape = json.loads(simplified.ExportToJson()) if simplified and not simplified.IsEmpty() else None
            if shape and sum(1 for _ in positions(shape))>1500:
                shape = None
        preview.append(dict(record,geometry=shape,tags={k:v for k,v in record['tags'].items()
                            if k in {'name','highway','railway','amenity','shop','surface','lanes','maxspeed',
                                     'access','oneway','bridge','tunnel','layer','junction'}}))
    return dict(method='external-geographic-screen-v1', generated_at=at.isoformat(), coordinates=coordinates,
                radius_m=radius, industry=industry, geometry=json.loads(ring.ExportToJson()),
                observed_counts=dict(categories), competitor_count=categories.get(industry) if industry else None,
                complementary_categories={k:v for k,v in categories.items() if k in candidate_complements(industry)},
                roads=dict(nearest_m=min(road_distances,default=None),
                           classes=dict(Counter(r['tags'].get('highway','unspecified') for r in roads)),
                           shared_geometry_endpoints=sum(v>1 for v in endpoint_counts.values()),
                           transport_count=len(transit) if transit else None,
                           nearest_transport_m=min((r['distance_m'] for r in transit),default=None)),
                hazards={k:assessed_hazards.get(k,[dict(status='not assessed',
                    verification='Obtain a licensed georeferenced publisher layer covering the site')]) for k in sorted(HAZARDS)},
                sources=evidence,total_features=len(items),
                features=preview, source_conflicts=sum(bool(row.get('source_conflict')) for row in items.values()),
                feature_preview_limit=250,
                limitations=['Observed mapped counts describe supplied sources with unknown completeness.',
                             'A missing or nonintersecting hazard feature does not establish safety.',
                             'Distances are geometric. Shared endpoints do not establish permitted connectivity or travel times.',
                             'Complementary categories are potential context based on the industry anchor registry.'])
