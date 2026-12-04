import hashlib
import base64
import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from api import main
from api.engine import available, distance, evaluate, GATES

NOW=(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()
POINT=[80.3647,7.4863]


def gates(names=GATES,status='pass'):
    return {k:{'status':status,'evidence':'Fixture inspection reference; NOT real evidence','observed_at':NOW} for k in names}


class EngineTests(unittest.TestCase):
    def test_distance_meters_and_symmetry(self):
        self.assertEqual(distance(POINT,POINT),0)
        a=[80,7];b=[80,7.009]
        self.assertAlmostEqual(distance(a,b),1000.756,delta=1)
        self.assertAlmostEqual(distance(a,b),distance(b,a),places=6)

    def test_missing_and_wrong_sector_do_not_become_zero(self):
        s={'sector':'pharmacy','radius':500,'sites':[{'id':'one','label':'Fixture','coordinates':POINT}]}
        r=evaluate(s,[{'category':'hardware','coordinates':POINT}])['results'][0]
        self.assertIsNone(r['score']);self.assertEqual(r['coverage'],0)
        self.assertIsNone(r['metrics']['competition']['raw']);self.assertIn('hazards',r['unknown_gates'])

    def test_future_or_expired_availability_excluded(self):
        now=datetime.now(timezone.utc)
        p={'status':'verified','evidence':'fixture','verified_at':(now-timedelta(days=8)).isoformat(),'valid_until':(now-timedelta(days=1)).isoformat()}
        self.assertFalse(available(p,now))
        p.update(verified_at=(now+timedelta(hours=1)).isoformat(),valid_until=(now+timedelta(days=1)).isoformat())
        self.assertFalse(available(p,now))
        p['verified_at']=(now-timedelta(minutes=1)).isoformat()
        self.assertTrue(available(p,now))

    def test_hard_fail_overrides_high_score(self):
        obs={k:{'value':'fixture','score':100,'source':'fixture','observed_at':NOW,'rule':'same benchmark','verification':'verified'} for k in ['demand','access','cost','risk']}
        s={'sector':'pharmacy','radius':500,'budget':100,'sites':[{'id':'one','label':'Fixture','coordinates':POINT,'rent':101,'observations':obs,'gates':gates()}]}
        result=evaluate(s,[])['results'][0]
        self.assertEqual(result['score'],100)
        self.assertEqual(result['disposition'],'Not recommended on current evidence')
        self.assertIn('rent ceiling',result['blockers'])

    def test_comparison_requires_same_rubrics_and_sensitivity(self):
        obs={k:{'value':'fixture','score':80,'source':'fixture','observed_at':NOW,'rule':'same benchmark','verification':'verified'} for k in ['demand','access','cost','risk']}
        a={'id':'a','label':'A','coordinates':POINT,'observations':obs,'gates':gates()}
        b=json.loads(json.dumps(a));b['id']='b';b['label']='B'
        for v in b['observations'].values():v['score']=60
        s={'sector':'pharmacy','radius':500,'sites':[a,b]}
        result=evaluate(s,[])
        self.assertEqual(result['results'][0]['rank'],1)
        self.assertEqual(len(result['sensitivity']),8)
        b['observations']['risk']['rule']='different scale'
        result=evaluate(s,[])
        self.assertIsNone(result['results'][0]['rank'])
        self.assertFalse(result['sensitivity'])


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.patches=[patch.object(main,'DB',self.root/'test.sqlite'),patch.object(main,'STORAGE',self.root),patch.object(main,'TOKEN','fixture-secret')]
        for p in self.patches:p.start()
        main.attempts.clear()
        self.client=TestClient(main.app,headers={'X-API-Key':'fixture-secret'})
    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def post(self,url,body=None,code=200):
        r=self.client.post('/api/v1'+url,json=body)
        self.assertEqual(r.status_code,code,r.text[:1500]);return r.json()
    def study(self,mode='KNOWN_SITE_SINGLE',**kwargs):
        return self.post('/studies',{'title':'Fixture study — synthetic test only','client':'Test','mode':mode,'scope':'Kurunegala',**kwargs})
    def site(self,id,**kwargs):
        s=self.post(f'/studies/{id}/sites',{'label':'Fixture premises','coordinates':POINT,**kwargs});return s['sites'][-1]
    def import_pois(self,features=None,**kwargs):
        if features is None:features=[{'type':'Feature','geometry':{'type':'Point','coordinates':POINT},'properties':{'@id':'node/fixture','name':'SYNTHETIC FIXTURE'}}]
        geo={'type':'FeatureCollection','features':features}
        return self.post('/imports',{'source':'Fixture source','license':'Synthetic test fixture','retrieved_at':NOW,'geojson':geo,**kwargs})
    def test_auth_denied_and_documents_gated(self):
        self.assertEqual(self.client.get('/api/v1/workspace',headers={'X-API-Key':'wrong'}).status_code,401)
        self.assertEqual(self.client.get('/api/v1/reports/private',headers={'X-API-Key':'wrong'}).status_code,401)
        self.assertEqual(self.client.get('/api/v1/health').status_code,200)
    def test_auth_throttle(self):
        for _ in range(15):self.client.get('/api/v1/workspace',headers={'X-API-Key':'wrong'})
        self.assertEqual(self.client.get('/api/v1/workspace',headers={'X-API-Key':'wrong'}).status_code,429)
    def test_invalid_coordinates_future_dates_and_cross_object_ids(self):
        s=self.study();self.post(f"/studies/{s['id']}/sites",{'label':'Bad','coordinates':[0,0]},422)
        a=self.site(s['id']);other=self.study()
        body={'factor':'access','value':'Fixture','score':80,'source':'Fixture','observed_at':NOW,'rule':'Fixture rubric','verification':'verified'}
        self.post(f"/studies/{other['id']}/sites/{a['id']}/evidence",body,404)
        body['observed_at']=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
        self.post(f"/studies/{s['id']}/sites/{a['id']}/evidence",body,422)
    def test_candidate_limits_and_single_no_ranking(self):
        s=self.study();self.site(s['id']);self.post(f"/studies/{s['id']}/sites",{'label':'Second','coordinates':POINT},422)
        run=self.post(f"/studies/{s['id']}/analyze")
        self.assertEqual(run['ranking'],'No ranking: one candidate')
        self.assertIsNone(run['results'][0]['score'])
    def test_import_raw_preservation_and_idempotency(self):
        raw='{"type":"FeatureCollection", "features": []}\n'
        a=self.import_pois(raw_geojson=raw);b=self.import_pois(raw_geojson=raw)
        self.assertEqual(a['id'],b['id'])
        self.assertEqual(a['checksum'],hashlib.sha256(raw.encode()).hexdigest())
        self.assertEqual((self.root/'data/raw'/f"{a['checksum']}.geojson").read_bytes(),raw.encode())
    def test_malformed_imports_rejected(self):
        for geo in [[],{'type':'FeatureCollection','features':[None]},{'type':'FeatureCollection','features':[{'geometry':{'type':'Point','coordinates':[90,0]}}]}]:
            self.post('/imports',{'source':'fixture','license':'fixture','retrieved_at':NOW,'geojson':geo},422)
    def test_latest_source_version_and_dedup(self):
        self.import_pois()
        feature={'type':'Feature','geometry':{'type':'Point','coordinates':POINT},'properties':{'@id':'node/fixture'}}
        latest=self.import_pois(features=[feature,feature],retrieved_at=datetime.now(timezone.utc).isoformat())
        self.assertEqual(latest['duplicates'],1)
        self.import_pois(features=[feature],source='Another source')
        s=self.study();self.site(s['id']);r=self.post(f"/studies/{s['id']}/analyze")
        self.assertEqual(r['results'][0]['metrics']['competition']['raw'],1)
        p=self.client.get('/api/v1/pois?category=pharmacy&limit=1').json()
        self.assertEqual(p['total'],1)
    def test_gates_require_dated_evidence(self):
        s=self.study();site=self.site(s['id'])
        self.post(f"/studies/{s['id']}/sites/{site['id']}/gates",{'hazards':{'status':'pass'}},422)
        self.post(f"/studies/{s['id']}/sites/{site['id']}/gates",gates())
    def test_reproducible_snapshot_and_review_invalidation(self):
        s=self.study();site=self.site(s['id']);a=self.post(f"/studies/{s['id']}/analyze")
        self.post(f"/studies/{s['id']}/review")
        b=self.post(f"/studies/{s['id']}/analyze")
        self.assertEqual(a['snapshot_hash'],b['snapshot_hash'])
        self.assertEqual(a['results'],b['results'])
        self.post(f"/studies/{s['id']}/review")
        self.post(f"/studies/{s['id']}/sites/{site['id']}/evidence",{'factor':'risk','value':'Fixture','score':50,'source':'Fixture source','observed_at':NOW,'rule':'Fixture benchmark','verification':'unverified'})
        self.assertEqual(self.client.get(f"/api/v1/studies/{s['id']}/report").status_code,422)
        self.assertEqual(self.client.get(f"/api/v1/runs/{a['id']}").status_code,200)
    def test_reviewed_pdf_is_cached_and_snapshot_preserved(self):
        s=self.study();self.site(s['id']);self.import_pois()
        self.post(f"/studies/{s['id']}/analyze")
        self.assertEqual(self.client.get(f"/api/v1/studies/{s['id']}/report").status_code,422)
        self.post(f"/studies/{s['id']}/review")
        a=self.client.get(f"/api/v1/studies/{s['id']}/report")
        self.assertEqual(a.status_code,200,a.text[:500] if a.status_code!=200 else '')
        self.assertTrue(a.content.startswith(b'%PDF-'))
        b=self.client.get(f"/api/v1/studies/{s['id']}/report")
        self.assertEqual(a.content,b.content)
        self.assertEqual(len(main.rows('reports')),1)
        report_id=a.headers['X-Report-ID']
        self.assertEqual(self.client.get(f'/api/v1/reports/{report_id}?download=true').content,a.content)
        (self.root/'report.pdf').write_bytes(a.content)
        import subprocess
        text=subprocess.check_output(['pdftotext',str(self.root/'report.pdf'),'-']).decode()
        for expected in ('N/A', 'Preliminary Market Screening Report', 'Unresolved',
                         'final suitability not established', 'Boundary and point fallback'):
            self.assertIn(expected,text)
        self.assertNotIn('SHA-256',text)
        self.assertEqual(self.client.get(f"/api/v1/studies/{s['id']}/report?report_type=detailed").status_code,422)
        appendix = self.client.get(f"/api/v1/studies/{s['id']}/report?appendix=true")
        self.assertEqual(appendix.status_code,200)
        self.assertNotEqual(appendix.headers['X-Report-ID'],report_id)
        detail = subprocess.run(['pdftotext','-','-'],input=appendix.content,capture_output=True,check=True).stdout.decode()
        for expected in ('Technical evidence appendix','SHA-256','Fixture source'):
            self.assertIn(expected,detail)
        self.assertEqual(self.client.get(f'/api/v1/reports/{report_id}?download=true').content,a.content)
    def test_discovery_abstains_without_fake_areas(self):
        s=self.study(mode='DISCOVERY_NO_SITE');run=self.post(f"/studies/{s['id']}/analyze")
        self.assertIn('No defensible area shortlist',run['discovery'])
        short=self.client.get(f"/api/v1/studies/{s['id']}/property-shortlist").json()
        self.assertFalse(short['final'])
        self.assertIn('No verified matching property',short['message'])
    def property_fixture(self,**kwargs):
        return self.post('/properties',{'label':'SYNTHETIC FIXTURE listing','coordinates':POINT,'rent':100,'area':80,'source':'Fixture owner permission','usage_rights':'Testing only',**kwargs})
    def verify(self,p,**kwargs):
        return self.post(f"/properties/{p['id']}/availability-checks",{'status':'verified','verified_at':NOW,'evidence':'Synthetic direct confirmation fixture','method':'owner confirmation',**kwargs})
    def test_property_matching_and_unavailable_transition(self):
        s=self.study(mode='DISCOVERY_NO_SITE',search_center=POINT,budget=200,min_area=50)
        p=self.property_fixture();self.verify(p)
        url=f"/api/v1/studies/{s['id']}/property-shortlist"
        self.assertFalse(self.client.get(url).json()['final'])
        self.post(f"/studies/{s['id']}/property-matches/{p['id']}",{'gates':gates((*GATES,'operations','affordability')),'rationale':'Synthetic fixture suitability review'})
        self.assertEqual(len(self.client.get(url).json()['final']),1)
        self.verify(p,status='unavailable')
        self.assertFalse(self.client.get(url).json()['final'])
        self.assertEqual(len(main.rows('availability_checks')),2)
    def test_expired_land_and_budget_do_not_enter_shortlist(self):
        s=self.study(mode='DISCOVERY_NO_SITE',search_center=POINT,budget=90)
        p=self.property_fixture();self.verify(p)
        self.post(f"/studies/{s['id']}/property-matches/{p['id']}",{'gates':gates((*GATES,'operations','affordability')),'rationale':'Synthetic fixture suitability review'})
        self.assertFalse(self.client.get(f"/api/v1/studies/{s['id']}/property-shortlist").json()['final'])
        land=self.property_fixture(transaction='land',asking_price=1000)
        self.verify(land,verified_at=(datetime.now(timezone.utc)-timedelta(days=9)).isoformat())
        self.assertFalse(available(main.get('properties',land['id'])))
    def test_land_needs_buildability_evidence(self):
        s=self.study(mode='DISCOVERY_NO_SITE',search_center=POINT,transaction='land',acquisition_budget=2000)
        p=self.property_fixture(transaction='land',asking_price=1000);self.verify(p)
        url=f"/api/v1/studies/{s['id']}/property-shortlist"
        self.post(f"/studies/{s['id']}/property-matches/{p['id']}",{'gates':gates((*GATES,'operations','affordability')),'rationale':'Synthetic fixture suitability review'})
        self.assertFalse(self.client.get(url).json()['final'])
        self.post(f"/studies/{s['id']}/property-matches/{p['id']}",{'gates':gates((*GATES,'operations','affordability','buildability')),'rationale':'Synthetic fixture suitability review'})
        self.assertEqual(len(self.client.get(url).json()['final']),1)
    def test_size_and_unknown_field_validation(self):
        self.assertEqual(self.client.post('/api/v1/imports',content=b'x'*5_000_001).status_code,413)
        self.post('/studies',{'title':'Fixture','mode':'KNOWN_SITE_SINGLE','organization_id':'foreign'},422)
        self.assertEqual(self.client.get('/api/v1/pois?bbox=bad').status_code,422)


    def test_curated_area_polygon_count_and_abstention(self):
        s=self.study(mode='DISCOVERY_NO_SITE')
        geometry={'type':'Polygon','coordinates':[[[80.36,7.48],[80.37,7.48],[80.37,7.49],[80.36,7.49],[80.36,7.48]]]}
        area=self.post(f"/studies/{s['id']}/areas",{'label':'SYNTHETIC town polygon','level':'town','geometry':geometry,'source':'Synthetic boundary fixture','observed_at':NOW})['areas'][0]
        self.import_pois()
        for factor in ['demand','access','cost','risk']:
            self.post(f"/studies/{s['id']}/areas/{area['id']}/evidence",{'factor':factor,'value':'Synthetic proxy fixture','score':80,'source':'Synthetic observation','observed_at':NOW,'rule':'Same synthetic market rubric','verification':'verified'})
        self.post(f"/studies/{s['id']}/areas/{area['id']}/gates",gates(['permissions','access','hazards']))
        run=self.post(f"/studies/{s['id']}/analyze")
        self.assertEqual(run['results'][0]['kind'],'area')
        self.assertEqual(run['results'][0]['metrics']['competition']['raw'],1)
        self.assertEqual(run['area_shortlist'],[area['id']])
        self.assertIn('not available properties',run['discovery'])
        self.assertFalse(self.client.get(f"/api/v1/studies/{s['id']}/property-shortlist").json()['final'])
        self.post(f"/studies/{s['id']}/review")
        self.assertTrue(self.client.get(f"/api/v1/studies/{s['id']}/report").content.startswith(b'%PDF'))
    def test_invalid_and_self_intersecting_polygons(self):
        s=self.study(mode='DISCOVERY_NO_SITE')
        for ring in [[[80.36,7.48],[80.37,7.49],[80.36,7.49],[80.37,7.48],[80.36,7.48]],[[80.36,7.48],[80.37,7.48],[80.37,7.49]]]:
            self.post(f"/studies/{s['id']}/areas",{'label':'Fixture invalid polygon','geometry':{'type':'Polygon','coordinates':[ring]},'source':'Fixture source','observed_at':NOW},422)

    def test_original_file_bytes_include_bom_and_newlines(self):
        original=b'\xef\xbb\xbf{"type":"FeatureCollection", "features": []}\r\n'
        result=self.post('/imports',{'source':'Fixture source','license':'Synthetic fixture','retrieved_at':NOW,'raw_base64':base64.b64encode(original).decode()})
        self.assertEqual(result['checksum'],hashlib.sha256(original).hexdigest())
        self.assertEqual((self.root/'data/raw'/f"{result['checksum']}.geojson").read_bytes(),original)

    def test_historical_report_keeps_available_property_snapshot(self):
        s=self.study(mode='DISCOVERY_NO_SITE',search_center=POINT,budget=200)
        p=self.property_fixture();self.verify(p)
        self.post(f"/studies/{s['id']}/property-matches/{p['id']}",{'gates':gates((*GATES,'operations','affordability')),'rationale':'Synthetic fixture suitability review'})
        self.post(f"/studies/{s['id']}/analyze");self.post(f"/studies/{s['id']}/review")
        old=self.client.get(f"/api/v1/studies/{s['id']}/report");old_id=old.headers['X-Report-ID']
        self.verify(p,status='unavailable')
        new=self.client.get(f"/api/v1/studies/{s['id']}/report")
        self.assertNotEqual(old_id,new.headers['X-Report-ID'])
        self.assertEqual(self.client.get(f'/api/v1/reports/{old_id}?download=true').content,old.content)
        snapshot=self.client.get(f'/api/v1/reports/{old_id}').json()['snapshot']
        self.assertEqual(snapshot['properties']['final'][0]['id'],p['id'])
        workspace=self.client.get('/api/v1/workspace').json()
        self.assertEqual(len(workspace['reports']),2)
        self.assertNotIn('snapshot',workspace['reports'][0])

    def test_browser_referrer_policy_allows_identified_map_requests(self):
        response=self.client.get('/')
        self.assertEqual(response.headers['Referrer-Policy'],'strict-origin-when-cross-origin')
        self.assertEqual(self.client.get('/api/v1/workspace').headers['Cache-Control'],'no-store')

if __name__=='__main__':unittest.main()
