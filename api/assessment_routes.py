"""Analyst controls for the opt-in assessment framework."""
from datetime import datetime, timezone
from uuid import uuid4
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from api import assessment
from api.engine import available, distance

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Money = Annotated[float, Field(ge=0, le=1_000_000_000_000)]
Measurement = Annotated[float, Field(gt=0, le=1_000_000_000)]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class ProfileRevision(Input):
    parent: Text
    label: Text
    rationale: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1000)]
    weights: dict[str, Annotated[int, Field(strict=True, ge=0, le=100)]]


class Assignment(Input):
    profile_id: Text | None


class Evidence(Input):
    indicator_id: Text
    value: Text
    score: Annotated[float, Field(ge=0, le=100)] | None = None
    source: Text
    observed_at: datetime
    rule: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=1000)]
    reviewer: Text | None = None
    reviewed: bool = False
    geographic_review_id: Text | None = None
    geographic_rubric: Text | None = None
    field_findings: Annotated[str, StringConstraints(strip_whitespace=True,min_length=15,max_length=1000)] | None = None
    source_scope_review: Annotated[str, StringConstraints(strip_whitespace=True,min_length=15,max_length=1000)] | None = None


class Gate(Input):
    status: Literal['pass','fail','unresolved','not_applicable']
    evidence: Text | None = None
    observed_at: datetime | None = None
    reviewer: Text | None = None


class Financial(Input):
    monthly_rent: Money | None = None
    monthly_operating: Money | None = None
    deposit: Money | None = None
    setup: Money | None = None
    purchase_price: Money | None = None
    measured_area_m2: Measurement | None = None
    transaction: Literal['rent','buy','land'] | None = None
    source: Text
    observed_at: datetime


class InventoryLink(Input):
    property_id: Text


def reject(message):
    raise HTTPException(422, message)


def past(value):
    if value.tzinfo is None or value > datetime.now(timezone.utc):
        reject('Use a past timezone-aware observation date')


def candidate(study, identifier):
    for item in study['sites'] + study.get('areas', []):
        if item['id'] == identifier:
            return item
    raise HTTPException(404, 'Candidate not found')


def inputs_for(study, properties):
    identifiers = {site.get('inventory_id') for site in study['sites']} - {None}
    return {p['id']: p for p in properties if p['id'] in identifiers}


def install(app, auth, rows, get, save, audit, serialized, reset_study):
    router = APIRouter(prefix='/api/v1', dependencies=[Depends(auth)])

    def profile_list():
        return assessment.profiles() + rows('assessment_profiles')

    def lookup(identifier):
        for profile in profile_list():
            if profile['id'] == identifier:
                return profile
        raise HTTPException(404, 'Assessment profile version not found')

    def configured(identifier):
        study = get('studies', identifier)
        if not study.get('assessment_profile'):
            reject('Select a versioned assessment profile for this study first')
        return study

    @router.get('/assessment/profiles')
    def profiles():
        return profile_list()

    @router.post('/assessment/profiles')
    @serialized
    def revision(body: ProfileRevision):
        parent = lookup(body.parent)
        try:
            profile = assessment.build_profile(parent['industry'], identifier=f"{parent['industry']}-{uuid4()}",
                                               label=body.label, weights=body.weights, rationale=body.rationale,
                                               parent=parent['id'])
        except ValueError as error:
            reject(str(error))
        profile['created_at'] = datetime.now(timezone.utc).isoformat()
        save('assessment_profiles', profile)
        audit('assessment.profile_created', profile['id'], {'parent':parent['id'], 'rationale':body.rationale})
        return profile

    @router.put('/studies/{identifier}/assessment/profile')
    @serialized
    def assign(identifier: str, body: Assignment):
        study = get('studies', identifier)
        previous_industry = (study.get('assessment_profile') or {}).get('industry',study['sector'])
        if body.profile_id:
            study['assessment_profile'] = lookup(body.profile_id)
        else:
            if any(site.get('inventory_id') for site in study['sites']):
                reject('Remove linked inventory candidates before returning to the legacy profile')
            study.pop('assessment_profile', None)
        industry = (study.get('assessment_profile') or {}).get('industry',study['sector'])
        if previous_industry!=industry and any(area.get('generated') for area in study.get('areas', [])):
            study['discovery_stale']=True
        return reset_study(study, 'assessment.profile_selected', {'profile_id':body.profile_id})

    @router.post('/studies/{identifier}/assessment/{site_id}/evidence')
    @serialized
    def record_evidence(identifier: str, site_id: str, body: Evidence):
        study = configured(identifier)
        site = candidate(study, site_id)
        profile = study['assessment_profile']
        info = next((entry for entry in profile['criteria'] if entry['id']==body.indicator_id), None)
        if info is None or (site.get('geometry') and info['scope']=='property'):
            reject('Indicator is unavailable for this industry profile')
        past(body.observed_at)
        if (not info['category'] and body.score is not None) or (body.reviewed and (not body.reviewer or (info['weight'] and body.score is None))):
            reject('Context indicators take no score; reviewed weighted evidence needs a score and reviewer')
        obs = dict(body.model_dump(mode='json'), profile_id=profile['id'])
        if body.geographic_review_id or body.geographic_rubric or body.field_findings or body.source_scope_review:
            rubric = assessment.GEOGRAPHIC_RUBRICS.get(body.indicator_id)
            entry = assessment.approved_screen(study,site,profile)
            if not rubric or profile['industry'] != 'pharmacy' or body.geographic_rubric != rubric[0]:
                reject('Select an applicable industry rubric for geographic evidence')
            if not body.field_findings or not body.source_scope_review:
                reject('Record independent field findings and survey coverage limitations')
            if body.score is not None and body.score not in (0,25,50,75,100):
                reject('Use a documented anchored rating of 0, 25, 50, 75 or 100')
            if not assessment.geographic_rating_valid(entry,obs,info,study,profile,datetime.now(timezone.utc)):
                reject('An approved matching, fresh geographic screen with relevant coverage is required')
            obs['geographic_source_versions'] = [source['version'] for source in entry['result']['sources']]
            obs['rule'] = f"{rubric[0]} | {body.rule}"
        previous = site.setdefault('assessment_observations', {}).get(body.indicator_id)
        site['assessment_observations'][body.indicator_id] = obs
        save('evidence_items', {'study_id':identifier, 'candidate_id':site_id, **obs,
                                'recorded_at':datetime.now(timezone.utc).isoformat()})
        return reset_study(study, 'assessment.evidence_recorded', {'candidate_id':site_id,'before':previous,'after':obs})

    @router.put('/studies/{identifier}/assessment/{site_id}/gates')
    @serialized
    def record_gates(identifier: str, site_id: str, body: dict[str, Gate]):
        study = configured(identifier)
        site = candidate(study, site_id)
        profile = study['assessment_profile']
        for key, value in body.items():
            definition = profile['constraints'].get(key)
            if definition is None or (site.get('geometry') and definition['scope']=='property'):
                reject('Constraint is not applicable to this candidate')
            if value.status=='not_applicable' and not definition['waivable']:
                reject('This mandatory condition cannot be waived')
            if value.status!='unresolved' and not (value.evidence and value.observed_at and value.reviewer):
                reject('A dated finding and reviewer are required')
            if value.observed_at:
                past(value.observed_at)
        updated = {key:dict(value.model_dump(mode='json'),profile_id=profile['id']) for key,value in body.items()}
        site.setdefault('assessment_gates', {}).update(updated)
        return reset_study(study, 'assessment.gates_reviewed', {'candidate_id':site_id,'findings':updated})

    @router.put('/studies/{identifier}/assessment/{site_id}/financial')
    @serialized
    def record_finances(identifier: str, site_id: str, body: Financial):
        study = configured(identifier)
        site = candidate(study, site_id)
        if site.get('geometry'):
            reject('Financial inputs require a property candidate')
        past(body.observed_at)
        site['assessment_financial'] = body.model_dump(mode='json')
        return reset_study(study, 'assessment.finances_recorded', {'candidate_id':site_id,'inputs':site['assessment_financial']})

    @router.get('/studies/{identifier}/assessment/inventory')
    def inventory(identifier: str, transaction: Literal['rent','buy','land'] | None = None,
                  locality: str = Query('', max_length=150), market_area: bool = True,
                  use_budget: bool = False, minimum_area: bool = False,
                  availability_since: datetime | None = None, industry_fit: bool = False,
                  reviewing: bool = False, access: bool = False, parking: bool = False,
                  utilities: bool = False, planning: bool = False):
        study = configured(identifier)
        profile = study['assessment_profile']
        reviews = {r['property_id']:r for r in rows('match_reviews') if r['study_id']==identifier}
        linked = {site['inventory_id']:site for site in study['sites'] if site.get('inventory_id')}
        query = locality.casefold().strip()
        now = datetime.now(timezone.utc)
        out = dict(confirmed=[], unverified=[], expired=[], unavailable=[])
        if availability_since:
            past(availability_since)
        for prop in rows('properties'):
            if transaction and prop['transaction']!=transaction:
                continue
            if query and query not in ' '.join(str(prop.get(k) or '') for k in ('label','district','town')).casefold():
                continue
            centre = study.get('search_center')
            if market_area and centre and distance(centre, prop['coordinates']) > study['search_radius_km']*1000:
                continue
            if availability_since and not prop.get('verified_at'):
                continue
            if availability_since and datetime.fromisoformat(prop['verified_at']) < availability_since:
                continue
            if industry_fit and profile['industry'] not in prop.get('intended_industries', []):
                continue
            review = reviews.get(prop['id'])
            candidate_row = linked.get(prop['id'], {'coordinates':prop['coordinates'],'assessment_gates':{}})
            filters = assessment.constraints_for(study, candidate_row, profile, prop, now)
            evidence_gates = dict((review or {}).get('gates', {}), **candidate_row.get('assessment_gates', {}))
            if reviewing and not (review or candidate_row.get('assessment_gates')):
                continue
            if any(enabled and not (evidence_gates.get(key, {}).get('status')=='pass'
                                   and evidence_gates[key].get('evidence')
                                   and assessment.freshness(evidence_gates[key].get('observed_at'),
                                                            profile['constraints'][key]['max_age_days'], now))
                   for key, enabled in [('access',access),('parking',parking),('utilities',utilities),('permissions',planning)]):
                continue
            if (use_budget and filters['price']['status'] not in {'pass','not_applicable'}
                    or minimum_area and filters['area']['status'] not in {'pass','not_applicable'}):
                continue
            group = ('confirmed' if available(prop, now) else 'expired' if prop.get('status')=='verified'
                     else 'unavailable' if prop.get('status') in {'failed','reserved','unavailable'} else 'unverified')
            out[group].append({**prop,'linked':prop['id'] in linked,'study_review':bool(review or candidate_row.get('assessment_gates')),
                               'eligibility':{key:filters[key]['status'] for key in ('transaction','price','area','search_area','availability')}})
        return out

    @router.post('/studies/{identifier}/assessment/inventory')
    @serialized
    def link(identifier: str, body: InventoryLink):
        study = configured(identifier)
        prop = get('properties', body.property_id)
        if any(site.get('inventory_id') == body.property_id for site in study['sites']):
            reject('This property is already linked')
        limit = 1 if study['mode']=='KNOWN_SITE_SINGLE' else 5
        if len(study['sites'])>=limit:
            reject(f'This study allows up to {limit} property candidates')
        study['sites'].append(dict(id=str(uuid4()), label=prop['label'], coordinates=prop['coordinates'],
                                   inventory_id=prop['id'], rent=prop.get('rent'), gates={}, observations={}))
        return reset_study(study, 'assessment.inventory_linked', {'property_id':prop['id']})

    @router.delete('/studies/{identifier}/assessment/inventory/{site_id}')
    @serialized
    def unlink(identifier: str, site_id: str):
        study = configured(identifier)
        site = candidate(study, site_id)
        if not site.get('inventory_id'):
            reject('Only inventory links can be removed here')
        study['sites'].remove(site)
        study.get('population_catchments', {}).pop(site_id, None)
        study.get('external_geodata', {}).pop(site_id, None)
        return reset_study(study, 'assessment.inventory_unlinked', {'candidate_id':site_id,'property_id':site['inventory_id']})

    app.include_router(router)
