"""District GN fieldwork queues. This module never approves links or scores sites."""
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from api import gn_authority, gn_boundaries, gn_matches
from api.discovery import CATEGORIES, SECTORS, selected_sources, source_points
from api.engine import available
from api.gn_catchment import area, operation, transformed, transforms

REGISTRY = Path(__file__).resolve().parents[1] / 'data/metadata/kurunegala_priority_centres.json'
HOUSEHOLDS = REGISTRY.parents[1] / 'census' / 'kurunegala_2024_dcs_households.json'
DISTRICT = '61'
WEIGHTS = dict(population_households=25, businesses=20, transport=15, employment_institutions=15,
               growth=10, verified_properties=10, evidence=5)
BENCHMARKS = dict(population_households=5000, businesses=10, transport=2,
                  employment_institutions=3, verified_properties=1, evidence=1)
UNITS = dict(population_households='verified residents per km²; household figures only when independently available',
             businesses='observed businesses per km²', transport='observed transit points per km²',
             employment_institutions='observed institutions and supplier points per km²',
             growth='dated comparable growth measurements (currently unavailable)',
             verified_properties='current availability-confirmed leads per km²',
             evidence='verified population evidence area fraction')
MIN_WEIGHT = 70


def registry():
    return json.loads(REGISTRY.read_text())


def valid_coordinates(coordinates):
    if (not isinstance(coordinates, list) or len(coordinates) != 2
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in coordinates)):
        raise ValueError('Enter finite longitude and latitude')
    if not (79 <= coordinates[0] <= 82.5 and 5.8 <= coordinates[1] <= 10):
        raise ValueError('Coordinates must be within the Sri Lanka workspace')
    return coordinates


def score(indicators, weights):
    if (weights.keys() != WEIGHTS.keys() or any(type(w) is not int or w < 0 for w in weights.values())
            or sum(weights.values()) != 100):
        raise ValueError('Supply all seven integer priority weights totaling 100')
    observed = {key: min(1, max(0, indicators[key] / BENCHMARKS[key]))
                for key in BENCHMARKS if indicators.get(key) is not None and weights[key]}
    covered = sum(weights[key] for key in observed)
    return dict(score=round(100 * sum(weights[k] * v for k, v in observed.items()) / covered, 1)
                if covered >= MIN_WEIGHT else None, observed_weight=covered, indicators=observed,
                comparable_factors=sorted(observed))


def zone_shape(zone, ogr):
    centre = valid_coordinates(zone['coordinates'])
    to_wgs, to_area = transforms(centre)
    if zone.get('geometry'):
        shape = gn_boundaries.polygon_geometry(zone['geometry'], ogr)
        west, east, south, north = shape.GetEnvelope()
        if not (79 <= west <= east <= 82.5 and 5.8 <= south <= north <= 10):
            raise ValueError('Zone polygon coordinates must be within Sri Lanka')
        point = ogr.Geometry(ogr.wkbPoint)
        point.AddPoint_2D(*centre)
        if not shape.Intersects(point):
            raise ValueError('The confirmed centre must lie inside its verification zone')
    else:
        radius = zone['radius_m']
        if type(radius) is not int or not 500 <= radius <= 10000:
            raise ValueError('Verification radius must be between 500 and 10000 metres')
        origin = ogr.Geometry(ogr.wkbPoint)
        origin.AddPoint_2D(0, 0)
        shape = transformed(origin.Buffer(radius, 96), to_wgs)
    return shape, transformed(shape, to_area), to_area


def rows_in_zone(db, ogr, version, shape, projected, projection):
    west, east, south, north = shape.GetEnvelope()
    for row in db.execute("""
        SELECT boundary_id,gn_name,ds_name,geometry FROM gn_boundaries WHERE version=?
        AND west<=? AND east>=? AND south<=? AND north>=? ORDER BY boundary_id
    """, (version, east, west, north, south)):
        geom = transformed(ogr.CreateGeometryFromJson(row['geometry']), projection)
        overlap = operation(projected, geom, 'Intersection')
        if area(overlap) > 0:
            yield row, geom, overlap


def keys_for(decisions, district=None):
    def active(match):
        key = gn_matches.census_key(match)
        return (all(key) and match['status'] in {'candidate','verified'}
                and (district is None or key[0] == district))
    return Counter(gn_matches.census_key(match) for match in decisions.values() if active(match))


def census_records(db, census_version):
    return {gn_matches.census_key(row): dict(row) for row in db.execute(
        'SELECT * FROM gn_census_population WHERE import_version=? AND district_code=?',
        (census_version, DISTRICT))}


def verified_evidence(db, ogr, authority_version, shape, projected, projection, decisions, census, households):
    covered = ogr.Geometry(ogr.wkbPolygon)
    overlap = ogr.Geometry(ogr.wkbPolygon)
    pieces = []
    if authority_version:
        keys = keys_for(decisions, DISTRICT)
        for row, geom, piece in rows_in_zone(db, ogr, authority_version, shape, projected, projection):
            shared = operation(covered, piece, 'Intersection')
            if area(shared) > 0:
                overlap = operation(overlap, shared, 'Union')
            covered = operation(covered, piece, 'Union')
            match = decisions.get(row['boundary_id'])
            key = gn_matches.census_key(match) if match else None
            if (match and match['status'] == 'verified' and key in census and keys[key] == 1
                    and match['method'] == 'authoritative reconciliation review'):
                pieces.append((piece, area(geom), census[key]['total_population'], households.get(key)))
    usable = population = household_area = household_estimate = 0.0
    for piece, total, count, household_count in pieces:
        portion = min(total, area(operation(piece, overlap, 'Difference')))
        usable += portion
        population += count * portion / total
        if household_count is not None:
            household_area += portion
            household_estimate += household_count * portion / total
    return usable, population if usable else None, household_area, household_estimate


def includes(shape, ogr, coordinates):
    if not coordinates:
        return False
    point = ogr.Geometry(ogr.wkbPoint)
    point.AddPoint_2D(*coordinates)
    return shape.Intersects(point)


def zone_sources(shape, ogr, points, properties, studies, suitability):
    local = [point for point in points if includes(shape, ogr, point['coordinates'])]
    business_ids = {(point['external_id'], tuple(point['coordinates'])) for point in local
                    if point['category'] in SECTORS}
    categories = Counter(point['category'] for point in local)
    nearby_properties = [dict(id=prop['id'], label=prop['label'], transaction=prop['transaction'],
                              verified_at=prop.get('verified_at'), valid_until=prop.get('valid_until'),
                              source=prop.get('source')) for prop in properties
                         if prop.get('transaction') in {'rent','buy'} and available(prop)
                         and includes(shape, ogr, prop.get('coordinates'))]
    related = []
    for study in studies:
        kind = study.get('mode')
        points_in_study = [site.get('coordinates') for site in study.get('sites', [])]
        if kind == 'DISCOVERY_NO_SITE':
            points_in_study.append(study.get('search_center'))
        areas = (entry['geometry'] for entry in study.get('areas', []) if entry.get('geometry'))
        if any(includes(shape, ogr, point) for point in points_in_study) or any(
                shape.Intersects(ogr.CreateGeometryFromJson(json.dumps(geometry))) for geometry in areas):
            related.append(dict(id=study['id'], title=study['title'], state=study['state'],
                                customer_study=bool(study.get('client'))))
    for prop in nearby_properties:
        prop['suitable_studies'] = [study['id'] for study in related
                                    if prop['id'] in suitability.get(study['id'], ())]
    return dict(categories=dict(categories), observed_businesses=len(business_ids) or None,
                sources=[dict(checksum=key[0], source=key[1], observed_at=key[2])
                         for key in sorted({(p['import_checksum'], p['source'], p['observed_at']) for p in local})],
                properties=nearby_properties, studies=related,
                active_customer_studies=sum(s['customer_study'] for s in related))


def evaluate_zone(db, ogr, zone, boundary_version, decisions, key_counts, authority_version,
                  authoritative_decisions, authority_by_key, census, households, points, properties, studies, weights, suitability):
    shape, projected, projection = zone_shape(zone, ogr)
    total_area = area(projected)
    reference = ogr.Geometry(ogr.wkbPolygon)
    entries = []
    for row, _, intersection in rows_in_zone(db, ogr, boundary_version, shape, projected, projection):
        reference = operation(reference, intersection, 'Union')
        match = decisions.get(row['boundary_id'])
        key = gn_matches.census_key(match) if match else None
        duplicate = bool(key and key_counts[key] > 1)
        entries.append(dict(boundary_id=row['boundary_id'], gn_name=row['gn_name'], ds_name=row['ds_name'],
                            status=match['status'] if match else 'unmatched',
                            revision=match['revision'] if match else None,
                            census_key=key if key and all(key) else None,
                            alternatives=json.loads(match['alternatives']) if match else [],
                            duplicate_census_key=duplicate, intersection_area_m2=area(intersection),
                            authoritative_review=authority_by_key.get(key),
                            census_administrative_total=census[key]['total_population'] if key in census else None,
                            household_administrative_total=households.get(key),
                            required_evidence='Publisher-documented polygon and 2024 district/DS/GN code crosswalk'))
    geo_area = min(total_area, area(reference))
    verified_area, estimate, household_area, household_estimate = verified_evidence(
        db, ogr, authority_version, shape, projected, projection, authoritative_decisions, census, households)
    verified_area = min(total_area, verified_area)
    complete = total_area - verified_area <= 0.001
    evidence = zone_sources(shape, ogr, points, properties, studies, suitability)
    km2 = total_area / 1_000_000
    density = estimate / km2 if complete and estimate is not None else None
    categories = evidence['categories']
    businesses = evidence['observed_businesses']
    institutions = sum(categories.get(key, 0) for key in ('school','hospital','clinic','office','supplier','market'))
    indicators = dict(population_households=density,
                      businesses=businesses / km2 if businesses else None,
                      transport=categories['transit'] / km2 if categories.get('transit') else None,
                      employment_institutions=institutions / km2 if institutions else None,
                      growth=None,
                      verified_properties=len(evidence['properties']) / km2 if evidence['properties'] else None,
                      evidence=verified_area / total_area)
    return dict(zone=zone, geometry=json.loads(shape.ExportToJson()), area_m2=total_area, gn=entries,
                counts=dict(Counter(row['status'] for row in entries)),
                geographic_coverage=geo_area / total_area, verified_coverage=verified_area / total_area,
                census_catchment_estimate=estimate if complete else None,
                verified_covered_portion_estimate=estimate, residents_per_km2=density,
                household_count=household_estimate if total_area - household_area <= 0.001 else None,
                household_evidence_coverage=min(total_area, household_area) / total_area,
                observed_businesses=businesses,
                evidence=evidence, indicators=indicators, priority=score(indicators, weights))


def fieldwork_leads(db, ogr, boundary_version, decisions, census, named_shapes, points, properties):
    counts = keys_for(decisions, DISTRICT)
    candidates = []
    current_properties = [p for p in properties if p.get('transaction') in {'rent','buy'} and available(p)]
    points_by_boundary = [(p['coordinates'], p['category']) for p in points]
    for row in db.execute('SELECT * FROM gn_boundaries WHERE version=? ORDER BY boundary_id', (boundary_version,)):
        geom = ogr.CreateGeometryFromJson(row['geometry'])
        centre = geom.PointOnSurface()
        coordinates = [centre.GetX(), centre.GetY()]
        if any(shape.Intersects(centre) for shape in named_shapes):
            continue
        match = decisions.get(row['boundary_id'])
        key = gn_matches.census_key(match) if match else None
        if not key or key not in census:
            continue
        linked = census[key] if counts[key] == 1 and match['status'] in {'candidate','verified'} else None
        population = linked['total_population'] if linked else None
        west, east, south, north = geom.GetEnvelope()
        def in_boundary(location):
            return (location and west <= location[0] <= east and south <= location[1] <= north
                    and includes(geom, ogr, location))
        observed = [category for location, category in points_by_boundary if in_boundary(location)]
        leads = sum(bool(in_boundary(p.get('coordinates'))) for p in current_properties)
        if population is not None or observed or leads:
            priority = (len(observed) + leads > 0, len(observed) + leads, population or 0)
            zone = dict(id='gn-lead-'+row['boundary_id'], name=row['gn_name'] or row['boundary_id'],
                        priority='Discovered', radius_m=2000, coordinates=coordinates,
                        district_status='provisional research geometry', source='Provisional polygon point on surface',
                        discovery=dict(boundary_id=row['boundary_id'], census_key=key if linked else None,
                                       administrative_population=population, observed_categories=dict(Counter(observed)),
                                       verified_availability_leads=leads))
            candidates.append((priority, zone))
    return [zone for _, zone in sorted(candidates, key=lambda r: r[0], reverse=True)[:5]]


def consolidate(reports):
    queue = {}
    for report in reports:
        zone = report['zone']
        for entry in report['gn']:
            row = queue.setdefault(entry['boundary_id'], dict(entry, zones=[], customer_study=False))
            row['zones'].append(dict(id=zone['id'], name=zone['name'], priority=zone['priority'],
                                     intersection_area_m2=entry['intersection_area_m2']))
            row['customer_study'] |= report['evidence']['active_customer_studies'] > 0
    for entry in queue.values():
        entry.pop('intersection_area_m2')
    order = {'A':0, 'B':1, 'C':2, 'Discovered':3}
    return sorted(queue.values(), key=lambda row: (
        not row['customer_study'], row['status'] == 'verified',
        min(order[z['priority']] for z in row['zones']), row['boundary_id']))


def administrative_queue(boundaries):
    by_key = {}
    for row in boundaries:
        key = row['census_key']
        if key and row['status'] in {'candidate','verified'}:
            group = by_key.setdefault(tuple(key), dict(census_key=key, boundary_ids=[], zones=[], customer_study=False))
            group['boundary_ids'].append(row['boundary_id'])
            group['zones'] = sorted(set(group['zones']) | {zone['id'] for zone in row['zones']})
            group['customer_study'] |= row['customer_study']
    return list(by_key.values())


def rank(zones):
    groups = defaultdict(list)
    for entry in zones:
        priority = entry['priority']
        if priority['score'] is None:
            continue
        sources = tuple(s['checksum'] for s in entry['evidence']['sources'])
        groups[(tuple(priority['comparable_factors']), sources)].append(priority)
    for entries in groups.values():
        values = sorted({entry['score'] for entry in entries}, reverse=True)
        for entry in entries:
            entry['rank_within_group'] = values.index(entry['score']) + 1
            entry['comparable_group_size'] = len(entries)


def report(db, boundary_version, census_version, authority_version, overrides, imports, properties,
           studies, weights, selection=(), discover=True, suitability=None):
    score({}, weights)
    gn_matches.require_versions(db, boundary_version, census_version)
    if gn_matches.official_census_version(db, boundary_version):
        raise ValueError('Select the provisional boundary version for the queue')
    if authority_version:
        authority = next((d for d in gn_authority.datasets(db) if d['version'] == authority_version), None)
        if not authority or authority['provisional_version'] != boundary_version or authority['census_version'] != census_version:
            raise ValueError('Select an authoritative version reconciled against this boundary and census pair')
    ogr = gn_boundaries.geometry_library()
    zones = [zone | overrides.get(zone['id'], {}) for zone in registry()]
    if selection and set(selection) - {zone['id'] for zone in zones}:
        raise ValueError('Unknown priority town')
    decisions = gn_matches.current(db, boundary_version, census_version)
    official_decisions = gn_matches.current(db, authority_version, census_version) if authority_version else {}
    authority_by_key = {gn_matches.census_key(m): {k:m[k] for k in ('boundary_id','status','revision')}
                        for m in official_decisions.values()}
    key_counts = keys_for(decisions)
    census = census_records(db, census_version)
    household_source = json.loads(HOUSEHOLDS.read_text())
    household_rows = household_source.pop('counts')
    households = {key: household_rows[':'.join(key)] for key, row in census.items()
                  if row['census_year'] == household_source['year'] and ':'.join(key) in household_rows}
    household_source['matching_administrative_records'] = len(households)
    sources = selected_sources(imports, CATEGORIES)
    points = source_points(sources)
    if discover:
        shapes = [zone_shape(zone, ogr)[0] for zone in zones if zone.get('coordinates')]
        extra = fieldwork_leads(db, ogr, boundary_version, decisions, census, shapes, points, properties)
    else:
        extra = []
    selected = [zone for zone in zones if not selection or zone['id'] in selection] + extra
    evaluated = [evaluate_zone(db, ogr, zone, boundary_version, decisions, key_counts, authority_version,
                               official_decisions, authority_by_key, census, households, points, properties, studies, weights, suitability or {})
                 for zone in selected if zone.get('coordinates')]
    rank(evaluated)
    queue = consolidate(evaluated)
    return dict(boundary_version=boundary_version, census_version=census_version, authority_version=authority_version,
                version='district-gn-priority-v1', generated_at=datetime.now(timezone.utc).isoformat(),
                commercial_snapshots=[{k:s.get(k) for k in ('source','license','retrieved_at','checksum','category')}
                                      for s in sources], registry=zones, zones=evaluated, queue=queue, administrative_queue=administrative_queue(queue),
                pending=[zone for zone in selected if not zone.get('coordinates')],
                household_source=household_source, weights=weights, benchmarks=BENCHMARKS, minimum_observed_weight=MIN_WEIGHT, units=UNITS,
                limitations=[
                    'Priority centres are research zones. Their radii do not establish town boundaries.',
                    'The geographic layer is provisional. Independently verified population requires approved authoritative geometry.',
                    'Area weighting assumes uniform GN population; supported estimates are approximations.',
                    'Census totals for discovered GN leads describe administrative divisions only.',
                    'Observed businesses and anchors are incomplete source snapshots. Missing observations do not establish scarcity or growth.',
                    'Road connectivity, growth and infrastructure status require suitable source records. Household counts come from the DCS provisional release and require verified polygon coverage for a catchment estimate.',
                    'Availability-confirmed property leads require separate suitability review.',
                ])
