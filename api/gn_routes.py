"""Authenticated Population Intelligence API."""
import base64
import json
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from api import gn_authority, gn_boundaries, gn_catchment, gn_matches

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Evidence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class BoundaryUpload(Input):
    filename: Label
    source: Label
    license: Label
    retrieved_at: datetime
    raw_base64: str = Field(max_length=4_666_668)


class AuthoritativeUpload(BoundaryUpload):
    source_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    release_reference: Label
    provenance: Evidence
    census_version: Label
    provisional_version: Label


class AuthoritativeReview(Input):
    decision: Literal['verified', 'rejected']
    expected_revision: int = Field(ge=1)
    reviewer: Label
    evidence: Evidence
    evidence_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    source_confirmed: bool = False
    discrepancy_resolution: Evidence | None = None


class Versions(Input):
    boundary_version: Label
    census_version: Label


class MatchDecision(Versions):
    boundary_id: Label
    status: Literal['verified', 'candidate', 'ambiguous', 'unmatched', 'rejected']
    key: tuple[Label, Label, Label] | None = None
    reviewer: Label
    source: Label
    evidence: Evidence
    authoritative_code_evidence: bool = False
    exception_reason: Evidence | None = None
    expected_revision: int | None = Field(default=None, ge=0)


class Calculation(Versions):
    target_id: Label
    study_id: Label | None = None
    radius: Literal[500, 1000, 3000]
    include_candidates: bool = False


class Approval(Input):
    reviewer: Label
    evidence: Evidence


def checked(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error


def decode_upload(body):
    date = body.retrieved_at
    if date.tzinfo is None or date > datetime.now(timezone.utc):
        raise HTTPException(422, 'Retrieval time must be past and timezone-aware')
    try:
        return base64.b64decode(body.raw_base64, validate=True)
    except ValueError as error:
        raise HTTPException(422, 'Invalid base64 upload') from error


def install(app, auth, db_path, get, rows, save, audit, serialized, shortlist):
    router = APIRouter(prefix='/api/v1/gn', dependencies=[Depends(auth)])

    @router.get('/datasets')
    def datasets():
        with gn_boundaries.database(db_path()) as db:
            boundaries = [dict(row, crs='EPSG:4326', verification='unreviewed') for row in db.execute("""
                SELECT version,checksum,filename,source,license,retrieved_at,imported_at,feature_count
                FROM gn_boundary_datasets ORDER BY imported_at DESC
            """)] if gn_matches.exists(db, 'gn_boundary_datasets') else []
            census = [dict(row) for row in db.execute("""
                SELECT i.*, min(p.census_year) AS first_year, max(p.census_year) AS last_year
                FROM gn_census_imports i JOIN gn_census_population p USING(import_version)
                GROUP BY i.import_version ORDER BY i.imported_at DESC
            """)] if gn_matches.exists(db, 'gn_census_imports') else []
            authoritative = gn_authority.datasets(db)
        return dict(boundaries=boundaries, census=census, authoritative=authoritative)

    @router.post('/boundaries')
    def upload(body: BoundaryUpload):
        return checked(gn_boundaries.import_boundaries, db_path(), decode_upload(body),
                       **body.model_dump(exclude={'raw_base64', 'retrieved_at'}),
                       retrieved_at=body.retrieved_at.astimezone(timezone.utc).isoformat())

    @router.post('/authoritative-boundaries')
    def upload_authoritative(body: AuthoritativeUpload):
        return checked(gn_authority.import_authoritative, db_path(), decode_upload(body),
                       **body.model_dump(exclude={'raw_base64', 'retrieved_at'}),
                       retrieved_at=body.retrieved_at.astimezone(timezone.utc).isoformat())

    @router.get('/authoritative-boundaries/{version}/queue')
    def authoritative_queue(version: Label, offset: int = Query(0, ge=0),
                            limit: int = Query(20, ge=1, le=50)):
        with gn_boundaries.database(db_path()) as db:
            return checked(gn_authority.queue, db, version, limit=limit, offset=offset)

    @router.get('/authoritative-boundaries/{version}/report')
    def authoritative_report(version: Label):
        with gn_boundaries.database(db_path()) as db:
            report = checked(gn_authority.queue, db, version)
        return Response(json.dumps(report, ensure_ascii=False), media_type='application/json',
                        headers={'Content-Disposition': 'attachment; filename="gn-reconciliation.json"'})

    @router.post('/authoritative-boundaries/{version}/review')
    def authoritative_review(version: Label, boundary_id: Label, body: AuthoritativeReview):
        return checked(gn_authority.review, db_path(), version, boundary_id, **body.model_dump())

    @router.get('/boundaries/{version}/original')
    def original(version: str):
        with gn_boundaries.database(db_path()) as db:
            if gn_matches.exists(db, 'gn_boundary_datasets'):
                row = db.execute('SELECT original FROM gn_boundary_datasets WHERE version=?', (version,)).fetchone()
                if row:
                    return Response(row['original'], media_type='application/geo+json',
                                    headers={'Content-Disposition': 'attachment; filename="gn-boundaries.geojson"'})
        raise HTTPException(404, 'GN boundary dataset was not found')

    @router.get('/boundaries/{version}/feature')
    def boundary_feature(version: str, identifier: str):
        with gn_boundaries.database(db_path()) as db:
            if gn_matches.exists(db, 'gn_boundaries'):
                row = db.execute('SELECT * FROM gn_boundaries WHERE version=? AND boundary_id=?',
                                 (version, identifier)).fetchone()
                if row:
                    return dict(type='Feature', id=identifier, geometry=json.loads(row['geometry']),
                                properties=dict(gn_name=row['gn_name'], ds_name=row['ds_name']))
        raise HTTPException(404, 'GN boundary was not found')

    @router.post('/matches/propose')
    def propose(body: Versions):
        return checked(gn_matches.propose, db_path(), **body.model_dump())

    @router.get('/matches')
    def matches(boundary_version: Label, census_version: Label,
                status: str = '', offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=50)):
        with gn_boundaries.database(db_path()) as db:
            checked(gn_matches.require_versions, db, boundary_version, census_version)
            decisions = gn_matches.current(db, boundary_version, census_version)
            rows = db.execute("""
                SELECT boundary_id,gn_name,ds_name FROM gn_boundaries WHERE version=? ORDER BY gn_name,boundary_id
            """, (boundary_version,)).fetchall()
            records = []
            for row in rows:
                match = decisions.get(row['boundary_id'])
                state = match['status'] if match else 'unmatched'
                if not status or status == state:
                    records.append(dict(row, status=state, match=match))
            items = records[offset:offset+limit]
            for item in items:
                match = item['match']
                if match and all(gn_matches.census_key(match)):
                    linked = db.execute("""
                        SELECT gn_name,ds_name FROM gn_census_population
                        WHERE import_version=? AND district_code=? AND ds_code=? AND gn_code=?
                    """, (census_version, *gn_matches.census_key(match))).fetchone()
                    item['census_names'] = dict(linked) if linked else None
        return dict(items=items, total=len(records))

    @router.get('/matches/history')
    def history(boundary_version: Label, census_version: Label, boundary_id: Label):
        with gn_boundaries.database(db_path()) as db:
            checked(gn_matches.require_versions, db, boundary_version, census_version)
            if not gn_matches.exists(db, 'gn_census_matches'):
                return []
            return [dict(row) for row in db.execute("""
                SELECT * FROM gn_census_matches WHERE boundary_version=? AND census_version=? AND boundary_id=?
                ORDER BY revision DESC LIMIT 100
            """, (boundary_version, census_version, boundary_id))]

    @router.post('/matches/review')
    def review(body: MatchDecision):
        if body.status == 'verified' and not body.authoritative_code_evidence:
            raise HTTPException(422, 'Verified links require an authoritative boundary-to-census code reference')
        return checked(gn_matches.review, db_path(),
                       **body.model_dump(exclude={'authoritative_code_evidence'}))

    @router.post('/catchments')
    def calculate(body: Calculation):
        if body.study_id:
            study = get('studies', body.study_id)
            target = next((site for site in study['sites'] if site['id'] == body.target_id), None)
            if not target:
                raise HTTPException(404, 'Candidate site was not found')
            target = dict(target, kind='site', study_id=body.study_id)
        else:
            target = dict(get('properties', body.target_id), kind='property')
        location = {key: target[key] for key in ('id', 'label', 'kind', 'coordinates', 'study_id') if key in target}
        return dict(checked(gn_catchment.calculate, db_path(), body.boundary_version,
                            body.census_version, location, body.radius, body.include_candidates), approval=None)

    @router.get('/catchments')
    def catchments():
        with gn_boundaries.database(db_path()) as db:
            if not gn_matches.exists(db, 'population_catchment_runs'):
                return []
            return [dict(row) for row in db.execute("""
                SELECT r.id, json_extract(snapshot,'$.target.label') AS label,
                json_extract(snapshot,'$.radius_m') AS radius_m,
                json_extract(snapshot,'$.calculated_at') AS calculated_at,
                EXISTS(SELECT 1 FROM population_evidence_reviews e WHERE e.run_id=r.id) AS approved
                FROM population_catchment_runs r ORDER BY calculated_at DESC LIMIT 100
            """)]

    @router.get('/catchments/{identifier}')
    def catchment(identifier: str):
        with gn_boundaries.database(db_path()) as db:
            return checked(gn_catchment.get_run, db, identifier)

    @router.post('/catchments/{identifier}/approve')
    def approve(identifier: str, body: Approval):
        return checked(gn_catchment.approve, db_path(), identifier, **body.model_dump())

    from api.gn_priority_routes import install as install_priority_routes

    install_priority_routes(router, db_path, rows, save, audit, serialized, shortlist)
    app.include_router(router)
