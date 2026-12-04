import sqlite3
from datetime import datetime, timedelta, timezone

import test_business
from api import main
import unittest


class ResearchTaskTests(unittest.TestCase):
    setUp = test_business.BusinessSliceTests.setUp
    call = test_business.BusinessSliceTests.call

    def project(self, name, deadline=None):
        client=self.call('POST','/clients',dict(name=name,industry='pharmacy'),201)
        project=self.call('POST','/projects',dict(client_id=client['id'],name=name+' assessment',
                          package='SITE_ASSESSMENT',workflow='KNOWN_LOCATION',industry='pharmacy',
                          agreed_delivery=deadline),201)
        study=self.call('POST','/studies',dict(title=name+' study',mode='KNOWN_SITE_SINGLE',
                        sector='pharmacy',budget=100000))
        base='/studies/'+study['id']
        self.call('PUT',base+'/assessment/profile',{'profile_id':'pharmacy-assessment-v1'})
        site=self.call('POST',base+'/sites',dict(label='Synthetic candidate',coordinates=[80.3647,7.4863]))['sites'][0]
        route='/projects/'+project['id']
        self.call('POST',route+'/studies',{'study_id':study['id']})
        return route,base,study['id'],site['id']

    def observation(self,base,site,reviewed=False):
        self.call('POST',base+'/assessment/'+site+'/evidence',dict(indicator_id='market_demand',
                  value='Fictional scoped observation',score=75,source='TEST FIXTURE',
                  observed_at=(datetime.now(timezone.utc)-timedelta(minutes=2)).isoformat(),
                  rule='Synthetic QA rubric only',reviewed=reviewed,reviewer='Fixture analyst' if reviewed else None))
        return main.rows('evidence_items')[-1]['id']

    def test_generation_migration_and_persistence(self):
        route,base,study,site=self.project('Synthetic Kurunegala pharmacy','2020-01-01')
        path=route+'/tasks'
        self.assertEqual(self.call('GET',path)['items'],[])
        with sqlite3.connect(main.DB) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='research_tasks'").fetchone())
        baseline=self.call('GET',route+'/readiness')['studies'][0]['candidates'][0]
        self.assertEqual(baseline['coverage'],0)
        self.assertGreater(self.call('POST',path+'/generate')['created'],0)
        tasks=self.call('GET',path)
        self.assertTrue(tasks['scope_review'])
        first=tasks['items'][0]
        self.assertEqual((first['priority'],first['study_id'],first['candidate_id'],first['due_date']),
                         ('CRITICAL',study,site,'2020-01-01'))
        self.assertTrue(first['overdue'])
        taskpath=path+'/'+first['id']
        fields={k:first[k] for k in ('title','description','category','priority','study_id','candidate_id',
                                     'subject','due_date','required_evidence')}
        self.call('PUT',taskpath,fields | {'notes':'Fixture notes','analyst':'QA analyst'})
        self.call('PUT',taskpath+'/status',{'status':'IN_PROGRESS'})
        self.assertEqual(self.call('POST',path+'/generate')['created'],0)
        self.assertEqual(self.call('GET',taskpath)['notes'],'Fixture notes')
        self.assertEqual(self.call('GET',taskpath)['status'],'IN_PROGRESS')
        with sqlite3.connect(main.DB) as db:
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(len(db.execute('PRAGMA foreign_key_list(research_tasks)').fetchall()),3)
            self.assertIsNotNone(db.execute('SELECT id FROM research_tasks WHERE id=?',(first['id'],)).fetchone())
        self.assertEqual(self.call('GET',route+'/readiness')['studies'][0]['candidates'][0]['coverage'],0)

    def test_evidence_transitions_associations_and_scoring(self):
        route,base,study,site=self.project('Synthetic owner')
        other,other_base,other_study,other_site=self.project('Synthetic other owner')
        path=route+'/tasks'
        wrong=self.observation(other_base,other_site)
        correct=self.observation(base,site)
        fields=dict(title='Verify demand survey',category='CUSTOMER_SURVEY',study_id=study,candidate_id=site,
                    subject='market_demand')
        self.call('POST',path,fields | {'study_id':other_study},422)
        self.call('POST',path,fields | {'candidate_id':other_site},422)
        self.call('POST',path,fields | {'evidence_id':wrong},422)
        task=self.call('POST',path,fields,201)
        self.call('GET',other+'/tasks/'+task['id'],expected=404)
        taskpath=path+'/'+task['id']
        self.call('PUT',taskpath+'/status',{'status':'SUBMITTED'},422)
        self.call('PUT',taskpath,fields | {'evidence_id':correct,'source_link':'https://example.test/survey'})
        option,=self.call('GET',path+'/evidence-options?study_id='+study+'&candidate_id='+site)
        self.assertEqual(option['id'],correct)
        self.call('PUT',taskpath+'/status',{'status':'SUBMITTED'})
        result=self.call('PUT',taskpath+'/status',{'status':'COMPLETED'})
        self.assertTrue(result['completed_at'])
        row,=self.call('GET',path+'?status=COMPLETED')['items']
        self.assertEqual(row['evidence_status'],'Data awaiting analyst review')
        run=self.call('POST',base+'/analyze')
        self.assertIsNone(run['results'][0]['score'])
        self.assertEqual(run['results'][0]['coverage'],0)
        self.assertEqual(self.client.get('/api/v1'+base+'/report').status_code,422)
        reviewed=self.observation(base,site,True)
        self.assertEqual(self.call('GET',path)['items'][0]['evidence_status'],'Historical evidence; link the current observation')
        self.call('PUT',taskpath,fields | {'evidence_id':reviewed})
        self.assertEqual(self.call('GET',path)['items'][0]['evidence_status'],'Qualified')
        result=self.call('POST',base+'/analyze')['results'][0]
        self.assertEqual(result['coverage'],12.5)
        self.assertIsNone(result['score'])
        failure=self.client.get('/api/v1'+path,headers={'X-API-Key':'wrong'})
        self.assertEqual(failure.status_code,401)
