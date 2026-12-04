"""Auditable prototype scoring. Profiles are explicit hypotheses, not calibrated models."""
import math
from api.geo import point_in_polygon
from api.gn_study import FACTOR, qualifies, score_metric
from datetime import datetime, timezone

ENGINE_VERSION = '1.3.0'
PROFILES = {
    'pharmacy': {'competition': 20, 'demand': 25, 'access': 20, 'cost': 15, 'risk': 20},
    'hardware': {'competition': 10, 'demand': 20, 'access': 30, 'cost': 20, 'risk': 20},
    'retail': {'competition': 10, 'demand': 30, 'access': 20, 'cost': 20, 'risk': 20},
    'grocery': {'competition': 10, 'demand': 30, 'access': 25, 'cost': 15, 'risk': 20},
    'cafe': {'competition': 10, 'demand': 30, 'access': 25, 'cost': 20, 'risk': 15},
}
WEIGHTS = PROFILES['pharmacy']
GATES = ('permissions', 'utilities', 'access', 'hazards', 'control')


def distance(a, b):
    """Great-circle meters for [longitude, latitude] WGS84 points."""
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    dlat, dlon = lat2-lat1, math.radians(b[0]-a[0])
    h = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return 6371008.8 * 2 * math.asin(min(1, math.sqrt(h)))


def available(p, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        checked = datetime.fromisoformat(p['verified_at'])
        expiry = datetime.fromisoformat(p['valid_until'])
        return p.get('status') == 'verified' and checked <= now < expiry and bool(p.get('evidence'))
    except (KeyError, ValueError, TypeError):
        return False


def gate_status(value):
    if isinstance(value, dict):
        return value.get('status', 'unknown') if value.get('evidence') and value.get('observed_at') else 'unknown'
    # Old records with no evidence cannot establish a pass.
    return 'fail' if value == 'fail' else 'unknown'


def evaluate(study, pois, population_evidence=None):
    profile = PROFILES[study['sector']]
    weights = profile
    population_evidence = population_evidence or {}
    results = []
    sector_pois = [p for p in pois if p['category'] == study['sector']]
    discovery=study.get('mode')=='DISCOVERY_NO_SITE'
    candidates=study.get('areas',[]) if discovery else study['sites']
    setting = study.get('population_scoring')
    if setting and not discovery and setting['sector'] == study['sector'] and candidates and all(
        qualifies(population_evidence.get(site['id'])) for site in candidates
    ):
        weight = setting['weight']
        weights = {key: round(value * (100 - weight) / 100, 2) for key, value in profile.items()}
        weights[FACTOR] = weight
    for site in candidates:
        observations = site.get('observations', {})
        nearby = [p for p in sector_pois if point_in_polygon(p['coordinates'],site['geometry'])] if discovery else [p for p in sector_pois if distance(site['coordinates'], p['coordinates']) <= study['radius']]
        if discovery and site.get('generated') and study.get('search_center'):
            nearby=[p for p in nearby if distance(study['search_center'],p['coordinates'])<=study['search_radius_km']*1000]
        metrics = {
            'competition': {
                'raw': len(nearby) if sector_pois else None,
                'score': None, 'unit': 'recorded competitors',
                'source': 'Uploaded POI snapshot; completeness unverified' if sector_pois else 'No relevant POI dataset',
                'rule': 'Point-in-polygon count for curated area; no validated sector scoring thresholds' if discovery else 'Geodesic radius count; no validated sector scoring thresholds',
                'dataset_versions': sorted({p.get('import_checksum', 'unknown') for p in sector_pois}),
            }
        }
        for key in profile:
            if key == 'competition':
                continue
            obs = observations.get(key, {})
            qualified = obs.get('verification') == 'verified' and obs.get('source') and obs.get('observed_at') and obs.get('rule')
            metrics[key] = {
                'raw': obs.get('value'), 'score': obs.get('score') if qualified else None,
                'source': obs.get('source', 'No evidence'), 'observed_at': obs.get('observed_at'),
                'verification': obs.get('verification', 'missing'),
                'rule': obs.get('rule', 'No scoring rubric supplied'),
            }
        generated = site.get('discovery_evidence')
        if generated and not observations.get('demand'):
            metrics['demand'].update({'raw':f"{generated['anchor_count']} relevant recorded anchors (proxy only)",
                'source':'Source-linked automatic discovery; presence and coverage unverified',
                'rule':'Anchor concentration is an exploration proxy; no normalized suitability score',
                'verification':'unverified proxy', 'score':None})
        baseline_coverage = sum(profile[k] for k, v in metrics.items() if v['score'] is not None)
        if FACTOR in weights:
            metrics[FACTOR] = score_metric(population_evidence.get(site['id']), setting)
        covered = sum(weights[k] for k, v in metrics.items() if v['score'] is not None)
        score = round(sum(weights[k]*v['score'] for k, v in metrics.items() if v['score'] is not None)/covered, 1) if baseline_coverage >= 60 else None
        gates = site.get('gates', {})
        required_gates=('permissions','access','hazards') if discovery else GATES
        failed = [k for k in required_gates if gate_status(gates.get(k)) == 'fail']
        unknown = [k for k in required_gates if gate_status(gates.get(k)) == 'unknown']
        if not discovery and study.get('budget') and site.get('rent') is not None and site['rent'] > study['budget']:
            failed.append('rent ceiling')
        if not discovery and study.get('budget') and site.get('rent') is None:
            unknown.append('rent ceiling')
        disposition = ('Not recommended on current evidence' if failed else
                       'Insufficient data' if score is None else
                       'Conditional option' if unknown else 'Eligible for further investigation')
        results.append({'id': site['id'], 'label': site['label'], 'kind':'area' if discovery else 'property', 'metrics': metrics,
                        'coverage': round(covered, 2), 'score': score, 'blockers': failed,
                        'unknown_gates': unknown, 'disposition': disposition, 'rank': None})
    ranking, sensitivity, eligible, comparable = compare_results(results, weights)
    shortlist=[r['id'] for r in sorted(eligible,key=lambda r:-r['score'])[:3]] if discovery and (comparable or len(eligible)==1) else []
    return {
        'area_shortlist':shortlist,
        'engine_version': ENGINE_VERSION,
        'profile_version': f"{study['sector']}-hypothesis-v1" + ('+population-context-v1' if FACTOR in weights else ''),
        'results': results, 'weights': weights, 'ranking': ranking, 'sensitivity': sensitivity,
        'limitations': [
            'Area polygon counts; generated-zone inputs are clipped to the stated search radius.' if discovery else 'Radial geodesic catchment, not travel time.',
            'Imported POI coverage is not a census of businesses.',
            'Sector weights are prototype hypotheses. Analyst rubrics require external validation.',
            'Weighted evidence coverage measures completeness, not statistical confidence.',
            'No guaranteed footfall, sales, profit or regulatory approval.',
        ] + (['The optional population context score uses a user-defined industry range and uniform-area estimates. '
               'Weight sensitivity varies the score weight and does not model census or interpolation uncertainty.']
              if FACTOR in weights else []),
    }


def compare_results(results, weights):
    ranking = 'No ranking: one candidate' if len(results) == 1 else 'No defensible ranking until comparable evidence and gates are reviewed'
    sensitivity = []
    eligible = [r for r in results if r['score'] is not None and not r['blockers'] and not r['unknown_gates']]
    signatures = [tuple((k, v['rule']) for k, v in r['metrics'].items() if v['score'] is not None) for r in eligible]
    comparable = len(eligible) >= 2 and all(s == signatures[0] for s in signatures)
    if comparable:
        ordered = sorted(eligible, key=lambda r: (-r['score'], r['id']))
        for i, r in enumerate(ordered):
            r['rank'] = i + 1
            r['disposition'] = 'Preferred for further investigation' if i == 0 else 'Viable alternative'
        close = ordered[0]['score'] - ordered[1]['score'] <= 2
        ranking = 'Comparable candidates are effectively tied (within 2 points)' if close else 'Ranked qualified candidates; exclusions and incomplete candidates remain unranked'
        if close:
            for r in ordered:
                r['rank'] = None
                r['disposition'] = 'Comparable option — near tie' if ordered[0]['score'] - r['score'] <= 2 else 'Viable alternative'
        for factor in weights:
            if eligible[0]['metrics'][factor]['score'] is None:
                continue
            for multiplier in (0.8, 1.2):
                scenario_weights = {k: w*(multiplier if k == factor else 1) for k, w in weights.items()}
                scores = {r['id']: sum(scenario_weights[k]*v['score'] for k, v in r['metrics'].items() if v['score'] is not None)/sum(scenario_weights[k] for k, v in r['metrics'].items() if v['score'] is not None) for r in eligible}
                winner = max(scores, key=scores.get)
                sensitivity.append({'factor': factor, 'multiplier': multiplier, 'leading_candidate': winner})
    return ranking, sensitivity, eligible, comparable
