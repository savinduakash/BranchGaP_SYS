"""Bounded connectors for Overpass, OSM extracts and controlled vector layers."""
import json
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
from xml.etree import ElementTree

from api import geodata as geo
from api.gn_boundaries import database, geometry_library, now

OVERPASS = 'https://overpass-api.de/api/interpreter'
OVERPASS_BYTES = 12_000_000
PILOT = (80.356, 7.480, 80.373, 7.495)
TOKEN = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9:_-]{0,79}\Z')


def rule_set(categories, custom=None):
    rules = dict(geo.TAGS)
    for key,pairs in (custom or {}).items():
        if key in rules or key in geo.CONTROLLED or not TOKEN.fullmatch(key) or not isinstance(pairs,list) or not pairs:
            raise ValueError('Invalid custom OSM category')
        for pair in pairs:
            if not isinstance(pair,list) or len(pair)!=2 or any(not isinstance(v,str) for v in pair):
                raise ValueError('Custom tags require key/value pairs')
            key_name, value = pair
            if not TOKEN.fullmatch(key_name) or not (value=='*' or TOKEN.fullmatch(value)):
                raise ValueError('Invalid OSM tag key or value')
        rules[key] = pairs
    if not categories or len(set(categories))!=len(categories) or set(categories)-rules.keys():
        raise ValueError('Choose unique registered OSM categories')
    selected = {key:rules[key] for key in sorted(categories)}
    if sum(len(v) for v in selected.values()) > 60:
        raise ValueError('Too many OSM tag filters')
    return selected


def query_for(bbox, rules):
    w,s,e,n = geo.validate_bbox(bbox)
    if e-w > 0.060001 or n-s > 0.060001:
        raise ValueError('Overpass extent is limited to 0.06° per side; use an extract for larger areas')
    box = f'({s:.6f},{w:.6f},{n:.6f},{e:.6f})'
    selectors = sorted({f'nwr["{key}"'+(f'="{value}"' if value!='*' else '')+']'+box+';'
                        for pairs in rules.values() for key,value in pairs})
    return '[out:xml][timeout:25][maxsize:67108864];(' + ''.join(selectors) + ');(._;>;);out body qt;'


def osm_metadata(source_id, bbox, rules, connector, source_at, release, url, retrieved=None):
    return dict(source_id=source_id, publisher='OpenStreetMap contributors', license=geo.OSM_LICENSE,
                license_url=geo.OSM_URL, attribution=geo.OSM_ATTRIBUTION, source_url=url,
                source_at=source_at,retrieved_at=retrieved or now(), release=release, kind='osm',
                bbox=list(bbox), categories=list(rules), tag_rules=rules, connector=connector)


def osm_features(path, rules, bbox):
    from osgeo import gdal

    ogr = geometry_library()
    if path.suffix not in ('.osm','.pbf'):
        raise ValueError('Expected an OSM .osm or .pbf extract')
    if not 0 < path.stat().st_size <= geo.LIMIT_BYTES:
        raise ValueError('Source file is empty or exceeds 180 MB')
    if path.suffix=='.osm':
        validate_xml(path)
    default = gdal.FindFile('gdal','osmconf.ini')
    if not default:
        raise RuntimeError('GDAL OSM configuration is missing')
    configuration = Path(default).read_text().replace('#all_tags=yes','all_tags=yes').replace(
        '#report_all_tags=yes','report_all_tags=yes')
    configuration = re.sub(r'^ignore=.*$', 'ignore=', configuration, flags=re.MULTILINE)
    with tempfile.TemporaryDirectory(prefix='branchgap-osm-') as scratch:
        conf = Path(scratch)/'osmconf.ini'
        conf.write_text(configuration)
        gdal.ErrorReset()
        ds = gdal.OpenEx(str(path), gdal.OF_VECTOR, allowed_drivers=['OSM'],
                         open_options=['INTERLEAVED_READING=YES','TAGS_FORMAT=JSON',f'CONFIG_FILE={conf}'])
        if ds is None:
            raise ValueError('Could not read OSM extract')
        # Filter completed geometry; filtering source nodes can truncate ways and relation rings.
        west,south,east,north = bbox
        while True:
            row, layer = ds.GetNextFeature()[:2]
            if row is None:
                if gdal.GetLastErrorType() >= gdal.CE_Failure:
                    raise ValueError('GDAL could not finish reading the OSM extract')
                break
            geom = row.GetGeometryRef()
            if geom is None or geom.IsEmpty() or layer.GetName()=='other_relations':
                continue
            min_x,max_x,min_y,max_y = geom.GetEnvelope()
            if min_x>east or max_x<west or min_y>north or max_y<south:
                continue
            data = row.items()
            # GDAL may emit literal control characters embedded in OSM tag values.
            tags = json.loads(data.get('all_tags') or '{}', strict=False)
            categories = [name for name,pairs in rules.items() if any(
                (key in tags if expected=='*' else tags.get(key)==expected) for key,expected in pairs)]
            if not categories:
                continue
            role = ('node' if layer.GetName()=='points' else 'way'
                    if layer.GetName()=='lines' or data.get('osm_way_id') else 'relation')
            identifier = data.get('osm_way_id') or data.get('osm_id')
            if not identifier:
                raise ValueError('OSM feature has no stable identity')
            if role=='node' or geom.GetGeometryName() not in ('LINESTRING','MULTILINESTRING'):
                if 'roads' in categories and 'junction' not in tags and tags.get('highway') not in ('motorway_junction','mini_roundabout','traffic_signals'):
                    categories.remove('roads')
            if categories:
                try:
                    yield geo.feature(f'{role}/{identifier}',json.loads(geom.ExportToJson()),tags,categories,ogr)
                except ValueError as error:
                    raise ValueError(f'{role}/{identifier}: {error}') from error


def validate_xml(path, require_timestamp=False):
    # Reject entity declarations and verify the full response before handing it to GDAL.
    if require_timestamp and path.stat().st_size>OVERPASS_BYTES:
        raise ValueError('Overpass response exceeds 12 MB')
    with path.open('rb') as stream:
        carry = b''
        for chunk in iter(lambda:stream.read(65536),b''):
            if re.search(rb'<!\s*(DOCTYPE|ENTITY)',carry+chunk,re.I):
                raise ValueError('XML declarations for entities and DTDs are unsupported')
            carry = chunk[-32:]
    timestamp = None
    try:
        root = None
        for event, item in ElementTree.iterparse(path,events=('start','end')):
            if root is None:
                root = item
                if root.tag!='osm':
                    raise ValueError('Expected an OSM XML response')
            if event=='end':
                if item.tag in ('remark','error'):
                    raise ValueError('Overpass reported an incomplete response or query failure')
                if item.tag=='meta':
                    timestamp = item.attrib.get('osm_base')
                if item.tag in ('node','way','relation'):
                    root.remove(item)
    except ElementTree.ParseError as error:
        raise ValueError('Invalid or incomplete OSM XML response') from error
    if require_timestamp:
        if not timestamp:
            raise ValueError('Overpass response lacks the OSM source timestamp')
        geo.validate_time(timestamp)
    return timestamp


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(query, destination, contact):
    if not contact or '\n' in contact or '\r' in contact or len(contact)>200:
        raise ValueError('Provide an operator contact for the Overpass User-Agent')
    headers = {'User-Agent':f'BranchGap geographic acquisition/1.0 ({contact})'}
    # The fixed public endpoint accepts encoded GET queries.
    request = Request(OVERPASS+'?'+urlencode({'data':query}), headers=headers)
    started = datetime.now(timezone.utc)
    with build_opener(NoRedirect).open(request,timeout=35) as response, destination.open('wb') as stream:
        size = 0
        while chunk := response.read(65536):
            size += len(chunk)
            if size>OVERPASS_BYTES or datetime.now(timezone.utc)-started>timedelta(seconds=75):
                raise ValueError('Overpass response exceeded the size or elapsed-time limit')
            stream.write(chunk)


def refresh(path, source_id, bbox, rules, contact, *, force=False, fetch=download):
    query = query_for(bbox,rules)
    if not geo.SOURCE_KEY.fullmatch(source_id):
        raise ValueError('Invalid source identifier')
    instant = datetime.now(timezone.utc)
    with database(path,write=True) as db:
        geo.migrate(db)
        prior = next((v for v in geo.versions(db) if v['source_id']==source_id and v['active']),None)
        if prior:
            if (prior['connector']!='overpass' or prior['bbox']!=list(bbox)
                or json.dumps(prior.get('tag_rules'),sort_keys=True)!=json.dumps(rules,sort_keys=True)):
                raise ValueError('Use a new source ID for a different query scope')
            checked = db.execute(
                "SELECT max(at) FROM geo_refresh_log WHERE source_id=? AND detail=? AND status IN ('imported','unchanged')",
                (source_id,prior['version'])).fetchone()[0]
            if not force and instant-datetime.fromisoformat(checked or prior['retrieved_at'])<timedelta(hours=24):
                geo.log(db,source_id,'cache_hit',prior['version'])
                return dict(version=prior['version'],cached=True)
        attempt = db.execute("SELECT at FROM geo_refresh_log WHERE status='overpass_started' ORDER BY id DESC LIMIT 1").fetchone()
        if attempt and instant-datetime.fromisoformat(attempt['at'])<timedelta(minutes=2):
            raise ValueError('Wait at least two minutes between Overpass requests')
        geo.log(db,source_id,'overpass_started',query)
    try:
        with tempfile.TemporaryDirectory(prefix='branchgap-overpass-') as scratch:
            file = Path(scratch)/'response.osm'
            fetch(query,file,contact)
            timestamp = validate_xml(file,require_timestamp=True)
            meta = osm_metadata(source_id,bbox,rules,'overpass',timestamp,timestamp,OVERPASS)
            meta['query'] = query
            return geo.import_snapshot(path,file,osm_features(file,rules,bbox),meta)
    except (OSError, ValueError, RuntimeError) as error:
        with database(path,write=True) as db:
            geo.log(db,source_id,'error',f'{type(error).__name__}: {error}')
        raise


def controlled_features(path, metadata, epsg):
    if not 0 < path.stat().st_size <= min(geo.LIMIT_BYTES,30_000_000):
        raise ValueError('Controlled GeoJSON must be 1 byte to 30 MB')
    payload = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(payload,dict) or payload.get('type')!='FeatureCollection' or not isinstance(payload.get('features'),list):
        raise ValueError('Expected a GeoJSON FeatureCollection')
    if 'crs' in payload:
        crs = payload['crs']
        options = {f'EPSG:{epsg}', f'urn:ogc:def:crs:EPSG::{epsg}'}
        if epsg==4326:
            options |= {'OGC:CRS84','urn:ogc:def:crs:OGC:1.3:CRS84'}
        if not isinstance(crs,dict) or not isinstance(crs.get('properties'),dict) or crs['properties'].get('name') not in options:
            raise ValueError('Declared GeoJSON CRS conflicts with the supplied CRS')
    ogr = geometry_library()
    for row in payload['features']:
        if not isinstance(row,dict) or row.get('type')!='Feature':
            raise ValueError('Expected a GeoJSON Feature')
        tags = row.get('properties')
        if not isinstance(tags,dict):
            raise ValueError('Expected feature properties')
        identifier = row.get('id',tags.get('source_id'))
        shape = row.get('geometry')
        if metadata['kind'] in geo.HAZARDS | {'land_use','industrial'} and (
                not isinstance(shape,dict) or shape.get('type') not in {'Polygon','MultiPolygon'}):
            raise ValueError('Hazard, land-use and industrial layers require polygons')
        yield geo.feature(str(identifier) if type(identifier) is int else identifier,
                          shape,tags,[metadata['kind']],ogr,epsg)
