"""Bounded automatic exploration from real saved observations and inventory.

Generated grids are search zones, never inferred towns, properties or vacancies.
Recorded anchor concentration is a proxy for prioritizing fieldwork, not demand.
"""
import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from api.engine import available, distance

VERSION = 'grid-discovery-v1'
ANCHOR_WEIGHTS = {
    'pharmacy': {'clinic': 3, 'hospital': 3, 'residential': 2, 'market': 1, 'transit': 1},
    'hardware': {'construction': 3, 'supplier': 2, 'market': 1, 'transit': 1},
    'retail': {'residential': 2, 'office': 2, 'market': 2, 'school': 1, 'transit': 1},
    'grocery': {'residential': 3, 'market': 2, 'office': 1, 'school': 1, 'transit': 1},
    'cafe': {'office': 3, 'school': 2, 'market': 2, 'hospital': 1, 'transit': 1},
}
EXTENDED_WEIGHTS = {
    'healthcare': {'clinic': 2, 'hospital': 3, 'transit': 2, 'residential': 1},
    'education': {'school': 3, 'residential': 2, 'transit': 2},
    'warehouse': {'supplier': 3, 'construction': 2, 'transit': 1},
    'industrial': {'supplier': 3, 'construction': 3, 'transit': 1},
    'tourism': {'transit': 3, 'market': 2, 'office': 1},
    'vehicle': {'supplier': 3, 'transit': 2, 'construction': 1},
    'custom': {},
}


def context(study):
    industry = (study.get('assessment_profile') or {}).get('industry', study['sector'])
    return industry, ANCHOR_WEIGHTS.get(industry, EXTENDED_WEIGHTS.get(industry, {}))


ANCHOR_CATEGORIES = tuple(sorted({k for weights in ANCHOR_WEIGHTS.values() for k in weights}))
SECTORS = ('pharmacy', 'retail', 'hardware', 'grocery', 'cafe',
           'healthcare','education','warehouse','industrial','tourism','vehicle')
CATEGORIES = SECTORS + ANCHOR_CATEGORIES
# Existing demonstration centre, approximate and explicitly labelled in the UI.
TOWN_CENTERS = {'kurunegala': [80.3647, 7.4863]}


def selected_sources(imports, categories):
    latest = {}
    for item in imports:
        category = item.get('category', 'pharmacy')
        if category not in categories:
            continue
        key = item.get('source_key', item['source'])
        if key not in latest or item['retrieved_at'] > latest[key]['retrieved_at']:
            latest[key] = item
    return sorted(latest.values(), key=lambda i: (i['retrieved_at'], i['id']))


def source_points(imports):
    """Deduplicate stable IDs within categories, preserving latest coordinates."""
    points = {}
    for item in imports:
        for p in item['points']:
            key = (p['category'], p['external_id'])
            points[key] = {**p, 'source': item['source'], 'observed_at': item['retrieved_at'],
                           'import_checksum': item['checksum']}
    return list(points.values())


def property_filter(study, prop):
    """Physical/commercial lead filters; unknown cost is not a pass."""
    if prop.get('status') not in ('advertised', 'verified'):
        return False
    if prop.get('status') == 'verified' and not available(prop):
        return False
    if study.get('transaction', 'rent') not in ('flexible', prop['transaction']):
        return False
    if study.get('min_area') and prop['area'] < study['min_area']:
        return False
    ceiling = study.get('budget') if prop['transaction'] == 'rent' else study.get('acquisition_budget')
    price = prop.get('rent') if prop['transaction'] == 'rent' else prop.get('asking_price')
    # Missing customer budget is disclosed, but does not invent a constraint.
    return ceiling is None or price is not None and price <= ceiling


def discover(study, imports, properties, cell_size_m=1000, max_results=5):
    center = study.get('search_center')
    if not center:
        center = TOWN_CENTERS.get(study['scope'].strip().casefold())
    if not center:
        raise ValueError('Choose a search centre on the map or enter latitude/longitude in Edit requirements. Kurunegala has an approximate town-centre preset.')
    radius = study['search_radius_km'] * 1000
    industry, weights = context(study)
    selected = selected_sources(imports, (industry, *weights))
    points = [p for p in source_points(selected) if distance(center, p['coordinates']) <= radius]
    unique_anchors={}
    for point in points:
        if point['category'] in weights:
            existing=unique_anchors.get(point['external_id'])
            if existing is None or weights[point['category']]>=weights[existing['category']]: unique_anchors[point['external_id']]=point
    points=[p for p in points if p['category']==industry]+list(unique_anchors.values())
    candidates = [p for p in properties if property_filter(study, p) and distance(center, p['coordinates']) <= radius]
    # A local equal-size grid, anchored at the requested search centre.
    # Increase resolution scale on large searches to avoid thousands of cells.
    cell_size = max(cell_size_m, math.ceil(radius / 10 / 100) * 100)
    lon_m = 111195 * math.cos(math.radians(center[1]))
    lat_m = 111195
    bins = {}
    def cell_for(coordinates):
        x = (coordinates[0] - center[0]) * lon_m
        y = (coordinates[1] - center[1]) * lat_m
        key = (math.floor(x / cell_size), math.floor(y / cell_size))
        return bins.setdefault(key, {'key': key, 'anchors': [], 'properties': [], 'competitors': []})
    for p in points:
        cell_for(p['coordinates'])['competitors' if p['category'] == industry else 'anchors'].append(p)
    for p in candidates:
        cell_for(p['coordinates'])['properties'].append(p)
    usable = []
    excluded_bounds = 0
    for bucket in bins.values():
        if not bucket['anchors'] and not bucket['properties']:
            continue  # Absence of competitors does not establish an opportunity.
        x, y = bucket['key']
        west = center[0] + x * cell_size / lon_m
        south = center[1] + y * cell_size / lat_m
        east, north = west + cell_size / lon_m, south + cell_size / lat_m
        if not (79 <= west < east <= 82.5 and 5.8 <= south < north <= 10):
            excluded_bounds += 1
            continue
        bucket['geometry'] = {'type': 'Polygon', 'coordinates': [[[west,south],[east,south],[east,north],[west,north],[west,south]]]}
        bucket['proxy'] = sum(weights[p['category']] for p in bucket['anchors'])
        bucket['confirmed'] = sum(bool(available(p)) for p in bucket['properties'])
        usable.append(bucket)
    # This orders exploration leads only, never business suitability or profit.
    usable.sort(key=lambda b: (-b['proxy'], -b['confirmed'], -len(b['properties']), b['key']))
    sources = [{k:v for k,v in item.items() if k != 'points'} for item in selected]
    payload = {'version': VERSION, 'sector': industry, 'center': center, 'radius_m': radius,
               'cell_size_m': cell_size, 'max_results': max_results,
               'sources': sources, 'properties': sorted(candidates, key=lambda p: p['id'])}
    input_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    areas = []
    generated_at = datetime.now(timezone.utc).isoformat()
    for index, bucket in enumerate(usable[:max_results]):
        x, y = bucket['key']
        refs = [{'id': p['external_id'], 'category': p['category'], 'name': p['name'],
                 'coordinates': p['coordinates'], 'source': p['source'],
                 'observed_at': p['observed_at'], 'checksum': p['import_checksum']} for p in bucket['anchors']]
        prop_refs = [{'id': p['id'], 'label': p['label'], 'source': p['source'],
                      'availability': 'verified' if available(p) else 'advertised — unconfirmed',
                      'verified_at': p.get('verified_at'), 'valid_until': p.get('valid_until'),
                      'transaction': p['transaction'], 'area': p['area'], 'rent': p.get('rent'),
                      'asking_price': p.get('asking_price')} for p in bucket['properties']]
        area_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{study['id']}:{VERSION}:{center}:{cell_size}:{x}:{y}"))
        areas.append({'id': area_id, 'label': f"{study['scope']} · search zone {x:+d}, {y:+d}",
                      'level': 'zone', 'geometry': bucket['geometry'], 'generated': True,
                      'source': 'Automatically generated grid from saved datasets and authorized inventory',
                      'observed_at': generated_at, 'observations': {}, 'gates': {},
                      'discovery_evidence': {'exploration_order': index+1, 'anchor_count': len(refs),
                          'anchor_proxy': bucket['proxy'], 'anchor_weights': weights,
                          'competitor_records': len(bucket['competitors']), 'anchors': refs,
                          'property_leads': prop_refs, 'confirmed_property_count': bucket['confirmed'],
                          'input_hash': input_hash,
                          'explanation': f"{len(refs)} relevant recorded anchor(s), {len(prop_refs)} matching inventory lead(s), {len(bucket['competitors'])} recorded competitor(s) in this grid cell.",
                          'limitations': ['Exploration priority is an unvalidated anchor-count proxy, not a suitability score.',
                              'Source completeness and current presence are unverified; zero records do not establish absence.',
                              'Grid cells touching the circular search edge may extend beyond it; only inputs inside the radius were used.',
                              'Population, footfall, hazards, access and site permissions need separate evidence.']}})
    return {'version': VERSION, 'input_hash': input_hash, 'generated_at': generated_at,
            'center': center, 'center_method': (study.get('discovery',{}).get('center_method','provided') if study.get('discovery',{}).get('center')==center else 'provided') if study.get('search_center') else 'approximate town preset',
            'search_radius_km': study['search_radius_km'], 'cell_size_m': cell_size,
            'searched_cells': len(bins), 'excluded_out_of_bounds_cells': excluded_bounds,
            'relevant_anchors': sum(p['category'] in weights for p in points),
            'matching_property_leads': len(candidates), 'sources': sources,
            'areas': areas, 'state': 'leads_for_investigation' if areas else 'insufficient_data',
            'message': f'{len(areas)} automatically discovered search zone(s). Review evidence before treating them as recommendations.' if areas else 'No data-supported zones found. Import relevant demand anchors or add authorized matching property listings within this search region.',
            'next_steps': ['Import sector-relevant clinic, hospital, residential, office, market, school, construction, supplier or transit points with source and date.',
                           'Add current authorized property leads and verify availability.',
                           'Review demand, accessibility, hazards and permissions for generated zones.']}
