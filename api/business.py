"""Private client projects and read-only study readiness."""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from api import assessment, engine, research_tasks

LEADS = ('NEW','CONTACTED','QUALIFIED','PROPOSAL_SENT','WON','LOST')
TRANSITIONS = {
    'LEAD': ('SCOPING','CANCELLED'),
    'SCOPING': ('LEAD','AWAITING_APPROVAL','CANCELLED'),
    'AWAITING_APPROVAL': ('SCOPING','ACTIVE','CANCELLED'),
    'ACTIVE': ('DATA_COLLECTION','ANALYSIS','CANCELLED'),
    'DATA_COLLECTION': ('ANALYSIS','CANCELLED'),
    'ANALYSIS': ('DATA_COLLECTION','IN_REVIEW','CANCELLED'),
    'IN_REVIEW': ('ANALYSIS','DATA_COLLECTION','CANCELLED'),
    'READY_FOR_DELIVERY': (), 'DELIVERED': (), 'CLOSED': (), 'CANCELLED': (),
}
PACKAGES = ('AREA_SCREENING','SITE_ASSESSMENT','SITE_COMPARISON','LOCATION_DISCOVERY','CUSTOM_RESEARCH')
INDUSTRIES = set(assessment.INDUSTRIES) | engine.PROFILES.keys()


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)

    @field_validator('industry', check_fields=False)
    @classmethod
    def industry_exists(cls, value):
        if value not in INDUSTRIES:
            raise ValueError('Choose a supported industry')
        return value


class Client(Input):
    name: str = Field(min_length=2,max_length=180)
    contact: str = Field(default='',max_length=150)
    phone: str = Field(default='',max_length=64)
    email: str = Field(default='',max_length=254,pattern=r'^$|^[^\s@]+@[^\s@]+\.[^\s@]+$')
    industry: str
    district: str = Field(default='',max_length=100)
    town: str = Field(default='',max_length=100)
    customer_type: Literal['individual','SME','enterprise']='individual'
    lead_source: str = Field(default='',max_length=200)
    lead_status: Literal['NEW','CONTACTED','QUALIFIED','PROPOSAL_SENT','WON','LOST']='NEW'
    notes: str = Field(default='',max_length=3000)


class Project(Input):
    client_id: str = Field(min_length=1,max_length=80)
    name: str = Field(min_length=3,max_length=180)
    industry: str
    package: Literal['AREA_SCREENING','SITE_ASSESSMENT','SITE_COMPARISON','LOCATION_DISCOVERY','CUSTOM_RESEARCH']
    workflow: Literal['KNOWN_LOCATION','DISCOVERY']
    district: str = Field(default='',max_length=100)
    town: str = Field(default='',max_length=100)
    requested_completion: date | None = None
    agreed_delivery: date | None = None
    scope: str = Field(default='',max_length=4000)
    exclusions: str = Field(default='',max_length=3000)
    quoted_fee: Decimal | None = Field(default=None,ge=0,max_digits=14,decimal_places=2)
    objective: str = Field(default='',max_length=2000)
    branch: Literal['new','existing','unspecified']='unspecified'
    access: str = Field(default='',max_length=1000)
    parking: str = Field(default='',max_length=1000)
    utilities: str = Field(default='',max_length=1000)
    facilities: str = Field(default='',max_length=1000)
    requirements_notes: str = Field(default='',max_length=3000)


class Link(Input):
    study_id: str = Field(min_length=1,max_length=80)


class Transition(Input):
    status: str = Field(min_length=1,max_length=40)


def invalid(message):
    raise HTTPException(422,message)


def industry_for(study):
    return (study.get('assessment_profile') or {}).get('industry',study['sector'])


def validate_package(body):
    if ((body.package=='LOCATION_DISCOVERY' and body.workflow!='DISCOVERY')
            or (body.package in ('SITE_ASSESSMENT','SITE_COMPARISON') and body.workflow!='KNOWN_LOCATION')):
        invalid('Service package and decision workflow are incompatible')


def matching(project, study):
    discovery = study['mode']=='DISCOVERY_NO_SITE'
    if discovery != (project['workflow']=='DISCOVERY') or industry_for(study)!=project['industry']:
        invalid('Study industry and decision workflow must match the project')
    required = {'SITE_ASSESSMENT':'KNOWN_SITE_SINGLE','SITE_COMPARISON':'KNOWN_SITE_COMPARE',
                'LOCATION_DISCOVERY':'DISCOVERY_NO_SITE'}.get(project['package'])
    if required and required!=study['mode']:
        invalid('Study mode does not match the selected service package')


def readiness(study, inventory, points, geographic_inputs, population, now):
    profile = study.get('assessment_profile')
    if study.get('discovery_stale'):
        return dict(study_id=study['id'],title=study['title'],profile_version=(profile or {}).get('id','Legacy'),
                    candidates=[],minimum_coverage=assessment.MIN_COVERAGE,
                    next_action='Search requirements changed. Run automatic discovery again.')
    if profile:
        run = assessment.evaluate(study,profile,inventory,now,points,geographic_inputs)
        definitions = {row['id']:row for row in profile['criteria']}
    else:
        run = engine.evaluate(study,points,population_evidence=population)
        definitions = {}
    sites = {row['id']:row for row in study['sites']+study.get('areas',[])}
    candidates = []
    for result in run['results']:
        site = sites[result['id']]
        entry = assessment.approved_screen(study,site,profile) if profile else None
        sources = [{k:source.get(k) for k in ('version','publisher','source_at','license','extent_contains_catchment','stale')}
                   for source in (entry or {}).get('result',{}).get('sources',[])]
        for source, original in zip(sources,(entry or {}).get('result',{}).get('sources',[])):
            source['stale'] = bool(source['stale']) or not assessment.freshness(
                source['source_at'],90 if original.get('kind')=='osm' else 365,now)
        factors = []
        for key, metric in result['metrics'].items():
            definition = definitions.get(key,{})
            state = metric.get('evidence_state')
            if definition.get('scope')=='property' and result['kind']=='area':
                state = 'Irrelevant to an area candidate'
            elif metric.get('verification')=='stale or future':
                state = 'Outdated or invalid observation date'
            elif metric.get('score') is not None:
                state = 'Qualified'
            elif state is None:
                state = 'Available but not qualified' if metric.get('raw') is not None else 'Missing'
            factors.append(dict(id=key,label=definition.get('label',key.replace('_',' ').title()),
                                weight=run['weights'][key],state=state,observed_at=metric.get('observed_at'),
                                source=metric.get('source'),next_action=None if metric.get('score') is not None
                                or state.startswith('Irrelevant') or (key=='population_context' and metric.get('mapped_observation') is not None)
                                else metric.get('qualification_note')
                                or definition.get('required_source','Collect and review comparable dated evidence')))
        constraints = [dict(id=key,label=value['label'],status=value['status'])
                       for key,value in result.get('constraints',{}).items()]
        if not constraints:
            constraints = [dict(id=key,label=key,status=status) for keys,status in
                           ((result['blockers'],'fail'),(result['unknown_gates'],'unresolved')) for key in keys]
        candidates.append(dict(id=result['id'],label=result['label'],coverage=result['coverage'],
                               scoring_allowed=result['score'] is not None,blockers=result['blockers'],
                               unresolved=result['unknown_gates'],factors=factors,sources=sources,constraints=constraints,
                               geographic_note=('Reviewed context found. Check extent, age and reuse terms.'
                                                if sources else 'No matching reviewed geographic screen linked')))
    return dict(study_id=study['id'],title=study['title'],profile_version=run['profile_version'],
                candidates=candidates,minimum_coverage=assessment.MIN_COVERAGE,
                next_action=None if candidates else 'Add a candidate or run discovery before checking candidate evidence.')


def install(app, auth, rows, get, save, audit, serialized, readiness_inputs, db_path):
    router = APIRouter(prefix='/api/v1',dependencies=[Depends(auth)])

    def persist(kind, data, original=None):
        now = datetime.now(timezone.utc).isoformat()
        record = save(kind,{**(original or {}),**data,'updated_at':now,
                            'created_at':original['created_at'] if original else now})
        audit(f"{kind}.{'updated' if original else 'created'}",record['id'])
        return record

    @router.get('/clients')
    def clients(q: str = Query('',max_length=200)):
        query = q.casefold().strip()
        return [client for client in rows('clients') if query in ' '.join(
            client[key] for key in ('name','contact','email','phone','district','town','lead_status')).casefold()]

    @router.post('/clients',status_code=201)
    @serialized
    def create_client(body: Client):
        return persist('clients',body.model_dump(mode='json'))

    @router.get('/clients/{identifier}')
    def client_detail(identifier: str):
        return dict(get('clients',identifier),
                    projects=[p for p in rows('projects') if p['client_id']==identifier])

    @router.put('/clients/{identifier}')
    @serialized
    def update_client(identifier: str, body: Client):
        return persist('clients',body.model_dump(mode='json'),get('clients',identifier))

    @router.get('/projects')
    def projects(client_id: str | None = None):
        return [project for project in rows('projects') if not client_id or project['client_id']==client_id]

    @router.post('/projects',status_code=201)
    @serialized
    def create_project(body: Project):
        get('clients',body.client_id)
        validate_package(body)
        return persist('projects',dict(body.model_dump(mode='json'),status='LEAD',study_ids=[],
                                       payment_status='UNTRACKED'))

    @router.get('/projects/{identifier}')
    def project_detail(identifier: str):
        return get('projects',identifier)

    @router.put('/projects/{identifier}')
    @serialized
    def update_project(identifier: str, body: Project):
        project = get('projects',identifier)
        get('clients',body.client_id)
        if body.client_id!=project['client_id'] and project['study_ids']:
            invalid('A linked project cannot be moved to another client')
        data = body.model_dump(mode='json')
        validate_package(body)
        for study_id in project['study_ids']:
            matching(data,get('studies',study_id))
        return persist('projects',data,project)

    @router.post('/projects/{identifier}/studies')
    @serialized
    def link_study(identifier: str, body: Link):
        project = get('projects',identifier)
        study = get('studies',body.study_id)
        matching(project,study)
        if project['status']=='CANCELLED':
            invalid('A cancelled project cannot link a study')
        if body.study_id in project['study_ids']:
            return project
        if any(body.study_id in p['study_ids'] for p in rows('projects')):
            invalid('Study already belongs to another project')
        saved = persist('projects',{'study_ids':[*project['study_ids'],body.study_id]},project)
        audit('projects.study_linked',identifier,{'study_id':body.study_id})
        return saved

    @router.put('/projects/{identifier}/status')
    @serialized
    def change_status(identifier: str, body: Transition):
        project = get('projects',identifier)
        state = project['status']
        if body.status in {'READY_FOR_DELIVERY','DELIVERED','CLOSED'}:
            invalid('Delivery requires the future report-version and limitations-acknowledgement workflow')
        if body.status not in TRANSITIONS[state]:
            invalid('Project status transition is unavailable')
        if body.status in {'ACTIVE','DATA_COLLECTION','ANALYSIS','IN_REVIEW'} and not project['study_ids']:
            invalid('Link a location study before starting work')
        return persist('projects',{'status':body.status},project)

    @router.get('/projects/{identifier}/readiness')
    def project_readiness(identifier: str):
        project = get('projects',identifier)
        now = datetime.now(timezone.utc)
        studies = []
        for study_id in project['study_ids']:
            study = get('studies',study_id)
            try:
                matching(project,study)
            except HTTPException as error:
                studies.append(dict(study_id=study_id,title=study['title'],profile_version='Study configuration changed',
                                    minimum_coverage=assessment.MIN_COVERAGE,candidates=[],next_action=error.detail))
            else:
                studies.append(readiness(study,*readiness_inputs(study),now))
        return dict(project_id=identifier,checked_at=now.isoformat(),studies=studies,
                    next_action=None if studies else 'Link an existing study to check its evidence.')

    research_tasks.install(router,db_path,get,rows,audit,serialized,project_readiness)
    app.include_router(router)
