"""Versioned decision-support indicators, separate from verification priority."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

CATEGORIES = dict(demand='Market demand', competition='Competition and market gap',
                  access='Accessibility', viability='Property and financial viability',
                  ecosystem='Commercial ecosystem', risk='Physical and environmental risk',
                  infrastructure='Infrastructure', growth='Growth potential',
                  visibility='Visibility and convenience')

# Each default indicator earns an equal share of its category weight.
DEFINITIONS = {
    'market_demand': ('demand', 'measured or surveyed customer demand', 'Dated customer/transaction survey tied to this site; distinguish observed demand from demographic proxies', 365),
    'customer_activity': ('demand', 'footfall or transactions per time period', 'Dated activity counts on representative periods; same method and window for comparisons', 180),
    'population_context': (None, 'people, households and demographic measures', 'Reviewed authoritative census catchment and source vintage; context only', 1826),
    'competitive_gap': ('competition', 'documented competitors and observed unmet needs', 'Comparable field inventory or sourced market survey with coverage and dates', 180),
    'road_access': ('access', 'route, travel time or access conditions', 'Site inspection and sourced route or network measurements', 365),
    'pedestrian_transit': ('access', 'walk distance, crossings or frequency', 'Site inspection or dated transport service schedule', 180),
    'parking_loading': ('access', 'usable spaces or loading capacity', 'Measured parking/loading and verified usage rights', 180),
    'property_fit': ('viability', 'm² and condition', 'Measured floor/land areas and dated physical inspection', 365),
    'financial_fit': ('viability', 'LKR per month and LKR upfront', 'Dated quotations and itemized costs, separated by time basis', 90),
    'commercial_activity': ('ecosystem', 'recorded businesses, jobs or activity', 'Documented local survey or employment data; record completeness', 365),
    'institutions_logistics': ('ecosystem', 'distance, travel time or service capacity', 'Dated institution, workforce, supplier or distribution evidence', 365),
    'physical_hazards': ('risk', 'exposure or inspected condition', 'Flood, drainage, slope and relevant hazard evidence, interpreted for the parcel', 365),
    'safety_security': ('risk', 'observed safety conditions', 'Dated security and emergency access review', 180),
    'utility_capacity': ('infrastructure', 'service availability and capacity', 'Provider or inspection evidence for power, water, internet and sanitation', 180),
    'documented_change': ('growth', 'dated series or project status', 'Comparable dated measurements or publisher-documented infrastructure stage; separate planned from operational', 365),
    'visibility_frontage': ('visibility', 'frontage, signage and visibility observations', 'Dated site inspection and signage rights or permission', 180),
}
# Additional operational evidence is applicable only to the named industries.
SPECIAL = {
    'grocery': ('cold_chain', 'Cold-chain and replenishment conditions'),
    'pharmacy': ('medicine_handling', 'Medicine storage and dispensing conditions'),
    'cafe': ('food_operations', 'Food preparation, ventilation and waste handling'),
    'retail': ('retail_operations', 'Trading layout and stock handling'),
    'healthcare': ('clinical_operations', 'Clinical access and patient safety conditions'),
    'education': ('learning_operations', 'Teaching use, occupancy and safeguarding conditions'),
    'warehouse': ('freight_operations', 'Freight access, loading and storage conditions'),
    'industrial': ('industrial_operations', 'Industrial output, utilities and waste controls'),
    'tourism': ('guest_operations', 'Guest access, services and overnight occupancy conditions'),
    'vehicle': ('workshop_operations', 'Vehicle access, workshop and waste controls'),
    'custom': ('business_operations', 'Study-specific operating conditions'),
}
INDUSTRIES = dict(grocery='Supermarkets and groceries', pharmacy='Pharmacies', cafe='Restaurants and cafés',
                  retail='General retail and clothing', healthcare='Clinics and healthcare',
                  education='Education and tuition', warehouse='Warehouses and distribution',
                  industrial='Industrial facilities', tourism='Hotels and tourism', vehicle='Vehicle services',
                  custom='Custom industry')
DEFAULTS = {
    'retail': (20,15,15,15,10,10,5,5,5), 'grocery': (25,10,15,15,10,10,5,5,5),
    'pharmacy': (25,10,15,15,15,10,5,0,5), 'cafe': (20,10,15,15,10,10,5,5,10),
    'healthcare': (20,5,20,15,10,15,10,0,5), 'education': (20,5,20,15,10,15,5,5,5),
    'warehouse': (5,5,25,25,10,15,10,5,0), 'industrial': (5,5,20,20,10,20,15,5,0),
    'tourism': (20,10,15,15,10,15,5,5,5), 'vehicle': (15,10,25,15,10,10,5,5,5),
    'custom': (20,15,15,15,10,10,5,5,5),
}
GATES = {
    'permissions': ('Planning, legal use and required permissions', 365),
    'utilities': ('Essential utility capacity', 180),
    'access': ('Essential access and emergency access', 365),
    'hazards': ('Unacceptable physical and environmental exposure', 365),
    'control': ('Control, owner authority or rights to use', 90),
    'safety': ('Critical safety and security evidence', 180),
    'parking': ('Parking requirement where applicable', 180),
    'buildability': ('Professional planning, title and engineering review for development land', 365),
}
COMPUTED = {
    'transaction': ('Transaction requirement', 'rent, buy or land', 'Sourced listing or confirmed terms', 90),
    'price': ('Mandatory price ceiling', 'LKR per month or LKR purchase', 'Recorded budget and sourced price', 90),
    'area': ('Minimum measured area', 'm² floor or land as applicable', 'Sourced dimensional record', 365),
    'search_area': ('Required search area', 'geodesic metres', 'Study centre, radius and property coordinates', None),
    'availability': ('Authorized listing availability', 'current status', 'Dated owner or authorized-agent confirmation', None),
}
MIN_COVERAGE = 60


def indicator(key, industry):
    if key == SPECIAL[industry][0]:
        category, unit, source, days = ('viability', 'industry-specific inspection rubric',
                                       SPECIAL[industry][1] + ' supported by dated inspection or qualified review', 180)
    else:
        category, unit, source, days = DEFINITIONS[key]
    return dict(id=key, category=category, label=key.replace('_', ' ').capitalize(),
                industries=[industry] if key == SPECIAL[industry][0] else list(INDUSTRIES),
                data_type='sourced observation', unit=unit, required_source=source, max_age_days=days,
                direction='higher justified suitability is better' if category else 'context',
                scoring_rule='Analyst-reviewed 0–100 rating using a shared documented rubric' if category else 'Context only',
                missing='excluded from qualified coverage; never imputed',
                evidence_quality='reviewed dated source, otherwise unavailable', analyst_review=True,
                scope='property' if category == 'viability' else 'zone and property',
                kind='weighted' if category else 'context')


def build_profile(industry, *, identifier=None, label=None, weights=None, rationale=None, parent=None):
    if industry not in INDUSTRIES:
        raise ValueError('Unknown industry profile')
    weights = dict(zip(CATEGORIES, DEFAULTS[industry])) if weights is None else weights
    if set(weights) != set(CATEGORIES) or any(type(v) is not int or not 0 <= v <= 100 for v in weights.values()) or sum(weights.values()) != 100:
        raise ValueError('Category weights must be integers and total 100')
    criteria = [indicator(key, industry) for key in [*DEFINITIONS, SPECIAL[industry][0]]]
    for entry in criteria:
        weight = weights.get(entry['category'], 0)
        count = sum(c['category'] == entry['category'] for c in criteria)
        entry['weight'] = weight / count
    hard = {**GATES, 'require_' + SPECIAL[industry][0]: (SPECIAL[industry][1], 180)}
    return dict(id=identifier or f'{industry}-assessment-v1', industry=industry,
                label=label or INDUSTRIES[industry], weights=weights, categories=CATEGORIES,
                criteria=criteria, constraints={
                    key: dict(id=key, label=value[0], max_age_days=value[1], category=None,
                              industries=[industry], unit='documented decision', required_source=value[0],
                              data_type='dated finding', direction='pass required', weight=0,
                              evidence_quality='dated finding or unresolved evidence',
                              missing='unresolved', analyst_review=True, kind='hard constraint',
                              scoring_rule='Pass or fail with dated evidence; unresolved blocks unconditional suitability',
                              scope='zone and property' if key in ('access','hazards') else 'property',
                              waivable=key == 'parking') for key,value in hard.items()
                }, computed_constraints={
                    key: dict(id=key, label=label, unit=unit, required_source=source, max_age_days=days,
                              industries=[industry], data_type='computed decision', direction='pass required', weight=0,
                              missing='unresolved if applicable', evidence_quality='sourced inputs',
                              analyst_review=True, kind='hard constraint', scoring_rule='Compare sourced inputs to the study requirement')
                    for key,(label,unit,source,days) in COMPUTED.items()
                }, minimum_coverage=MIN_COVERAGE, parent=parent,
                rationale=rationale or 'Provisional business hypotheses for analyst review.')


def profiles():
    return [build_profile(industry) for industry in INDUSTRIES]


def freshness(value, days, now):
    try:
        observed = datetime.fromisoformat(value)
        return observed.tzinfo is not None and now - timedelta(days=days) <= observed <= now
    except (TypeError, ValueError):
        return False


def financial_summary(inputs):
    fields = ('monthly_rent', 'monthly_operating', 'deposit', 'setup', 'purchase_price')
    values = {key: Decimal(str(inputs[key])) for key in fields if inputs.get(key) is not None}
    def total(keys):
        return float(sum(values[key] for key in keys)) if all(key in values for key in keys) else None
    return dict(monthly_cost_lkr=total(('monthly_rent','monthly_operating')),
                lease_upfront_lkr=total(('deposit','setup')),
                acquisition_upfront_lkr=total(('purchase_price','setup')),
                missing=[key for key in fields if key not in values])


def observed_metrics(site, profile, now, study=None):
    observations = site.get('assessment_observations', {})
    metrics = {}
    for criterion in profile['criteria']:
        key = criterion['id']
        obs = observations.get(key, {})
        fresh = freshness(obs.get('observed_at'), criterion['max_age_days'], now)
        qualified = bool(criterion['weight'] and fresh and obs.get('reviewed') and obs.get('source')
                         and obs.get('rule') and obs.get('reviewer') and obs.get('profile_id') == profile['id'])
        if obs.get('score_proposal_run_id'):
            hashes = (study or {}).get('current_score_proposal_hashes', {})
            qualified = qualified and hashes.get(site['id']) == obs['score_proposal_input_hash']
        if obs.get('geographic_review_id'):
            qualified = qualified and geographic_rating_valid(
                approved_screen(study or {},site,profile),obs,criterion,study,profile,now)
        metrics[key] = dict(raw=obs.get('value'), score=obs.get('score') if qualified else None,
                            unit=criterion['unit'], observed_at=obs.get('observed_at'),
                            source=obs.get('source', 'No evidence'),
                            rule=obs.get('rule', criterion['scoring_rule']),
                            verification='qualified' if qualified else
                            'context' if not criterion['category'] else
                            'missing' if not obs else 'stale or future' if not fresh else
                            'awaiting review' if not obs.get('reviewed') else 'unqualified')
    return metrics


def constraints_for(study, site, profile, property_record, now, zone=False):
    from api.engine import available, distance
    output = {}
    for key, definition in profile['constraints'].items():
        if zone and definition['scope'] == 'property':
            output[key] = dict(status='not_applicable', reason='Property-level condition', label=definition['label'])
            continue
        if key == 'buildability' and (property_record or site).get('transaction', study.get('transaction')) != 'land':
            output[key] = dict(status='not_applicable', reason='Development land condition', label=definition['label'])
            continue
        value = site.get('assessment_gates', {}).get(key) or site.get('gates', {}).get(key, {})
        value = value if isinstance(value, dict) else {}
        valid = (value.get('profile_id', profile['id']) == profile['id'] and value.get('evidence') and freshness(value.get('observed_at'), definition['max_age_days'], now))
        state = value.get('status') if valid else 'unresolved'
        if state not in ('pass', 'fail') and not (state == 'not_applicable' and definition['waivable']):
            state = 'unresolved'
        output[key] = dict(status=state, label=definition['label'],
                           reason=value.get('evidence') or 'Dated evidence required',
                           observed_at=value.get('observed_at'), reviewer=value.get('reviewer'))
    if zone:
        return output
    def check(key, label, actual, expected, predicate):
        output[key] = dict(status='not_applicable' if expected is None else
                           'unresolved' if actual is None else 'pass' if predicate(actual, expected) else 'fail',
                           label=label, actual=actual, required=expected)
    financial = site.get('assessment_financial', {})
    current_terms = financial if freshness(financial.get('observed_at'), 90, now) and financial.get('source') else {}
    terms = property_record or site
    transaction = terms.get('transaction') or current_terms.get('transaction')
    required = None if study.get('transaction') == 'flexible' else study.get('transaction')
    check('transaction', 'Transaction requirement', transaction, required, lambda a,b:a==b)
    dated_inventory = property_record if property_record and freshness(property_record.get('captured_at'),90,now) else {}
    quote = current_terms if current_terms.get('transaction') == transaction else {}
    if transaction == 'rent':
        ceiling, price = study.get('budget'), quote.get('monthly_rent')
        if price is None:
            price = dated_inventory.get('rent')
    else:
        ceiling, price = study.get('acquisition_budget'), quote.get('purchase_price')
        if price is None:
            price = dated_inventory.get('asking_price')
    listing_price = dated_inventory.get('rent' if transaction=='rent' else 'asking_price')
    if price is not None and listing_price is not None:
        price = max(price, listing_price)
    if transaction is None and (study.get('budget') is not None or study.get('acquisition_budget') is not None):
        ceiling, price = 'Resolve transaction to identify applicable ceiling', None
    check('price', 'Mandatory price ceiling (LKR)', price, ceiling, lambda a,b:a<=b)
    measurement = current_terms.get('measured_area_m2') if transaction and current_terms.get('transaction') == transaction else None
    measured_inventory = property_record if property_record and freshness(property_record.get('captured_at'),365,now) else {}
    terms_area = measurement if measurement is not None else (
        measured_inventory.get('land_area') or measured_inventory.get('area') if transaction == 'land'
        else measured_inventory.get('floor_area'))
    check('area', 'Minimum required area (m²)', terms_area, study.get('min_area'), lambda a,b:a>=b)
    centre = study.get('search_center')
    search_distance = distance(centre, site['coordinates']) if centre else None
    check('search_area', 'Search radius (m)', search_distance,
          study['search_radius_km']*1000 if centre else None, lambda a,b:a<=b)
    if property_record is not None:
        state = 'pass' if available(property_record, now) else (
            'fail' if property_record.get('status') in ('reserved','unavailable','failed') else 'unresolved')
        output['availability'] = dict(status=state, label='Current authorized listing availability',
                                      reason=property_record.get('evidence'), observed_at=property_record.get('verified_at'),
                                      valid_until=property_record.get('valid_until'))
    return output


def candidate_result(study, site, profile, properties, now, zone):
    metrics = observed_metrics(site, profile, now, study)
    weights = {entry['id']:entry['weight'] for entry in profile['criteria']}
    gates = constraints_for(study, site, profile, properties.get(site.get('inventory_id')), now, zone)
    if site.get('inventory_id') and site['inventory_id'] not in properties:
        gates['availability'] = dict(status='unresolved', label='Inventory record unavailable')
    covered = sum(weights[key] for key,value in metrics.items() if value['score'] is not None)
    score = sum(weights[k]*v['score'] for k,v in metrics.items() if v['score'] is not None) / covered if covered >= MIN_COVERAGE - 1e-9 else None
    categories = {}
    for key in CATEGORIES:
        category = [(e['weight'], metrics[e['id']]['score']) for e in profile['criteria'] if e['category'] == key]
        observed = sum(w for w,s in category if s is not None)
        categories[key] = dict(weight=profile['weights'][key], covered_weight=round(observed, 4),
                               score=round(sum(w*s for w,s in category if s is not None)/observed, 1) if observed else None)
    failed = [g['label'] for g in gates.values() if g['status']=='fail']
    unresolved = [g['label'] for g in gates.values() if g['status']=='unresolved']
    financial = site.get('assessment_financial')
    return dict(id=site['id'], label=site['label'], kind='area' if zone else 'property',
                coverage=round(covered, 2), score=round(score, 1) if score is not None else None,
                metrics=metrics, categories=categories, constraints=gates, blockers=failed, unknown_gates=unresolved,
                disposition='Not recommended on current evidence' if failed else 'Insufficient evidence' if score is None
                else 'Conditional option' if unresolved else 'Eligible for further investigation', rank=None,
                financial=dict(financial_summary(financial), inputs=financial,
                               current=freshness(financial['observed_at'],90,now)) if financial else None)


def evaluate(study, profile, properties, now=None, pois=None, geographic_inputs=None):
    from api.engine import compare_results, distance
    from api.geo import point_in_polygon
    now = now or datetime.now(timezone.utc)
    if geographic_inputs and 'current_score_proposal_hashes' in geographic_inputs:
        study = {**study, 'current_score_proposal_hashes': geographic_inputs['current_score_proposal_hashes']}
    weights = {entry['id']:entry['weight'] for entry in profile['criteria']}
    discovery = study['mode'] == 'DISCOVERY_NO_SITE'
    zones = [candidate_result(study, area, profile, properties, now, True) for area in study.get('areas', [])] if discovery else []
    sites = [candidate_result(study, site, profile, properties, now, False) for site in study['sites']
             if not discovery or site.get('inventory_id')]
    candidates = {site['id']:site for site in study['sites'] + study.get('areas', [])}
    if geographic_inputs is not None:
        for result in zones+sites:
            geographic_diagnostics(result,study,candidates[result['id']],profile,geographic_inputs)
    if pois is not None:
        competitor_points = [p for p in pois if p['category'] == profile['industry']]
        for result in zones+sites:
            site = candidates[result['id']]
            if result['kind']=='area':
                local = [p for p in competitor_points if point_in_polygon(p['coordinates'], site['geometry'])]
                if site.get('generated') and study.get('search_center'):
                    local = [p for p in local if distance(p['coordinates'], study['search_center'])<=study['search_radius_km']*1000]
            else:
                local = [p for p in competitor_points if distance(p['coordinates'],site['coordinates'])<=study['radius']]
            result['geographic_evidence'] = dict(observed_competitors=len(local) if competitor_points else None,
                sources=sorted({(p['source'],p['observed_at'],p['import_checksum']) for p in competitor_points}),
                coverage='Point snapshot completeness unknown' if competitor_points else 'No relevant sector point dataset',
                radius_m=study['radius'] if result['kind']=='property' else None)
            entry = approved_screen(study,site,profile) if result['kind']=='property' else None
            if entry:
                raw = entry['result']
                count = mapped_input(raw,'competitive_gap',profile['industry'])
                supporting = [source for source in raw['sources'] if profile['industry'] in source.get('categories', [])]
                if count is not None or supporting:
                    point_summary = result['geographic_evidence']
                    result['geographic_evidence'] = dict(observed_competitors=count if count is not None else
                        (0 if all(source['extent_contains_catchment'] for source in supporting) else None),
                        sources=[(source['attribution'],source['source_at'],source['checksum']) for source in supporting],
                        coverage='Reviewed mapped observations; completeness unknown; counts provide context',
                        radius_m=raw['radius_m'], geographic_review_id=entry['id'],
                        versions=[source['version'] for source in supporting],
                        legacy_point_summary=point_summary)
    ranking, sensitivity, eligible, comparable = compare_results(sites, weights)
    _, _, eligible_areas, comparable_areas = compare_results(zones, weights)
    shortlist = [r['id'] for r in sorted(eligible_areas, key=lambda r:-r['score'])[:3]
                 if comparable_areas or len(eligible_areas)==1]
    return dict(results=zones+sites, weights=weights, ranking=ranking, sensitivity=sensitivity,
                area_shortlist=shortlist, engine_version='assessment-framework-v1', profile_version=profile['id'],
                assessment_profile=profile, eligible_properties=[r['id'] for r in sorted(eligible, key=lambda r:-r['score'])]
                if comparable or len(eligible)==1 else [],
                limitations=['Profile weights are unvalidated business hypotheses.',
                             'Qualified coverage measures available weighted evidence and is not statistical confidence.',
                             'GN population and verification-priority scores are context only for this framework.',
                             'Location assessment does not forecast sales or profit. Obtain qualified legal, title and engineering advice.'])


GEOGRAPHIC_INPUTS = {
    'competitive_gap': 'industry',
    'road_access': 'roads',
    'pedestrian_transit': 'transit',
    'commercial_activity': 'businesses',
    'institutions_logistics': 'institutions',
    'physical_hazards': 'hazards',
    'population_context': 'census',
}
GEOGRAPHIC_RUBRICS = {
    'competitive_gap': ('pharmacy-competition-v1',
                        'Verify operating pharmacies and survey coverage, then document an independently observed unmet service need.'),
    'road_access': ('pharmacy-road-access-v1',
                    'Inspect the actual entrance, permitted turns, emergency access and customer access at representative times.'),
    'pedestrian_transit': ('pharmacy-transit-v1',
                           'Walk the route and confirm crossings, accessibility and current transit service.'),
}


def approved_screen(study, site, profile):
    entries = study.get('external_geodata', {})
    entry = entries.get(site['id']) or entries.get(site.get('inventory_id'))
    result = (entry or {}).get('result', {})
    if ((entry or {}).get('approval', {}).get('reviewer') and result.get('coordinates') == site.get('coordinates')
            and result.get('radius_m') == study['radius'] and result.get('industry') == profile['industry']):
        return entry
    return None


def mapped_input(result, key, industry):
    counts = result.get('observed_counts', {})
    if key == 'competitive_gap':
        return counts.get(industry)
    if key == 'road_access':
        return result.get('roads', {}).get('nearest_m')
    if key == 'pedestrian_transit':
        return result.get('roads', {}).get('nearest_transport_m')
    if key == 'commercial_activity':
        return {k:v for k,v in counts.items() if k in {'bank','office','grocery','retail','cafe','vehicle',industry}} or None
    if key == 'institutions_logistics':
        return {k:v for k,v in counts.items() if k in {'education','healthcare','office','transit'}} or None
    if key == 'physical_hazards':
        return {k:v for k,v in result.get('hazards', {}).items() if any(row.get('mapped_intersection') for row in v)} or None
    if key == 'population_context':
        return result.get('census', {}).get('estimate')
    return None


def geographic_rating_valid(entry, observation, criterion, study, profile, now):
    if not entry or observation.get('geographic_review_id') != entry.get('id'):
        return False
    result = entry['result']
    category = profile['industry'] if criterion['id']=='competitive_gap' else GEOGRAPHIC_INPUTS[criterion['id']]
    supporting = [s for s in result['sources'] if category in s.get('categories', [])]
    return (mapped_input(result,criterion['id'],profile['industry']) is not None and bool(supporting)
            and all(s.get('extent_contains_catchment') and not s.get('stale')
                    and freshness(s.get('source_at'),min(90,criterion['max_age_days']),now) for s in supporting))


def geographic_diagnostics(result, study, site, profile, inputs):
    entry = approved_screen(study, site, profile)
    pending = site['id'] in inputs['pending'] or site.get('inventory_id') in inputs['pending']
    for key, metric in result['metrics'].items():
        mapped = mapped_input(entry['result'], key, profile['industry']) if entry else None
        category = GEOGRAPHIC_INPUTS.get(key)
        categories = {
            'industry': {profile['industry']}, 'roads': {'roads'}, 'transit': {'transit'},
            'businesses': {'bank','office','grocery','retail','cafe','vehicle',profile['industry']},
            'institutions': {'education','healthcare','office','transit'},
            'hazards': {'flood','landslide'}, 'census': set(),
        }.get(category,set())
        if metric['score'] is not None:
            state = 'Approved evidence ready for scoring'
        elif metric['verification'] == 'awaiting review' or (category and pending and mapped is None):
            state = 'Data awaiting analyst review'
        elif metric['raw'] is not None or mapped is not None:
            state = 'Data available but not qualified'
        elif categories.intersection(inputs['categories']) and not entry:
            state = 'Data imported but not linked'
        else:
            state = 'No data available'
        metric['evidence_state'] = state
        if mapped is not None:
            metric['mapped_observation'] = mapped
            if metric['score'] is None:
                metric['qualification_note'] = (GEOGRAPHIC_RUBRICS[key][1] if key in GEOGRAPHIC_RUBRICS
                                                else 'Review the indicator-specific field evidence before scoring.')
