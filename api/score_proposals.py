"""Reproducible pharmacy POI measurements and versioned score proposals."""
import hashlib
import json
from datetime import datetime, timezone

from api.assessment import approved_screen, freshness, mapped_input
from api.gn_study import qualifies as population_qualifies
from api.discovery import selected_sources
from api.engine import distance
from api.geo import point_in_polygon

VERSION = 'pharmacy-poi-v1'
# Production rubrics require independent validation and a reviewed code change.
RUBRICS = ()
MEASURES = {
    'competitive_gap': ('pharmacy',),
    'institutions_logistics': ('hospital', 'clinic'),
}
LIMITATIONS = [
    'Saved point coverage is incomplete or unknown. Zero mapped features cannot establish absence.',
    'Great-circle distance is straight-line distance; road distance and travel time are unavailable.',
    'Mapped records do not establish current operation, service capacity or pharmacy suitability.',
]


def apply_rubric(rubric, metrics, sources, scope, now):
    metric = next((m for m in metrics if m['id'] == rubric['metric'] and m['unit'] == rubric['unit']), None)
    if metric is None:
        return None, 'The required measurement and unit are unavailable.'
    if not set(rubric['required_categories']) <= {s['category'] for s in sources}:
        return None, 'Required source categories are missing.'
    if any(s.get('verification') != 'verified' for s in sources):
        return None, 'Source provenance is unverified.'
    if any(not freshness(s['retrieved_at'], rubric['max_age_days'], now) for s in sources):
        return None, 'Source dates fall outside the rubric freshness window.'
    if any(s.get('coverage_scope') != scope or
           (s.get('coverage_fraction') or 0) < rubric['minimum_completeness'] for s in sources):
        return None, 'Source spatial coverage or documented completeness is insufficient.'
    for band in rubric['bands']:
        if metric['value'] <= band['upper_bound']:
            return band['score'], (f"{metric['value']} {metric['unit']} ≤ {band['upper_bound']} "
                                   f"{metric['unit']}; rubric {rubric['version']} assigns {band['score']}.")
    return None, 'The measurement is outside the validated rubric bands.'


def contextual_measurements(study, candidate, profile, property_record, population, now):
    result = {}
    screen = approved_screen(study, candidate, profile)
    if screen and candidate.get('coordinates'):
        summary = screen['result']
        for indicator, unit in (('road_access', 'm'), ('pedestrian_transit', 'm'),
                                ('commercial_activity', 'records by category'),
                                ('physical_hazards', 'mapped intersections by layer')):
            value = mapped_input(summary, indicator, profile['industry'])
            if value is not None:
                result[indicator] = (
                    [dict(id='reviewed_map_context', value=value, unit=unit,
                          method=('Reviewed geographic screen; mapped layer intersection' if indicator == 'physical_hazards'
                                  else 'Reviewed geographic screen; distance is geometric, not route travel'))],
                    [dict(id=source.get('version'), source=source.get('attribution'),
                          retrieved_at=source.get('source_at'), verification='Reviewed geographic source',
                          coverage='Mapped coverage and freshness must be checked for operational use')
                     for source in summary['sources']])
    if (population_qualifies(population) and population['target'].get('coordinates') == candidate.get('coordinates')
            and population['radius_m'] == study['radius']):
        result['population_context'] = (
            [dict(id='approved_population_estimate', value=population['verified_estimate'], unit='people',
                  method=population['method'])],
            [dict(id=population['census_version'], source=', '.join(population['census_publishers']),
                  retrieved_at=population['census_source'].get('retrieved_at'),
                  verification='Approved GN catchment', coverage='Complete verified geographic overlay')])
    if property_record:
        prop = property_record
        source = [dict(id=prop['id'], source=prop['source'], retrieved_at=prop.get('verified_at'),
                       verification='Inventory record',
                       coverage='Recorded listing values; confirm current terms and measured area')]
        finance = []
        price, ceiling = (prop.get('rent'), study.get('budget')) if prop['transaction'] == 'rent' else (
            prop.get('asking_price'), study.get('acquisition_budget'))
        if price is not None and ceiling is not None:
            finance.append(dict(id='price_minus_ceiling', value=round(price-ceiling, 2),
                                unit='LKR/month' if prop['transaction'] == 'rent' else 'LKR',
                                method='Recorded asking amount minus study ceiling'))
        for key in ('asking_price', 'deposit', 'fitout'):
            if prop.get(key) is not None:
                finance.append(dict(id=key, value=prop[key], unit='LKR', method='Recorded inventory amount'))
        if finance:
            result['financial_fit'] = finance, source
        measured = candidate.get('assessment_financial') or {}
        usable = measured.get('measured_area_m2')
        minimum = study.get('min_area')
        if (usable is not None and minimum is not None and measured.get('source')
                and measured.get('transaction') == prop['transaction']
                and freshness(measured.get('observed_at'), 90, now)):
            result['property_fit'] = (
                [dict(id='area_minus_minimum', value=round(usable-minimum, 2), unit='m²',
                      method='Dated candidate measured area minus study minimum')],
                [dict(id=candidate['id'], source=measured['source'], retrieved_at=measured['observed_at'],
                      verification='Candidate area observation', coverage='Recorded usable area; verify measurement')])
        elif minimum is not None:
            field = 'land_area' if prop['transaction'] == 'land' else 'floor_area'
            if prop.get(field) is not None:
                result['property_fit'] = (
                    [dict(id=f'documented_{field}', value=prop[field], unit='m²',
                          method='Inventory area reference; dated usable-area comparison unavailable')],
                    source)
    return result


def calculate(study, candidate, imports, now=None, *, property_record=None, population=None):
    now = now or datetime.now(timezone.utc)
    profile = study['assessment_profile']
    geometry = candidate.get('geometry')
    center = candidate.get('coordinates')
    if geometry:
        ring = geometry['coordinates'][0][:-1]
        center = [(min(axis) + max(axis)) / 2 for axis in zip(*ring)]
    radius = study['radius']
    search_center = study.get('search_center') if candidate.get('generated') else None
    search_radius = study['search_radius_km'] * 1000 if search_center else None
    scope = dict(geometry_type='Polygon' if geometry else 'Point', polygon=geometry, reference_point=center,
                 radius_m=None if geometry else radius, discovery_center=search_center, discovery_radius_m=search_radius)
    sources = selected_sources(sorted(imports, key=lambda source: source['id']), ('pharmacy', 'hospital', 'clinic'))
    context = contextual_measurements(study, candidate, profile, property_record, population, now)
    rows = []
    for criterion in profile['criteria']:
        indicator = criterion['id']
        if geometry and criterion['scope'] == 'property':
            continue
        categories = MEASURES.get(indicator) if profile['industry'] == 'pharmacy' else None
        relevant = [source for source in sources if categories and source['category'] in categories]
        points = {}
        for source in relevant:
            for point in source['points']:
                if point['category'] in categories:
                    points[point['external_id']] = point
        measured = [(distance(center, p['coordinates']), p) for p in points.values()
                    if (point_in_polygon(p['coordinates'], geometry) if geometry
                        else distance(center, p['coordinates']) <= radius)
                    and (not search_center or distance(search_center, p['coordinates']) <= search_radius)]
        nearest = min(measured, key=lambda entry: entry[0]) if measured else None
        metrics = []
        if relevant:
            metrics.append(dict(id='mapped_count', value=len(measured), unit='records',
                                method=('Point-in-polygon within discovery radius' if search_center else
                                        'Point-in-polygon' if geometry else 'Great-circle radius')))
            if nearest:
                metrics.append(dict(id='nearest_mapped', value=round(nearest[0], 1), unit='m',
                                    method='WGS84 great-circle straight-line from '+(
                                        'zone bounding-box centre' if geometry else 'candidate point'),
                                    feature=nearest[1]['name'], feature_id=nearest[1]['external_id'],
                                    coordinates=nearest[1]['coordinates']))
        if indicator == 'institutions_logistics':
            for category in sorted({source['category'] for source in relevant}):
                local = [entry for entry in measured if entry[1]['category'] == category]
                metrics.append(dict(id=f'mapped_{category}_count', value=len(local), unit='records',
                                    method=metrics[0]['method']))
                found = min(local, key=lambda entry: entry[0]) if local else None
                if found:
                    metrics.append(dict(metrics[1], id=f'nearest_{category}', value=round(found[0], 1),
                                        feature=found[1]['name'], feature_id=found[1]['external_id'],
                                        coordinates=found[1]['coordinates']))
        source_refs = [{key: source.get(key) for key in
                        ('id','source','retrieved_at','verification','coverage','checksum','category')}
                       for source in relevant]
        if indicator in context:
            context_metrics, context_sources = context[indicator]
            metrics.extend(context_metrics)
            source_refs.extend(context_sources)
        rubrics = [r for r in RUBRICS if r['industry'] == profile['industry']
                   and r['indicator'] == indicator and r['geometry_type'] == scope['geometry_type']
                   and r['validation_status'] == 'validated' and r['effective_date'] <= now.date().isoformat()]
        rubric = max(rubrics, default=None, key=lambda r: (r['effective_date'], r['version']))
        status = 'MEASUREMENT_ONLY' if metrics else 'NOT_CALCULABLE'
        reason = ('Measurement available — scoring rubric not validated.' if metrics else
                  'No saved source for this measurement.' if categories else
                  'This indicator requires additional qualified evidence; automatic measurement is unavailable.')
        score = None
        if metrics and rubric and relevant and criterion['weight']:
            score, reason = apply_rubric(rubric, metrics, relevant, scope, now)
            if score is not None:
                status = 'PROPOSED'
        rows.append(dict(indicator=indicator, label=criterion['label'], metrics=metrics,
                         sources=source_refs, status=status, proposed_score=score, reason=reason,
                         rubric=rubric, quality=('Rubric requirements met' if score is not None else
                                                'Geographic context only' if metrics else 'Unavailable')))
    snapshot = dict(version=VERSION, study_id=study['id'], candidate_id=candidate['id'],
                    profile_id=profile['id'], scope=scope, limitations=LIMITATIONS, rows=rows)
    snapshot['input_hash'] = hashlib.sha256(json.dumps(
        [snapshot, sources, property_record, population, {key: study.get(key) for key in
         ('search_center','search_radius_km','radius','transaction','min_area','budget','acquisition_budget')}],
        sort_keys=True).encode()).hexdigest()
    snapshot['computed_at'] = now.isoformat()
    return snapshot
