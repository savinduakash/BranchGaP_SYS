"""Authenticated read-only map sources and analyst-reviewed evidence attachments."""
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from api import geodata as geo
from api.gn_boundaries import database
from api.gn_matches import official_census_version
from api.gn_study import evidence_for_study, qualifies

REGISTRY = [
    ('OpenStreetMap', geo.OSM_URL, 'Overpass or OSM XML/PBF extract', geo.OSM_LICENSE),
    ('Disaster Management Centre', 'https://www.dmc.gov.lk/hazard/hazard/Report.html', 'Flood maps and hazard profiles', 'Obtain a licensed GIS release, model date, resolution and site coverage'),
    ('NSDI', 'https://www.gisapps.nsdi.gov.lk/server/rest/services', 'Drainage, infrastructure and hazards', 'Confirm layer publisher, coverage, licence and release'),
    ('NBRO', 'https://nbro.gov.lk/', 'Landslide susceptibility', 'Request appropriate georeferenced layer and current site interpretation'),
    ('UDA', 'https://www.uda.gov.lk/myzoneuda.html', 'Planning and land use', 'Request permitted GIS extract and confirm effective zoning with the authority'),
    ('Kurunegala District Secretariat', 'https://www.kurunegala.dist.gov.lk/index.php?lang=en', 'Relevant local planning and infrastructure', 'Request dated data and reuse permission'),
]
Text = Annotated[str, StringConstraints(strip_whitespace=True,min_length=1,max_length=1000)]


class ScreenRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    target_kind: Literal['site','property']
    target_id: Text
    radius: int = Field(strict=True,ge=100,le=5000)
    versions: list[Text] = Field(min_length=1,max_length=10)


class Approval(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reviewer: Text
    evidence: Annotated[str,StringConstraints(strip_whitespace=True,min_length=10,max_length=2000)]


def install(app, auth, db_path, get, save, rows, audit, serialized, reset_study):
    router = APIRouter(prefix='/api/v1',dependencies=[Depends(auth)])

    @router.get('/geodata/sources')
    def sources():
        with database(db_path()) as db:
            history = [dict(r) for r in db.execute('SELECT * FROM geo_refresh_log ORDER BY id DESC LIMIT 100')] if geo.has_tables(db) else []
            return dict(versions=geo.versions(db),refresh_log=history,categories=geo.TAGS,
                        registry=[dict(zip(('publisher','url','scope','conditions'),r)) for r in REGISTRY])

    @router.get('/geodata/versions/{version}')
    def version_info(version: str):
        import json
        with database(db_path()) as db:
            found = next((r for r in geo.versions(db) if r['version']==version),None)
            if found is None:
                raise HTTPException(404,'Geographic version not found')
            record = db.execute('SELECT change_summary FROM geo_versions WHERE id=?',(version,)).fetchone()
            changes = json.loads(record[0])
            return dict(found,changes=changes)

    @router.get('/geodata/versions/{version}/features')
    def features(version: str, offset: int = Query(0,ge=0), limit: int = Query(100,ge=1,le=250)):
        import json
        with database(db_path()) as db:
            if not any(r['version']==version for r in geo.versions(db)):
                raise HTTPException(404,'Geographic version not found')
            results = db.execute('SELECT payload FROM geo_features WHERE version=? ORDER BY id LIMIT ? OFFSET ?',
                                 (version,limit,offset)).fetchall()
            return dict(features=[json.loads(r[0]) for r in results],
                        total=db.execute('SELECT count(*) FROM geo_features WHERE version=?',(version,)).fetchone()[0])

    def target(study, kind, identifier):
        if kind=='property':
            return get('properties',identifier)
        site = next((p for p in study['sites'] if p['id']==identifier),None)
        if site is None:
            raise HTTPException(404,'Study candidate site not found')
        return site

    @router.post('/studies/{identifier}/geodata')
    @serialized
    def generate(identifier: str, body: ScreenRequest):
        study = get('studies',identifier)
        selected = target(study,body.target_kind,body.target_id)
        industry = (study.get('assessment_profile') or {}).get('industry',study['sector'])
        try:
            result = geo.screen(db_path(),selected['coordinates'],body.radius,body.versions,industry)
        except (ValueError,RuntimeError) as error:
            raise HTTPException(422,str(error)) from error
        census = evidence_for_study(db_path(),study).get(body.target_id)
        result['census'] = dict(status='not assessed',verification='Attach an approved authoritative census catchment for this site and radius')
        if qualifies(census) and census['radius_m']==body.radius and census['target']['coordinates']==selected['coordinates']:
            with database(db_path()) as db:
                official = official_census_version(db,census['boundary_version'])
            if official == census['census_version']:
                result['census'] = dict(status='reviewed estimate', estimate=census['verified_estimate'],
                    method=census['method'], years=census['census_years'], census_version=official,
                    evidence_coverage=census['evidence_coverage'], geographic_coverage=census['geographic_coverage'],
                    calculation_id=census['id'], sources=census['census_publishers'],
                    limitations=census['limitations'])
        saved = save('geodata_runs',{'study_id':identifier,'target_kind':body.target_kind,'target_id':body.target_id,
                                    'target_label':selected['label'],'result':result})
        audit('geodata.screened', saved['id'], {'study_id':identifier,'versions':body.versions})
        return saved

    @router.get('/studies/{identifier}/geodata')
    def runs(identifier:str):
        get('studies',identifier)
        return [{k:r[k] for k in ('id','target_label','target_id','target_kind')} | {
            'generated_at':r['result']['generated_at']} for r in reversed(rows('geodata_runs')) if r['study_id']==identifier][:100]

    @router.get('/studies/{identifier}/geodata/{run_id}')
    def run(identifier:str,run_id:str):
        saved = get('geodata_runs',run_id)
        if saved['study_id']!=identifier:
            raise HTTPException(404,'Geographic evidence run not found')
        return saved

    @router.post('/studies/{identifier}/geodata/{run_id}/approve')
    @serialized
    def approve(identifier:str,run_id:str,body:Approval):
        study = get('studies',identifier)
        snapshot = run(identifier,run_id)
        selected = target(study,snapshot['target_kind'],snapshot['target_id'])
        if selected['coordinates']!=snapshot['result']['coordinates']:
            raise HTTPException(422,'Target coordinates changed; regenerate geographic evidence')
        approval = dict(body.model_dump(),reviewed_at=datetime.now(timezone.utc).isoformat())
        evidence = dict(snapshot,approval=approval)
        reviewed = save('geodata_reviews',{k:v for k,v in evidence.items() if k!='id'} | {'run_id':run_id})
        study.setdefault('external_geodata',{})[snapshot['target_id']] = reviewed
        reset_study(study,'geodata.evidence_attached',{'run_id':run_id,'review_id':reviewed['id'],**approval})
        return reviewed

    app.include_router(router)
