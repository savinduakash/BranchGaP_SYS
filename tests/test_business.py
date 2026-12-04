import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import main


class BusinessSliceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name,value in [('DB',root/'test.sqlite'),('STORAGE',root),('TOKEN','business-test')]:
            patcher = patch.object(main,name,value)
            patcher.start()
            self.addCleanup(patcher.stop)
        main.attempts.clear()
        self.client = TestClient(main.app,headers={'X-API-Key':'business-test'})
        self.addCleanup(self.client.close)

    def call(self, method, destination, data=None, expected=200):
        response = self.client.request(method,'/api/v1'+destination,json=data)
        self.assertEqual(response.status_code,expected,response.text[:600])
        return response.json()

    def test_client_project_study_and_readiness(self):
        details = dict(name='Fictional Pharmacy SME',industry='pharmacy',town='Kurunegala',
                       customer_type='SME',email='analyst@example.test',phone='000-TEST')
        client = self.call('POST','/clients',details,201)
        self.assertEqual(len(self.call('GET','/clients?q=Fictional')),1)
        updated = self.call('PUT','/clients/'+client['id'],details | {'lead_status':'QUALIFIED'})
        self.assertEqual(updated['created_at'],client['created_at'])
        deadline = (datetime.now(timezone.utc).date()+timedelta(days=14)).isoformat()
        data = dict(client_id=client['id'],name='Fictional pharmacy discovery',industry='pharmacy',
                    workflow='DISCOVERY',package='LOCATION_DISCOVERY',district='Kurunegala',
                    objective='Find candidate premises',requested_completion=deadline,quoted_fee='1000.00')
        self.call('POST','/projects',data | {'client_id':'nonexistent-client'},404)
        self.assertEqual(self.call('GET','/projects'),[])
        project = self.call('POST','/projects',data,201)
        path = '/projects/'+project['id']
        self.assertEqual(project['requested_completion'],deadline)
        self.assertTrue(self.call('GET',path+'/readiness')['next_action'])
        self.call('PUT',path+'/status',{'status':'DELIVERED'},422)
        for state in ('SCOPING','AWAITING_APPROVAL'):
            self.call('PUT',path+'/status',{'status':state})
        self.call('PUT',path+'/status',{'status':'ACTIVE'},422)
        study = self.call('POST','/studies',dict(title='Fictional Kurunegala pharmacy study',mode='DISCOVERY_NO_SITE',
                                              sector='pharmacy',budget=100000,min_area=100))
        self.call('PUT','/studies/'+study['id']+'/assessment/profile',{'profile_id':'pharmacy-assessment-v1'})
        first = self.call('POST',path+'/studies',{'study_id':study['id']})
        self.assertEqual(first,self.call('POST',path+'/studies',{'study_id':study['id']}))
        self.call('PUT',path+'/status',{'status':'ACTIVE'})
        different = self.call('POST','/projects',data | {'name':'Other project'},201)
        self.call('POST','/projects/'+different['id']+'/studies',{'study_id':study['id']},422)
        self.assertEqual(self.call('GET','/clients/'+client['id'])['projects'][0]['id'],project['id'])
        polygon = dict(type='Polygon',coordinates=[[[80.36,7.48],[80.37,7.48],[80.37,7.49],[80.36,7.49],[80.36,7.48]]])
        observed = (datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()
        s_path = '/studies/'+study['id']
        area = self.call('POST',s_path+'/areas',dict(label='Fictional area',geometry=polygon,
                                                   source='TEST FIXTURE only',observed_at=observed))['areas'][0]
        self.call('POST',s_path+'/assessment/'+area['id']+'/evidence',dict(indicator_id='market_demand',
            value='Synthetic unqualified observation',score=80,source='TEST FIXTURE',rule='Example only',
            observed_at=observed,reviewed=False))
        result = self.call('GET',path+'/readiness')['studies'][0]['candidates'][0]
        demand = next(f for f in result['factors'] if f['id']=='market_demand')
        self.assertEqual(demand['state'],'Data awaiting analyst review')
        self.assertEqual(result['coverage'],0)
        self.assertFalse(result['scoring_allowed'])
        self.assertTrue(result['unresolved'])
        snapshot = self.call('GET',s_path)
        self.assertEqual((snapshot['budget'],snapshot['min_area']),(100000,100))
        self.assertNotIn('run',snapshot)
        workspace = self.call('GET','/workspace')
        self.assertNotIn(details['email'],str(workspace))
        response = self.client.get('/api/v1/clients',headers={'X-API-Key':'wrong'})
        self.assertEqual(response.status_code,401)

    def test_mismatched_workflow_cannot_link(self):
        client = self.call('POST','/clients',dict(name='Fictional client',industry='pharmacy'),201)
        project = self.call('POST','/projects',dict(client_id=client['id'],name='Fictional project',
            industry='pharmacy',package='SITE_ASSESSMENT',workflow='KNOWN_LOCATION'),201)
        study = self.call('POST','/studies',dict(title='Fictional discovery',mode='DISCOVERY_NO_SITE'))
        self.call('POST','/projects/'+project['id']+'/studies',{'study_id':study['id']},422)
        legacy = self.call('POST','/studies',dict(title='Fictional legacy site',mode='KNOWN_SITE_SINGLE'))
        self.call('POST','/studies/'+legacy['id']+'/sites',dict(label='Fictional point',coordinates=[80.3647,7.4863]))
        path = '/projects/'+project['id']
        self.call('POST',path+'/studies',{'study_id':legacy['id']})
        readiness = self.call('GET',path+'/readiness')['studies'][0]['candidates'][0]
        self.assertTrue(any(f['id']=='competition' and f['state']=='Missing' for f in readiness['factors']))
