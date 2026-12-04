"""Project work items. Evidence decisions remain in the assessment ledger."""
import json
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal['DATA_IMPORT','SOURCE_REVIEW','COMPETITOR_VERIFICATION','PROPERTY_VERIFICATION',
                   'SITE_INSPECTION','CUSTOMER_SURVEY','ROAD_ACCESS_CHECK','HAZARD_REVIEW',
                   'REGULATORY_CHECK','COST_VERIFICATION','ANALYST_REVIEW']
Priority = Literal['LOW','MEDIUM','HIGH','CRITICAL']
Status = Literal['TODO','IN_PROGRESS','BLOCKED','SUBMITTED','COMPLETED','CANCELLED']
TERMINAL = {'COMPLETED','CANCELLED'}
TRANSITIONS = {
    'TODO': {'IN_PROGRESS','BLOCKED','SUBMITTED','COMPLETED','CANCELLED'},
    'IN_PROGRESS': {'TODO','BLOCKED','SUBMITTED','COMPLETED','CANCELLED'},
    'BLOCKED': {'TODO','IN_PROGRESS','SUBMITTED','CANCELLED'},
    'SUBMITTED': {'IN_PROGRESS','BLOCKED','COMPLETED','CANCELLED'},
    'COMPLETED': set(), 'CANCELLED': set(),
}


class TaskInput(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    title: str = Field(min_length=3,max_length=180)
    description: str = Field(default='',max_length=5000)
    category: Category
    priority: Priority = 'MEDIUM'
    analyst: str = Field(default='',max_length=180)
    due_date: date | None = None
    study_id: str | None = Field(default=None,min_length=1,max_length=80)
    candidate_id: str | None = Field(default=None,min_length=1,max_length=80)
    subject: str | None = Field(default=None,min_length=1,max_length=300)
    required_evidence: str = Field(default='',max_length=5000)
    notes: str = Field(default='',max_length=4000)
    evidence_id: str | None = Field(default=None,min_length=1,max_length=80)
    source_version: str | None = Field(default=None,min_length=1,max_length=100)
    source_link: str = Field(default='',max_length=1500)

    @field_validator('source_link')
    @classmethod
    def validate_source_link(cls, value):
        if value:
            parts = urlsplit(value)
            if parts.scheme not in ('https','http') or not parts.hostname or parts.username:
                raise ValueError('Enter a public-format HTTP or HTTPS reference without credentials')
        return value


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Status


def migrate(db):
    """Add task storage on the first write; existing records are left in place."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS research_tasks (
          id TEXT PRIMARY KEY NOT NULL,
          project_id TEXT NOT NULL REFERENCES records(id),
          study_id TEXT REFERENCES records(id),
          evidence_id TEXT REFERENCES records(id),
          generated_key TEXT,
          body TEXT NOT NULL,
          UNIQUE(project_id,generated_key)
        )
    """)
    db.execute('CREATE INDEX IF NOT EXISTS research_tasks_project ON research_tasks(project_id)')


def exists(db, name):
    return bool(db.execute('SELECT 1 FROM sqlite_master WHERE type=? AND name=?', ('table',name)).fetchone())


def collect(db, project_id):
    if not exists(db,'research_tasks'):
        return []
    return [json.loads(row[0]) for row in db.execute(
        'SELECT body FROM research_tasks WHERE project_id=? ORDER BY rowid',(project_id,))]


def due_today():
    return datetime.now(ZoneInfo('Asia/Colombo')).date()


def now():
    return datetime.now(timezone.utc).isoformat()


def serialize_task(data, project_id, *, generated_key=None):
    recorded = now()
    return dict(data,id=str(uuid4()),project_id=project_id,status='TODO',created_at=recorded,
                updated_at=recorded,completed_at=None,automatically_generated=generated_key is not None,
                generated_key=generated_key)


def insert(db, row):
    db.execute('INSERT INTO research_tasks VALUES (?,?,?,?,?,?)',
               (row['id'],row['project_id'],row['study_id'],row['evidence_id'],row['generated_key'],json.dumps(row)))


def factor_category(factor):
    key = factor['id']
    if 'review' in factor['state'].casefold():
        return 'ANALYST_REVIEW'
    if key=='population_context':
        return 'SOURCE_REVIEW'
    if key in ('competitive_gap','competition'):
        return 'COMPETITOR_VERIFICATION'
    if key in ('market_demand','customer_activity','demand'):
        return 'CUSTOMER_SURVEY'
    if key in ('road_access','pedestrian_transit','access'):
        return 'ROAD_ACCESS_CHECK'
    if key in ('financial_fit','cost'):
        return 'COST_VERIFICATION'
    if key in ('physical_hazards','risk'):
        return 'HAZARD_REVIEW'
    return 'SITE_INSPECTION'


def gate_category(key):
    if key in ('permissions','safety','buildability') or key.startswith('require_'):
        return 'REGULATORY_CHECK'
    if key in ('access','search_area'):
        return 'ROAD_ACCESS_CHECK'
    if key=='hazards':
        return 'HAZARD_REVIEW'
    if key in ('price','rent ceiling'):
        return 'COST_VERIFICATION'
    if key in ('availability','transaction','area','control'):
        return 'PROPERTY_VERIFICATION'
    return 'SITE_INSPECTION'


def proposals(project, readiness):
    due = project.get('agreed_delivery') or project.get('requested_completion')
    for study in readiness['studies']:
        study_id = study['study_id']
        if not study['candidates']:
            if study.get('next_action'):
                yield json.dumps([study_id,None,'study-setup']), dict(
                    title='Prepare candidates for evidence review',description=study['next_action'],
                    required_evidence='A saved candidate or sourced discovery result',
                    category='ANALYST_REVIEW',priority='HIGH',study_id=study_id,due_date=due)
            continue
        for candidate in study['candidates']:
            batches = {}
            for factor in candidate['factors']:
                if (not factor['weight'] and factor['id']!='population_context' or not factor['next_action']
                        or factor['state'].startswith('Irrelevant')):
                    continue
                category = factor_category(factor)
                batches.setdefault(category,[]).append((factor['id'],f"{factor['label']}: {factor['next_action']}",False))
            for gate in candidate['constraints']:
                if gate['status'] in ('unresolved','fail'):
                    category = gate_category(gate['id'])
                    batches.setdefault(category,[]).append((gate['id'],f"{gate['label']}: obtain dated verification",True))
            for category, gaps in batches.items():
                critical = any(is_gate for _,_,is_gate in gaps)
                subject = gaps[0][0] if len(gaps)==1 else None
                key = json.dumps([study_id,candidate['id'],category])
                yield key, dict(title=f"{category.replace('_',' ').capitalize()} · {candidate['label']}"[:180],
                    description='Review these readiness gaps together. Use shared source records where permitted.',
                    required_evidence='\n'.join(message for _,message,_ in gaps)[:5000],
                    category=category,priority='CRITICAL' if critical else 'HIGH',
                    subject=subject,study_id=study_id,candidate_id=candidate['id'],due_date=due)


def install(router, db_path, get, rows, audit, serialized, project_readiness):
    from api.gn_boundaries import database
    prefix='/projects/{project_id}/tasks'

    def project_for(project_id, writable=False):
        project = get('projects',project_id)
        if writable and project['status'] in ('CANCELLED','CLOSED','DELIVERED'):
            raise HTTPException(422,'This project is closed to task changes')
        return project

    def check_links(project, body, db):
        def reject(message):
            raise HTTPException(422,message)
        study_id=body.get('study_id')
        candidate_id=body.get('candidate_id')
        if study_id and study_id not in project['study_ids']:
            reject('Study is outside this project')
        if candidate_id and not study_id:
            reject('A candidate requires its linked study')
        if study_id:
            study=get('studies',study_id)
            if candidate_id and not any(c['id']==candidate_id for c in study['sites']+study.get('areas',[])):
                reject('Candidate is outside the selected study')
        evidence_id=body.get('evidence_id')
        if evidence_id:
            evidence=get('evidence_items',evidence_id)
            if (not study_id or evidence.get('study_id')!=study_id
                or (candidate_id and evidence.get('candidate_id')!=candidate_id)
                or (body.get('subject') and body['subject'] != evidence.get('indicator_id',evidence.get('factor')))):
                reject('Evidence is outside the task study, candidate or indicator')
            if not any(c['id']==evidence.get('candidate_id') for c in study['sites']+study.get('areas',[])):
                reject('Evidence candidate is no longer in the selected study')
        if body.get('source_version') and (not exists(db,'geo_versions') or not db.execute(
            'SELECT 1 FROM geo_versions WHERE id=?',(body['source_version'],)).fetchone()):
            reject('Unknown shared geographic source version')

    def find(db, project_id, task_id):
        row=db.execute('SELECT body FROM research_tasks WHERE project_id=? AND id=?',(project_id,task_id)).fetchone() if exists(db,'research_tasks') else None
        if row is None:
            raise HTTPException(404,'Research task not found')
        return json.loads(row[0])

    @router.get(prefix)
    def task_list(project_id: str, status: Status | None=None, priority: Priority | None=None, category: Category | None=None):
        project_for(project_id)
        with database(db_path()) as db:
            items=collect(db,project_id)
        ready = project_readiness(project_id) if any(item['evidence_id'] for item in items) else {'studies':[]}
        metrics={(s['study_id'],c['id'],f['id']):f['state'] for s in ready['studies'] for c in s['candidates'] for f in c['factors']}
        today=due_today()
        counts=dict(outstanding=0,overdue=0,due_soon=0,critical=0,submitted=0,completed=0)
        for row in items:
            active=row['status'] not in TERMINAL
            due=date.fromisoformat(row['due_date']) if row['due_date'] else None
            row['overdue']=bool(active and due and due<today)
            row['due_soon']=bool(active and due and today<=due<=today+timedelta(days=3))
            for key,value in [('outstanding',active),('overdue',row['overdue']),('due_soon',row['due_soon']),
                              ('critical',active and row['priority']=='CRITICAL'),('submitted',row['status']=='SUBMITTED'),
                              ('completed',row['status']=='COMPLETED')]:
                counts[key]+=int(value)
            row['evidence_status']='No evidence linked'
            if row['evidence_id']:
                evidence=get('evidence_items',row['evidence_id'])
                study=get('studies',evidence['study_id'])
                candidate=next((c for c in study['sites']+study.get('areas',[]) if c['id']==evidence['candidate_id']),{})
                field=evidence.get('indicator_id',evidence.get('factor'))
                ledger='assessment_observations' if 'indicator_id' in evidence else 'observations'
                current=(candidate.get(ledger) or {}).get(field,{})
                state=metrics.get((study['id'],candidate.get('id'),field))
                row['evidence_status'] = state or 'Linked evidence requires assessment review'
                if not current or not all(evidence.get(k)==v for k,v in current.items()):
                    row['evidence_status']='Historical evidence; link the current observation'
        visible=[item for item in items if all(not value or item[k]==value for k,value in
                                               [('status',status),('priority',priority),('category',category)])]
        order={'CRITICAL':0,'HIGH':1,'MEDIUM':2,'LOW':3}
        visible.sort(key=lambda item:(item['status'] in TERMINAL,order[item['priority']],item['due_date'] or '9999-12-31'))
        return dict(items=visible,summary=counts,scope_review=bool(counts['overdue'] and any(
            r['overdue'] and r['priority']=='CRITICAL' for r in items)))

    @router.post(prefix,status_code=201)
    @serialized
    def create(project_id: str, body: TaskInput):
        project=project_for(project_id,True)
        row=serialize_task(body.model_dump(mode='json'),project_id)
        if row['due_date'] is None:
            row['due_date']=project.get('agreed_delivery') or project.get('requested_completion')
        with database(db_path(),write=True) as db:
            migrate(db)
            check_links(project,row,db)
            insert(db,row)
        audit('research_task.created',row['id'],{'project_id':project_id})
        return row

    @router.post(prefix+'/generate')
    @serialized
    def generate(project_id: str):
        project=project_for(project_id,True)
        readiness=project_readiness(project_id)
        batch=list(proposals(project,readiness))
        created=[]
        with database(db_path(),write=True) as db:
            migrate(db)
            stored={row['generated_key'] for row in collect(db,project_id) if row['generated_key']}
            for key, data in batch:
                if key in stored:
                    continue
                row=serialize_task(TaskInput(**data).model_dump(mode='json'),project_id,generated_key=key)
                check_links(project,row,db)
                insert(db,row)
                created.append(row['id'])
        if created:
            audit('research_tasks.generated',project_id,{'task_ids':created})
        return dict(created=len(created),existing=len(batch)-len(created),next_action=readiness['next_action'])

    @router.get(prefix+'/evidence-options')
    def evidence_options(project_id: str,study_id: str,candidate_id: str | None=None):
        project=project_for(project_id)
        with database(db_path()) as db:
            check_links(project,{'study_id':study_id,'candidate_id':candidate_id},db)
        study=get('studies',study_id)
        candidates={c['id'] for c in study['sites']+study.get('areas',[])}
        return [dict(id=row['id'],indicator=row.get('indicator_id',row.get('factor')),
                     observed_at=row.get('observed_at'),candidate_id=row['candidate_id'])
                for row in reversed(rows('evidence_items')) if row.get('study_id')==study_id
                and row.get('candidate_id') in candidates and (not candidate_id or row['candidate_id']==candidate_id)]

    @router.get(prefix+'/{task_id}')
    def task(project_id: str,task_id: str):
        project_for(project_id)
        with database(db_path()) as db:
            return find(db,project_id,task_id)

    @router.put(prefix+'/{task_id}')
    @serialized
    def update(project_id: str,task_id: str,body: TaskInput):
        project=project_for(project_id,True)
        with database(db_path(),write=True) as db:
            row=find(db,project_id,task_id)
            changes=body.model_dump(mode='json')
            if row['automatically_generated'] and any(changes[k]!=row[k] for k in ('study_id','candidate_id','category','subject')):
                raise HTTPException(422,'Generated task association is fixed')
            if row['status']=='SUBMITTED' and any(changes[k]!=row[k] for k in ('study_id','candidate_id','subject','evidence_id')):
                raise HTTPException(422,'Move the task back to in progress before changing its submitted evidence')
            check_links(project,changes,db)
            row.update(changes,updated_at=now())
            db.execute('UPDATE research_tasks SET study_id=?,evidence_id=?,body=? WHERE project_id=? AND id=?',
                (row['study_id'],row['evidence_id'],json.dumps(row),project_id,task_id))
        audit('research_task.updated',task_id,{'project_id':project_id})
        return row

    @router.put(prefix+'/{task_id}/status')
    @serialized
    def change(project_id: str,task_id: str,body: Decision):
        project=project_for(project_id,True)
        with database(db_path(),write=True) as db:
            row=find(db,project_id,task_id)
            if body.status not in TRANSITIONS[row['status']]:
                raise HTTPException(422,'Task status transition is unavailable')
            if body.status=='SUBMITTED':
                if not row['evidence_id']:
                    raise HTTPException(422,'Link a saved evidence item before submitting')
                check_links(project,row,db)
            row.update(status=body.status,updated_at=now(),completed_at=now() if body.status=='COMPLETED' else None)
            db.execute('UPDATE research_tasks SET body=? WHERE project_id=? AND id=?',(json.dumps(row),project_id,task_id))
        audit('research_task.status_changed',task_id,{'project_id':project_id,'status':body.status})
        return row
