import base64, binascii, hashlib, json, os, secrets, sqlite3, uuid
from collections import defaultdict, deque
from contextlib import contextmanager
from functools import wraps
from threading import Lock, RLock
from time import monotonic
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from api import assessment, geodata, score_proposals
from api.business import install as install_business_routes
from api.geodata_routes import install as install_geodata_routes
from api.assessment_routes import install as install_assessment_routes, inputs_for as assessment_inputs
from api.engine import evaluate, available, GATES, gate_status, distance
from api.gn_boundaries import database as gn_database
from api.gn_catchment import get_run as get_catchment, is_fresh as catchment_is_fresh
from api.gn_routes import install as install_gn_routes
from api.gn_study import evidence_for_study
from api.discovery import CATEGORIES, TOWN_CENTERS, context as discovery_context, discover, selected_sources, source_points
ROOT = Path(__file__).resolve().parent.parent
STORAGE = Path(os.environ.get('BRANCHGAP_STORAGE',ROOT))
DB = Path(os.environ.get('BRANCHGAP_DB', STORAGE/'data/branchgap.sqlite'))
DB.parent.mkdir(parents=True, exist_ok=True)
TOKEN = os.environ.get('BRANCHGAP_TOKEN') or secrets.token_urlsafe(24)
app = FastAPI(title='BranchGap', version='0.1.0')

@contextmanager
def conn():
    c=sqlite3.connect(DB, timeout=15)
    try:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT PRIMARY KEY, tenant TEXT, body TEXT)')
        c.execute('CREATE INDEX IF NOT EXISTS records_kind ON records(kind,tenant)')
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def save(kind, body, tenant='local'):
    body.setdefault('id', str(uuid.uuid4()))
    with conn() as c: c.execute('INSERT OR REPLACE INTO records VALUES (?,?,?,?)',(kind,body['id'],tenant,json.dumps(body)))
    return body

def rows(kind):
    with conn() as c: return [json.loads(r[0]) for r in c.execute('SELECT body FROM records WHERE kind=? AND tenant=? ORDER BY rowid',(kind,'local'))]

def get(kind, id):
    return next((x for x in rows(kind) if x['id']==id), None) or fail(404,'Record not found')

def fail(code,msg): raise HTTPException(code,msg)
def audit(action, ref, details=None): save('audit',{'action':action,'ref':ref,'details':details,'at':datetime.now(timezone.utc).isoformat()})
attempts = defaultdict(deque)
auth_lock = Lock()
mutation_lock = RLock()

def serialized(function):
    """Serialize read-modify-write operations in this one-process local service."""
    @wraps(function)
    def wrapped(*args,**kwargs):
        with mutation_lock: return function(*args,**kwargs)
    return wrapped
def auth(request:Request):
    address = request.client.host if request.client else 'local'
    with auth_lock:
        history = attempts[address]
        while history and history[0] < monotonic()-60: history.popleft()
        if len(history)>=15: fail(429,'Too many failed access attempts; retry in a minute')
        if not secrets.compare_digest(request.headers.get('X-API-Key','').encode(),TOKEN.encode()):
            history.append(monotonic())
            fail(401,'Analyst access key required')

class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)

class Study(Model):
    title:str=Field(min_length=3,max_length=180)
    client:str=Field(default='',max_length=180)
    sector:Literal['pharmacy','retail','hardware','grocery','cafe']='pharmacy'
    mode:Literal['KNOWN_SITE_SINGLE','KNOWN_SITE_COMPARE','DISCOVERY_NO_SITE']
    scope:str=Field(default='Kurunegala',min_length=2,max_length=200)
    radius:int=Field(default=500,ge=100,le=10000)
    budget:float|None=Field(default=None,gt=0)
    acquisition_budget:float|None=Field(default=None,gt=0)
    transaction:Literal['rent','buy','land','flexible']='rent'
    min_area:float|None=Field(default=None,gt=0)
    search_center:list[float]|None=None
    search_radius_km:float=Field(default=10,gt=0,le=200)
    @field_validator('search_center')
    @classmethod
    def center(cls,v): return Site.coords(v) if v is not None else v

class Site(Model):
    label:str=Field(min_length=2,max_length=150)
    coordinates:list[float]=Field(min_length=2,max_length=2)
    rent:float|None=Field(default=None,ge=0)
    @field_validator('coordinates')
    @classmethod
    def coords(cls,v):
        if len(v)!=2 or not (79<=v[0]<=82.5 and 5.8<=v[1]<=10): raise ValueError('Coordinates must be in Sri Lanka [longitude, latitude]')
        return v

class Area(Model):
    label:str=Field(min_length=2,max_length=150)
    level:Literal['town','zone']='town'
    geometry:dict
    source:str=Field(min_length=3,max_length=1000)
    observed_at:datetime
    @field_validator('geometry')
    @classmethod
    def polygon(cls,v):
        from api.geo import validate_polygon
        return validate_polygon(v)
    @field_validator('observed_at')
    @classmethod
    def date(cls,v): return Observation.date(v)

class Observation(Model):
    factor:Literal['demand','access','cost','risk']
    value:str=Field(min_length=1,max_length=1000)
    score:float=Field(ge=0,le=100)
    source:str=Field(min_length=3,max_length=1000)
    observed_at:datetime
    rule:str=Field(min_length=8,max_length=1000)
    verification:Literal['verified','unverified']='unverified'
    @field_validator('observed_at')
    @classmethod
    def date(cls,v):
        if v.tzinfo is None or v>datetime.now(timezone.utc): raise ValueError('Use a past timezone-aware observation time')
        return v

class Property(Site):
    source:str=Field(min_length=3,max_length=1000)
    transaction:Literal['rent','buy','land']='rent'
    area:float=Field(gt=0)
    district:str=Field(default='',max_length=100)
    town:str=Field(default='',max_length=100)
    floor_area:float|None=Field(default=None,gt=0)
    land_area:float|None=Field(default=None,gt=0)
    intended_industries:list[str]=Field(default_factory=list,max_length=11)
    usage_rights:str=Field(min_length=3,max_length=1000)
    asking_price:float|None=Field(default=None,ge=0)
    deposit:float|None=Field(default=None,ge=0)
    fitout:float|None=Field(default=None,ge=0)

class Check(Model):
    status:Literal['verified','advertised','reserved','unavailable','failed']
    evidence:str=Field(min_length=5,max_length=2000)
    method:Literal['owner confirmation','authorized agent confirmation']
    verified_at:datetime
    ttl_days:int=Field(default=7,ge=1,le=30)
    @field_validator('verified_at')
    @classmethod
    def date(cls,v): return Observation.date(v)

class Gate(Model):
    status:Literal['pass','fail','unknown']='unknown'
    evidence:str=Field(default='',max_length=2000)
    observed_at:datetime|None=None
    @field_validator('observed_at')
    @classmethod
    def date(cls,v): return Observation.date(v) if v is not None else v

class StudySignoff(Model):
    analyst:str=Field(min_length=1,max_length=150)
    recommendation:str=Field(min_length=10,max_length=2000)


class PopulationAttachment(Model):
    calculation_id: str = Field(min_length=1, max_length=100)


class PopulationSetting(Model):
    weight: int = Field(ge=1, le=20)
    minimum: int = Field(ge=0, le=2**63-1)
    maximum: int = Field(ge=0, le=2**63-1)
    rationale: str = Field(min_length=10, max_length=1000)


class MatchReview(Model):
    gates:dict[str,Gate]
    rationale:str=Field(min_length=10,max_length=2000)

class DiscoveryRequest(Model):
    cell_size_m:int=Field(default=1000,ge=250,le=5000)
    max_results:int=Field(default=5,ge=1,le=10)

class DataPoint(Site):
    category:str
    source:str=Field(min_length=3,max_length=1000)
    license:str=Field(min_length=3,max_length=1000)
    observed_at:datetime
    @field_validator('category')
    @classmethod
    def category_value(cls,v):
        if v not in CATEGORIES: raise ValueError('Unsupported dataset category')
        return v
    @field_validator('observed_at')
    @classmethod
    def date(cls,v): return Observation.date(v)

def valid_gates(gates):
    if any(k not in (*GATES,'operations','affordability','buildability') for k in gates): fail(422,'Invalid hard constraint')
    for value in gates.values():
        if value.status!='unknown' and (not value.evidence or not value.observed_at):
            fail(422,'Pass/fail constraints require dated evidence')

@app.middleware('http')
async def guard(request,call_next):
    if request.url.hostname not in {'localhost','127.0.0.1','testserver'}:
        return Response('Local installation only',status_code=400)
    try:
        if int(request.headers.get('content-length','0'))>5_000_000: return Response('Upload exceeds 5 MB',status_code=413)
    except ValueError:
        return Response('Invalid content length',status_code=400)
    if request.method in {'POST','PUT','PATCH'}:
        chunks=bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks)>5_000_000: return Response('Upload exceeds 5 MB',status_code=413)
        request._body=bytes(chunks)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    # Browser tile providers require an honest Referer. Only send the origin
    # cross-origin, so private paths and query strings are not disclosed.
    response.headers['Referrer-Policy']='strict-origin-when-cross-origin'
    response.headers['Cache-Control']='no-store' if request.url.path.startswith('/api') else 'no-cache'
    return response

@app.get('/api/v1/health')
def health(): return {'status':'ok','deployment':'local single analyst prototype'}
@app.get('/api/v1/workspace',dependencies=[Depends(auth)])
def workspace():
    result={k:rows(k) for k in ['studies','properties','audit']}
    result['imports']=[{k:v for k,v in i.items() if k!='points'} for i in rows('imports')]
    result['population_datasets']=rows('population_datasets')
    result['reports']=[{k:v for k,v in r.items() if k!='snapshot'} for r in rows('reports')]
    return result
@app.get('/api/v1/population/datasets/{dataset_id}/rows',dependencies=[Depends(auth)])
def population_source_rows(dataset_id:str,sheet:int=0,offset:int=0,limit:int=50):
    dataset=get('population_datasets',dataset_id)
    if sheet<0 or offset<0 or not 1<=limit<=200: fail(422,'Invalid page bounds')
    content=json.loads((STORAGE/'data/raw'/f"{dataset['checksum']}.population.json").read_text())
    if sheet>=len(content['tables']): fail(404,'Sheet not found')
    table=content['tables'][sheet]
    return {'sheet':table['sheet'],'total':len(table['rows']),'items':table['rows'][offset:offset+limit]}

@app.get('/api/v1/population',dependencies=[Depends(auth)])
def population(q:str='',offset:int=0,limit:int=50):
    if len(q)>200 or offset<0 or not 1<=limit<=200: fail(422,'Invalid search bounds')
    matches=[]
    for dataset in rows('population_datasets'):
        if not dataset.get('gn_records'): continue
        content=json.loads((STORAGE/'data/raw'/f"{dataset['checksum']}.population.json").read_text())
        for record in content['records']:
            if q.casefold() in ' '.join(str(v) for v in record.values()).casefold():
                matches.append({**record,'dataset_id':dataset['id'],'reference_year':dataset['reference_year']})
    return {'items':matches[offset:offset+limit],'total':len(matches),'limitations':'GN administrative totals, not site catchment populations; unverified source.'}

@app.post('/api/v1/studies',dependencies=[Depends(auth)])
def create_study(body:Study):
    s=save('studies',{**body.model_dump(),'sites':[],'areas':[],'state':'draft','created_at':datetime.now(timezone.utc).isoformat()}); audit('study.created',s['id']); return s
@app.get('/api/v1/studies',dependencies=[Depends(auth)])
def studies(): return rows('studies')
@app.get('/api/v1/studies/{id}',dependencies=[Depends(auth)])
def study(id:str): return get('studies',id)
@app.post('/api/v1/studies/{id}/sites',dependencies=[Depends(auth)])
@serialized
def add_site(id:str,body:Site):
    s=get('studies',id); limit=1 if s['mode']=='KNOWN_SITE_SINGLE' else 5
    if len(s['sites'])>=limit: fail(422,f'This mode accepts at most {limit} candidate(s)')
    s['sites'].append({**body.model_dump(),'id':str(uuid.uuid4()),'observations':{},'gates':{}}); s.pop('run',None); s['state']='draft'; save('studies',s); audit('candidate.added',id); return s
@app.post('/api/v1/studies/{id}/areas',dependencies=[Depends(auth)])
@serialized
def add_area(id:str,body:Area):
    s=get('studies',id)
    if s['mode']!='DISCOVERY_NO_SITE': fail(422,'Area candidates are supported in discovery studies')
    if len(s.get('areas',[]))>=20: fail(422,'Pilot discovery supports at most 20 curated areas')
    s.setdefault('areas',[]).append({**body.model_dump(mode='json'),'id':str(uuid.uuid4()),'observations':{},'gates':{}})
    s.pop('run',None);s['state']='draft';save('studies',s);audit('area.added',id);return s

@app.post('/api/v1/studies/{id}/discover-areas',dependencies=[Depends(auth)])
@serialized
def discover_areas(id:str,body:DiscoveryRequest):
    s=get('studies',id)
    if s['mode']!='DISCOVERY_NO_SITE': fail(422,'Automatic area discovery requires a discovery study')
    try:
        result=discover(s,rows('imports'),rows('properties'),body.cell_size_m,body.max_results)
    except ValueError as error: fail(422,str(error))
    existing={a['id']:a for a in s.get('areas',[])}
    manual=[a for a in s.get('areas',[]) if not a.get('generated')]
    if len(manual)+len(result['areas'])>20: fail(422,'Keep total curated and generated areas within the pilot limit of 20')
    for area in result['areas']:
        old=existing.get(area['id'])
        if old and old['geometry']==area['geometry']:
            for field in ('observations', 'gates', 'assessment_observations', 'assessment_gates'):
                if field in old:
                    area[field]=old[field]
    s['areas']=manual+result['areas']
    s['discovery']={k:v for k,v in result.items() if k!='areas'}
    s['search_center']=result['center']
    s['discovery_stale']=False
    s.pop('run',None);s.pop('reviewed_at',None);s['state']='draft'
    save('discovery_runs',{'study_id':id,**result})
    save('studies',s);audit('discovery.completed',id,{'input_hash':result['input_hash'],'count':len(result['areas'])})
    return result

@app.post('/api/v1/studies/{id}/areas/{site_id}/evidence',dependencies=[Depends(auth)])
@app.post('/api/v1/studies/{id}/sites/{site_id}/evidence',dependencies=[Depends(auth)])
@serialized
def evidence(id:str,site_id:str,body:Observation):
    s=get('studies',id); site=next((x for x in s['sites']+s.get('areas',[]) if x['id']==site_id),None)
    if site is None: fail(404,'Candidate not found')
    old=site['observations'].get(body.factor)
    observation=body.model_dump(mode='json')
    site['observations'][body.factor]=observation
    save('evidence_items',{'study_id':id,'candidate_id':site_id,**observation,'recorded_at':datetime.now(timezone.utc).isoformat()})
    s.pop('run',None); s['state']='draft'; save('studies',s)
    audit('evidence.updated',id,{'candidate_id':site_id,'before':old,'after':observation}); return s
@app.post('/api/v1/studies/{id}/areas/{site_id}/gates',dependencies=[Depends(auth)])
@app.post('/api/v1/studies/{id}/sites/{site_id}/gates',dependencies=[Depends(auth)])
@serialized
def gates(id:str,site_id:str,body:dict[str,Gate]):
    valid_gates(body)
    s=get('studies',id); site=next((x for x in s['sites']+s.get('areas',[]) if x['id']==site_id),None)
    if site is None: fail(404,'Candidate not found')
    site['gates']={k:v.model_dump(mode='json') for k,v in body.items()}; s.pop('run',None); s['state']='draft'; save('studies',s); audit('gates.reviewed',id,site['gates']); return s
@app.post('/api/v1/imports',dependencies=[Depends(auth)])
async def ingest(request:Request):
    raw=await request.body()
    if len(raw)>5_000_000: fail(413,'Upload exceeds 5 MB')
    try:
        b=json.loads(raw)
        if not isinstance(b,dict): raise ValueError()
        # The exact file text supplied by the browser is retained byte-for-byte.
        original=b.get('raw_geojson')
        if b.get('raw_base64'):
            original_bytes=base64.b64decode(b['raw_base64'],validate=True)
            geo=json.loads(original_bytes.decode('utf-8-sig'))
        else:
            geo=json.loads(original) if isinstance(original,str) else b['geojson']
            original_bytes=original.encode('utf-8') if isinstance(original,str) else json.dumps(geo,ensure_ascii=False).encode('utf-8')
        features=geo['features']
        if geo['type']!='FeatureCollection' or not isinstance(features,list) or len(features)>20000: raise ValueError()
        if not b.get('source') or not b.get('license') or not b.get('retrieved_at'): fail(422,'Source, license and retrieval date required')
        if any(not isinstance(b[k],str) or not b[k].strip() or len(b[k])>1000 for k in ['source','license']): fail(422,'Source and license must be nonempty text under 1000 characters')
        if b.get('category','pharmacy') not in CATEGORIES: fail(422,'Unsupported category')
        observed=datetime.fromisoformat(b['retrieved_at'])
        if observed.tzinfo is None or observed>datetime.now(timezone.utc): fail(422,'Retrieval date must be past and timezone-aware')
        points=[]; seen=set(); duplicate=0; missing=0
        for f in features:
            if f['geometry']['type']!='Point': raise ValueError()
            xy=Site(label='validation',coordinates=f['geometry']['coordinates']).coordinates
            props=f.get('properties') or {}
            if not isinstance(props,dict): raise ValueError()
            key=str(props.get('@id') or props.get('osm_id') or (tuple(xy),props.get('name')))
            if key in seen: duplicate+=1; continue
            seen.add(key); name=props.get('name'); missing+=not bool(name)
            points.append({'coordinates':xy,'name':str(name or 'Unnamed POI'),'category':b.get('category','pharmacy'),'external_id':key})
    except HTTPException: raise
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,binascii.Error): fail(422,'Valid Sri Lankan Point GeoJSON FeatureCollection required; import rejected')
    digest=hashlib.sha256(original_bytes).hexdigest()
    source_key=b['source'].strip().casefold()+'|'+b.get('category','pharmacy')
    for existing in rows('imports'):
        if existing['checksum']==digest and existing.get('source_key')==source_key and existing['license']==b['license'] and existing['retrieved_at']==observed.astimezone(timezone.utc).isoformat(): return {k:v for k,v in existing.items() if k!='points'}
    raw_dir=STORAGE/'data/raw'; raw_dir.mkdir(parents=True,exist_ok=True)
    raw_path=raw_dir/f'{digest}.geojson'
    if not raw_path.exists(): raw_path.write_bytes(original_bytes)
    imp=save('imports',{'source':b['source'],'source_key':source_key,'category':b.get('category','pharmacy'),'license':b['license'],'retrieved_at':observed.astimezone(timezone.utc).isoformat(),'checksum':digest,'count':len(points),'duplicates':duplicate,'missing_names':missing,'points':points,'verification':'unverified','coverage':'Uploaded snapshot only; completeness unverified'})
    audit('dataset.imported',imp['id']); return {k:v for k,v in imp.items() if k!='points'}

@app.post('/api/v1/data-points',dependencies=[Depends(auth)])
def add_data_point(body:DataPoint):
    point_id=str(uuid.uuid4())
    geo={'type':'FeatureCollection','features':[{'type':'Feature','geometry':{'type':'Point','coordinates':body.coordinates},'properties':{'name':body.label,'id':point_id}}]}
    original=json.dumps(geo,sort_keys=True).encode()
    checksum=hashlib.sha256(original).hexdigest()
    raw_dir=STORAGE/'data/raw';raw_dir.mkdir(parents=True,exist_ok=True)
    (raw_dir/f'{checksum}.geojson').write_bytes(original)
    record=save('imports',{'source':body.source,'source_key':f'manual:{point_id}','category':body.category,
        'license':body.license,'retrieved_at':body.observed_at.astimezone(timezone.utc).isoformat(),'checksum':checksum,
        'count':1,'duplicates':0,'missing_names':0,'manual':True,'verification':'unverified',
        'coverage':'One manually recorded location; presence and coverage require review',
        'points':[{'coordinates':body.coordinates,'name':body.label,'category':body.category,'external_id':f'manual:{point_id}'}]})
    audit('data_point.added',record['id']);return {k:v for k,v in record.items() if k!='points'}
def save_population_study(study, action, details):
    study.pop('run', None)
    study.pop('reviewed_at', None)
    study.pop('assessment_signoff', None)
    study['state'] = 'draft'
    save('studies', study)
    audit(action, study['id'], details)
    return study


@app.post('/api/v1/studies/{id}/population-evidence', dependencies=[Depends(auth)])
@serialized
def attach_catchment(id: str, body: PopulationAttachment):
    study = get('studies', id)
    with gn_database(DB) as db:
        try:
            result = get_catchment(db, body.calculation_id)
        except ValueError as error:
            fail(404, str(error))
        if not result['approval'] or not catchment_is_fresh(db, result):
            fail(422, 'Attach an approved calculation with current GN decisions')
    target = result['target']
    if target['kind'] == 'site' and (
        target.get('study_id') != id
        or not any(site['id'] == target['id'] and site['coordinates'] == target['coordinates']
                   for site in study['sites'])
    ):
        fail(422, 'Candidate calculation belongs to a different study or location')
    if target['kind'] not in {'site', 'property'}:
        fail(422, 'Use a saved property or candidate site')
    if target['kind'] == 'property':
        property = get('properties', target['id'])
        if property['coordinates'] != target['coordinates']:
            fail(422, 'Property location has changed; recalculate its catchment')
    study.setdefault('population_catchments', {})[target['id']] = result['id']
    return save_population_study(study, 'population.attached', {'calculation_id': result['id']})


@app.put('/api/v1/studies/{id}/population-scoring', dependencies=[Depends(auth)])
@serialized
def population_scoring(id: str, body: PopulationSetting | None = None):
    study = get('studies', id)
    if body is not None:
        if study['mode'] == 'DISCOVERY_NO_SITE':
            fail(422, 'Population scoring applies only to location candidates')
        if body.minimum > body.maximum:
            fail(422, 'Maximum population must be at least the minimum')
        study['population_scoring'] = dict(body.model_dump(), sector=study['sector'])
    else:
        study.pop('population_scoring', None)
    return save_population_study(study, 'population.scoring_configured',
                                 study.get('population_scoring'))


def assessment_geographic_inputs(id, s):
    with gn_database(DB) as db:
        geographic_versions = geodata.versions(db)
    approved_runs = {r.get('run_id') for r in s.get('external_geodata', {}).values()}
    geographic_inputs = dict(categories=sorted({category for v in geographic_versions if v['active']
                                               for category in (v.get('categories') or [v['kind']])}),
                             pending=sorted({r['target_id'] for r in rows('geodata_runs')
                                             if r['study_id']==id and r['id'] not in approved_runs}))
    return geographic_inputs


def project_readiness_inputs(study):
    industry, anchors = discovery_context(study)
    categories = (industry,*anchors) if study['mode']=='DISCOVERY_NO_SITE' else (industry,)
    geographic = assessment_geographic_inputs(study['id'],study)
    if not study.get('discovery_stale'):
        geographic['current_score_proposal_hashes'] = assessment_with_current_proposals(
            study)['current_score_proposal_hashes']
    return (assessment_inputs(study,rows('properties')),
            source_points(selected_sources(rows('imports'),categories)),
            geographic,
            evidence_for_study(DB,study))


def score_proposal_snapshot(study, candidate_id):
    candidate = next((site for site in study['sites'] + study.get('areas', [])
                      if site['id'] == candidate_id), None)
    if candidate is None:
        fail(404, 'Candidate not found in this study')
    if not study.get('assessment_profile'):
        fail(422, 'Select an assessment profile first')
    if study.get('discovery_stale') and candidate.get('generated'):
        fail(422, 'Rerun discovery before calculating candidate measurements')
    inventory_id = candidate.get('inventory_id')
    property_record = next((prop for prop in rows('properties') if prop['id'] == inventory_id), None) if inventory_id else None
    population = None
    if study.get('population_catchments'):
        catchments = evidence_for_study(DB, study)
        population = catchments.get(candidate_id) or catchments.get(inventory_id)
    return score_proposals.calculate(study, candidate, rows('imports'), property_record=property_record,
                                     population=population)


@app.post('/api/v1/studies/{id}/candidates/{candidate_id}/score-proposals', dependencies=[Depends(auth)])
@serialized
def calculate_score_proposals(id: str, candidate_id: str):
    snapshot = score_proposal_snapshot(get('studies', id), candidate_id)
    save('score_proposal_runs', snapshot)
    audit('scoring.calculated', id, {'candidate_id': candidate_id, 'run_id': snapshot['id'],
                                    'input_hash': snapshot['input_hash']})
    return snapshot


@app.get('/api/v1/studies/{id}/candidates/{candidate_id}/score-proposals', dependencies=[Depends(auth)])
@serialized
def candidate_score_proposals(id: str, candidate_id: str):
    study = get('studies', id)
    history = [item for item in rows('score_proposal_runs')
               if item['study_id'] == id and item['candidate_id'] == candidate_id]
    try:
        current_hash = score_proposal_snapshot(study, candidate_id)['input_hash']
    except HTTPException as error:
        if not history or error.status_code not in (404, 422):
            raise
        current_hash = None
    reviews = [review for review in rows('score_proposal_reviews')
               if review['study_id'] == id and review['candidate_id'] == candidate_id]
    return [{**item, 'stale': item['input_hash'] != current_hash,
             'reviews': [review for review in reviews if review['run_id'] == item['id']]}
            for item in history]


class ScoreProposalReview(Model):
    indicator: str
    decision: Literal['request_evidence', 'reject', 'approve']
    reviewer: str = Field(min_length=2, max_length=200)
    justification: str = Field(min_length=8, max_length=1000)


@app.post('/api/v1/studies/{id}/candidates/{candidate_id}/score-proposals/{run_id}/review',
          dependencies=[Depends(auth)])
@serialized
def review_score_proposal(id: str, candidate_id: str, run_id: str, body: ScoreProposalReview):
    study = get('studies', id)
    current = score_proposal_snapshot(study, candidate_id)
    run = get('score_proposal_runs', run_id)
    if (run['study_id'], run['candidate_id']) != (id, candidate_id):
        fail(404, 'Proposal run not found for this candidate')
    proposal = next((row for row in run['rows'] if row['indicator'] == body.indicator), None)
    if proposal is None:
        fail(404, 'Indicator not found in this proposal run')
    if current['input_hash'] != run['input_hash']:
        fail(422, 'Inputs changed. Calculate suggested scores again.')
    events = [event for event in rows('score_proposal_reviews') if event['run_id'] == run_id
              and event['indicator'] == body.indicator]
    if events and events[-1]['status'] in ('APPROVED', 'REJECTED'):
        fail(422, 'This proposal already has a final decision')
    if body.decision in ('approve', 'reject') and proposal['proposed_score'] is None:
        fail(422, 'A calculated score with qualified evidence and a validated rubric is required')
    if len(body.reviewer.strip()) < 2 or len(body.justification.strip()) < 8:
        fail(422, 'Enter a reviewer and dated justification')
    review = {
        **body.model_dump(), 'study_id': id, 'candidate_id': candidate_id, 'run_id': run_id,
        'status': {'request_evidence': 'NEEDS_REVIEW', 'reject': 'REJECTED', 'approve': 'APPROVED'}[body.decision],
        'reviewed_at': datetime.now(timezone.utc).isoformat()}
    if body.decision == 'approve':
        candidate = next(site for site in study['sites'] + study.get('areas', []) if site['id'] == candidate_id)
        observations = candidate.setdefault('assessment_observations', {})
        prior = observations.get(body.indicator)
        if prior and not prior.get('score_proposal_run_id'):
            fail(422, 'This indicator already has manual evidence. Review it in Add evidence.')
        rubric = proposal['rubric']
        observation = dict(
            indicator_id=body.indicator, value=proposal['reason'], score=proposal['proposed_score'],
            source='; '.join(source['source'] for source in proposal['sources'] if source.get('category')),
            observed_at=min((source['retrieved_at'] for source in proposal['sources'] if source.get('category')),
                            key=datetime.fromisoformat),
            rule=f"{rubric['version']} | {body.justification}", reviewer=body.reviewer,
            reviewed=True, profile_id=study['assessment_profile']['id'],
            score_proposal_run_id=run_id, score_proposal_input_hash=run['input_hash'])
        observations[body.indicator] = observation
        evidence = {'study_id': id, 'candidate_id': candidate_id, **observation,
                    'recorded_at': review['reviewed_at'], 'id': str(uuid.uuid4())}
        review['evidence_id'] = evidence['id']
        review['id'] = str(uuid.uuid4())
        for field in ('run', 'reviewed_at', 'assessment_signoff'):
            study.pop(field, None)
        study['state'] = 'draft'
        with conn() as db:
            db.executemany('INSERT OR REPLACE INTO records VALUES (?,?,?,?)',
                           [(kind, record['id'], 'local', json.dumps(record)) for kind, record in
                            (('studies', study), ('evidence_items', evidence), ('score_proposal_reviews', review))])
    else:
        save('score_proposal_reviews', review)
    audit('scoring.reviewed', id, {'candidate_id': candidate_id, 'review_id': review['id'],
                                  'run_id': run_id, 'decision': body.decision})
    return review


def assessment_with_current_proposals(study):
    hashes = {}
    for candidate in study['sites'] + study.get('areas', []):
        if any(obs.get('score_proposal_run_id') for obs in candidate.get('assessment_observations', {}).values()):
            hashes[candidate['id']] = score_proposal_snapshot(study, candidate['id'])['input_hash']
    return {**study, 'current_score_proposal_hashes': hashes}


@app.post('/api/v1/studies/{id}/analyze',dependencies=[Depends(auth)])
@serialized
def analyze(id:str):
    s=get('studies',id)
    if not s['sites'] and s['mode']!='DISCOVERY_NO_SITE': fail(422,'Add a candidate first')
    if s.get('discovery_stale'): fail(422,'Search requirements changed. Run automatic discovery again before assessing generated areas.')
    industry, anchors = discovery_context(s)
    categories = (industry, *anchors) if s['mode']=='DISCOVERY_NO_SITE' else (industry,)
    imports=selected_sources(rows('imports'),categories)
    pois=source_points(imports)
    snapshot={'study':{k:v for k,v in s.items() if k not in ['run','state','reviewed_at','assessment_signoff']},'imports':[i['checksum'] for i in imports], 'sources':[{k:v for k,v in i.items() if k!='points'} for i in imports]}
    population_evidence = evidence_for_study(DB, s)
    if population_evidence:
        snapshot['population_evidence'] = population_evidence
    if s.get('assessment_profile'):
        evaluated_at = datetime.now(timezone.utc)
        inventory = assessment_inputs(s, rows('properties'))
        geographic_inputs = assessment_geographic_inputs(id,s)
        snapshot['geographic_inputs'] = geographic_inputs
        run = assessment.evaluate(assessment_with_current_proposals(s), s['assessment_profile'],
                                  inventory, evaluated_at, pois, geographic_inputs)
        proposal_runs = {item['candidate_id']: item for item in rows('score_proposal_runs')
                         if item['study_id'] == id}
        proposal_reviews = [review for review in rows('score_proposal_reviews') if review['study_id'] == id]
        snapshot['score_proposals'] = {}
        for result in run['results']:
            proposal = proposal_runs.get(result['id'])
            if proposal:
                current = score_proposal_snapshot(s, result['id'])
                snapshot['score_proposals'][result['id']] = {
                    **proposal, 'stale': proposal['input_hash'] != current['input_hash'],
                    'reviews': [review for review in proposal_reviews if review['run_id'] == proposal['id']]}

        snapshot.update(assessment_evaluated_at=evaluated_at.isoformat(), assessment_inventory=inventory)
    else:
        run = evaluate(s,pois,population_evidence=population_evidence)
    run.update({'id':str(uuid.uuid4()),'snapshot':snapshot,'snapshot_hash':hashlib.sha256(json.dumps(snapshot,sort_keys=True).encode()).hexdigest(),'at':datetime.now(timezone.utc).isoformat()})
    if s['mode']=='DISCOVERY_NO_SITE': run['discovery']=f"{len(run['area_shortlist'])} curated area(s) worth investigating within analyzed coverage. These are market zones, not available properties." if run['area_shortlist'] else 'No defensible area shortlist with current coverage. Add sourced town boundaries, comparable demand/access evidence, and constraints; curate authorized property listings.'
    if s.get('discovery') and not run['area_shortlist']: run['discovery']+=' '+s['discovery']['message']
    save('runs',{**run,'study_id':id}); s['run']=run; s['state']='review'; save('studies',s); audit('analysis.completed',id,{'run_id':run['id'],'snapshot_hash':run['snapshot_hash']}); return run
def require_current_assessment(study):
    run = study.get('run', {})
    if not run.get('assessment_profile'):
        return
    inventory = assessment_inputs(study, rows('properties'))
    if inventory != run['snapshot']['assessment_inventory']:
        fail(422, 'Inventory evidence changed. Rerun the assessment before sign-off or export.')
    recalculated = assessment.evaluate(assessment_with_current_proposals(study), study['assessment_profile'], inventory,
                                         geographic_inputs=run['snapshot'].get('geographic_inputs'))
    prior = [{k:v for k,v in result.items() if k!='geographic_evidence'} for result in run['results']]
    if recalculated['results'] != prior:
        fail(422, 'Evidence freshness or availability changed. Rerun the assessment before sign-off or export.')


@app.post('/api/v1/studies/{id}/review',dependencies=[Depends(auth)])
@serialized
def review(id:str, body:StudySignoff|None=None):
    s=get('studies',id)
    if not s.get('run'): fail(422,'Run analysis first')
    require_current_assessment(s)
    if s.get('assessment_profile') and body is None:
        fail(422, 'Record the analyst and assessment recommendation before sign-off')
    s['state']='reviewed'
    s['reviewed_at']=datetime.now(timezone.utc).isoformat()
    if body:
        s['assessment_signoff'] = dict(body.model_dump(), run_id=s['run']['id'])
    save('studies',s)
    audit('analysis.reviewed',id,s.get('assessment_signoff') if body else None)
    return s
@app.post('/api/v1/properties',dependencies=[Depends(auth)])
def property_create(body:Property):
    p=save('properties',{**body.model_dump(),'status':'advertised','captured_at':datetime.now(timezone.utc).isoformat()}); audit('property.created',p['id']); return p
@app.post('/api/v1/properties/{id}/availability-checks',dependencies=[Depends(auth)])
@serialized
def check(id:str,body:Check):
    p=get('properties',id); p.update(body.model_dump(mode='json')); p['valid_until']=(body.verified_at+timedelta(days=body.ttl_days)).isoformat(); save('properties',p); save('availability_checks',{'property_id':id,**body.model_dump(mode='json'),'valid_until':p['valid_until']}); audit('availability.checked',id); return p

@app.post('/api/v1/studies/{id}/property-matches/{property_id}',dependencies=[Depends(auth)])
@serialized
def match_review(id:str,property_id:str,body:MatchReview):
    get('studies',id); get('properties',property_id); valid_gates(body.gates)
    record=save('match_reviews',{'study_id':id,'property_id':property_id,**body.model_dump(mode='json'),'reviewed_at':datetime.now(timezone.utc).isoformat()})
    audit('property.suitability_reviewed',id,{'property_id':property_id,'review_id':record['id']}); return record
@app.get('/api/v1/studies/{id}/property-shortlist',dependencies=[Depends(auth)])
def shortlist(id:str):
    s=get('studies',id); ps=rows('properties')
    final=[]; verified=[]; excluded=[]; reviews={}
    for r in rows('match_reviews'):
        if r['study_id']==id: reviews[r['property_id']]=r
    for p in ps:
        reasons=[]
        if not available(p): reasons.append('Current direct availability confirmation missing')
        if not s.get('search_center'): reasons.append('Study search center not supplied')
        elif distance(s['search_center'],p['coordinates'])>s['search_radius_km']*1000: reasons.append('Outside study search radius')
        if s.get('transaction','rent') not in ['flexible',p['transaction']]: reasons.append('Transaction does not match')
        if s.get('min_area') and p['area']<s['min_area']: reasons.append('Below minimum usable area')
        if p['transaction']=='rent' and (not s.get('budget') or p.get('rent') is None or p['rent']>s['budget']): reasons.append('Rent affordability not established')
        if p['transaction']!='rent' and (not s.get('acquisition_budget') or p.get('asking_price') is None or p['asking_price']>s['acquisition_budget']): reasons.append('Acquisition affordability not established')
        review=reviews.get(p['id'],{})
        required=(*GATES,'operations','affordability')+ (('buildability',) if p['transaction']=='land' else ())
        unresolved=[k for k in required if gate_status(review.get('gates',{}).get(k))!='pass']
        if unresolved: reasons.append('Suitability checks unresolved: '+', '.join(unresolved))
        if not reasons: final.append({**p,'suitability_review':review})
        elif available(p): verified.append({**p,'exclusions':reasons})
        else: excluded.append({'id':p['id'],'reasons':reasons})
    return {'final':final,'verified_leads':verified,'provisional':[p for p in ps if p.get('status')=='advertised'], 'excluded':excluded,'message':f'{len(final)} verified matching property(s), subject to independent due diligence.' if final else 'No verified matching property currently found. Review coverage, availability and site-specific constraints.'}
@app.get('/api/v1/studies/{id}/report',dependencies=[Depends(auth)])
@serialized
def report(id:str, report_type:Literal['preliminary','detailed']='preliminary', appendix:bool=False):
    from api.reporting import VERSION, detailed_supported, render_pdf
    from api.report_maps import map_snapshot
    s=get('studies',id)
    if s['state']!='reviewed': fail(422,'Analyst must review the current analysis before PDF export')
    require_current_assessment(s)
    property_snapshot=shortlist(id)
    if report_type == 'detailed' and not detailed_supported(s):
        fail(422, 'Detailed comparison requires at least two assessed premises with usable-area and price records')
    source_ids = {source['id'] for source in s['run']['snapshot'].get('sources',[]) if 'id' in source}
    imports = [source for source in rows('imports') if source['id'] in source_ids]
    with gn_database(DB) as db:
        geography = map_snapshot(db, s['run']['snapshot']['study'], imports)
    payload={'study':s,'properties':property_snapshot,'template':VERSION,'report_type':report_type,
             'appendix':appendix,'map':geography}
    digest=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    record=next((r for r in rows('reports') if r['content_hash']==digest),None)
    if record is None:
        report_id=str(uuid.uuid4())
        pdf=render_pdf(s,property_snapshot,report_type=report_type,appendix=appendix,map_data=geography)
        report_dir=STORAGE/'reports'; report_dir.mkdir(exist_ok=True)
        (report_dir/f'{report_id}.pdf').write_bytes(pdf)
        record=save('reports',{'id':report_id,'study_id':id,'run_id':s['run']['id'],'content_hash':digest,'snapshot':payload,'generated_at':datetime.now(timezone.utc).isoformat()})
    else:
        pdf=(STORAGE/'reports'/f"{record['id']}.pdf").read_bytes()
    audit('report.exported',id,{'report_id':record['id']})
    return Response(pdf,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="branchgap-{record["id"]}.pdf"','X-Report-ID':record['id']})

@app.get('/api/v1/reports/{id}',dependencies=[Depends(auth)])
def report_record(id:str,download:bool=False):
    record=get('reports',id)
    if download:
        audit('report.downloaded',record['study_id'],{'report_id':id})
        return Response((STORAGE/'reports'/f'{id}.pdf').read_bytes(),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="branchgap-{id}.pdf"'})
    return record

@app.get('/api/v1/runs/{id}',dependencies=[Depends(auth)])
def run_record(id:str): return get('runs',id)

@app.get('/api/v1/imports/{id}/quality',dependencies=[Depends(auth)])
def import_quality(id:str): return {k:v for k,v in get('imports',id).items() if k!='points'}

@app.get('/api/v1/pois',dependencies=[Depends(auth)])
def pois(category:str='pharmacy',bbox:str|None=None,offset:int=0,limit:int=500):
    if offset<0 or not 1<=limit<=2000: fail(422,'Invalid page bounds')
    bounds=None
    if bbox:
        try:
            bounds=[float(v) for v in bbox.split(',')]
            if len(bounds)!=4 or not 79<=bounds[0]<bounds[2]<=82.5 or not 5.8<=bounds[1]<bounds[3]<=10: raise ValueError()
        except ValueError: fail(422,'Use bbox west,south,east,north in Sri Lanka')
    latest={}
    for i in rows('imports'):
        if category=='all' or i.get('category','pharmacy')==category:
            k=i.get('source_key',i['source'])
            if k not in latest or i['retrieved_at']>latest[k]['retrieved_at']: latest[k]=i
    unique={}
    for i in sorted(latest.values(),key=lambda i:i['retrieved_at']):
        for p in i['points']:
            x,y=p['coordinates']
            if not bounds or bounds[0]<=x<=bounds[2] and bounds[1]<=y<=bounds[3]: unique[(p['category'],p['external_id'])]={**p,'source':i['source'],'retrieved_at':i['retrieved_at']}
    items=list(unique.values())
    return {'items':items[offset:offset+limit],'total':len(items),'offset':offset,'limit':limit,'coverage':'Uploaded snapshots only; completeness unverified'}

@app.put('/api/v1/studies/{id}',dependencies=[Depends(auth)])
@serialized
def update_study(id:str,body:Study):
    s=get('studies',id)
    if (body.mode=='DISCOVERY_NO_SITE' and s['sites']) or (body.mode!='DISCOVERY_NO_SITE' and s.get('areas')): fail(422,'Create a separate study to switch between property and area journeys once candidates exist')
    if body.mode=='KNOWN_SITE_SINGLE' and len(s['sites'])>1: fail(422,'A single-site study cannot contain multiple candidates')
    if any(a.get('generated') for a in s.get('areas',[])) and any(s.get(k)!=body.model_dump().get(k) for k in ['sector','scope','search_center','search_radius_km','budget','acquisition_budget','transaction','min_area']): s['discovery_stale']=True
    s.update(body.model_dump());s.pop('run',None);s.pop('reviewed_at',None);s.pop('assessment_signoff',None);s['state']='draft'
    save('studies',s);audit('study.updated',id);return s

install_business_routes(app, auth, rows, get, save, audit, serialized, project_readiness_inputs, lambda: DB)
install_geodata_routes(app, auth, lambda: DB, get, save, rows, audit, serialized, save_population_study)
install_assessment_routes(app, auth, rows, get, save, audit, serialized, save_population_study)
install_gn_routes(app, auth, lambda: DB, get, rows, save, audit, serialized, shortlist)

app.mount('/',StaticFiles(directory=ROOT/'app',html=True),name='web')
if __name__=='__main__':
    import uvicorn
    print('\nBranchGap local analyst access key: '+TOKEN+'\nEnter this key in the application. Bound to localhost only.\n',flush=True)
    uvicorn.run(app,host='127.0.0.1',port=int(os.environ.get('PORT','8000')))
