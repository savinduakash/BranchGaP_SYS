import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from api.discovery import discover, property_filter
from api.engine import evaluate
from api import main
import test_system as fixtures
POINT, NOW, gates = fixtures.POINT, fixtures.NOW, fixtures.gates


def study(**changes):
    return {'id':'fixture-study','scope':'Kurunegala','sector':'pharmacy','mode':'DISCOVERY_NO_SITE',
            'search_center':POINT,'search_radius_km':3,'radius':500,'budget':200,
            'transaction':'rent','sites':[],'areas':[],**changes}


def dataset(category,coords,source_id='fixture-source'):
    return {'id':source_id,'source':'Synthetic fixture','source_key':category+source_id,
            'category':category,'retrieved_at':NOW,'checksum':'checksum-'+source_id,
            'license':'Synthetic only','count':len(coords),'coverage':'Fixture only',
            'points':[{'coordinates':p,'name':f'Fixture {i}','category':category,'external_id':f'{category}/{i}'} for i,p in enumerate(coords)]}


class DiscoveryEngineTests(unittest.TestCase):
    def test_no_data_and_competitor_only_abstain(self):
        for imports in [[],[dataset('pharmacy',[POINT])]]:
            result=discover(study(),imports,[])
            self.assertEqual(result['areas'],[])
            self.assertEqual(result['state'],'insufficient_data')

    def test_automatic_zones_without_candidate_input(self):
        imports=[dataset('clinic',[POINT,[POINT[0]+.001,POINT[1]+.001],[POINT[0]+.02,POINT[1]]])]
        a=discover(study(),imports,[]);b=discover(study(),imports,[])
        self.assertGreaterEqual(len(a['areas']),2)
        self.assertEqual(a['input_hash'],b['input_hash'])
        self.assertEqual([x['id'] for x in a['areas']],[x['id'] for x in b['areas']])
        self.assertEqual(a['areas'][0]['discovery_evidence']['anchor_count'],2)
        self.assertEqual(a['areas'][0]['discovery_evidence']['anchor_proxy'],6)
        self.assertFalse(a['areas'][0]['observations'])
        run=evaluate(study(areas=a['areas']),imports[0]['points'])
        self.assertIsNone(run['results'][0]['score'])
        self.assertEqual(run['area_shortlist'],[])
        self.assertIn('proxy only',run['results'][0]['metrics']['demand']['raw'])

    def test_duplicate_anchor_roles_do_not_inflate_proxy(self):
        clinic=dataset('clinic',[POINT],'clinic-source')
        residential=dataset('residential',[POINT],'housing-source')
        clinic['points'][0]['external_id']=residential['points'][0]['external_id']='node/shared-fixture'
        result=discover(study(),[clinic,residential],[])
        self.assertEqual(result['relevant_anchors'],1)
        self.assertEqual(result['areas'][0]['discovery_evidence']['anchor_proxy'],3)

    def test_scope_radius_and_sector_specific_anchors(self):
        imports=[dataset('clinic',[POINT,[81.2,8.1]]),dataset('construction',[[POINT[0]+.001,POINT[1]]])]
        pharmacy=discover(study(),imports,[])
        self.assertEqual(pharmacy['relevant_anchors'],1)
        hardware=discover(study(sector='hardware'),imports,[])
        self.assertEqual(hardware['relevant_anchors'],1)
        self.assertEqual(hardware['areas'][0]['discovery_evidence']['anchors'][0]['category'],'construction')

    def test_preset_and_unknown_region(self):
        self.assertEqual(discover(study(search_center=None),[],[])['center_method'],'approximate town preset')
        with self.assertRaisesRegex(ValueError,'search centre'):
            discover(study(scope='Unknown town',search_center=None),[],[])

    def test_current_inventory_only_and_budget_hard_filters(self):
        now=datetime.now(timezone.utc)
        valid={'id':'p','label':'Synthetic property','source':'Fixture','coordinates':POINT,'status':'verified','evidence':'Fixture confirmation',
               'verified_at':(now-timedelta(hours=1)).isoformat(),'valid_until':(now+timedelta(days=1)).isoformat(),
               'rent':100,'area':80,'transaction':'rent'}
        self.assertTrue(property_filter(study(),valid))
        self.assertFalse(property_filter(study(budget=90),valid))
        self.assertFalse(property_filter(study(min_area=90),valid))
        self.assertFalse(property_filter(study(transaction='buy'),valid))
        for changes in [{'status':'unavailable'},{'status':'reserved'},{'valid_until':(now-timedelta(days=1)).isoformat()}]:
            self.assertFalse(discover(study(),[],[{**valid,**changes}])['areas'])
        result=discover(study(),[],[valid])
        self.assertEqual(result['matching_property_leads'],1)
        self.assertEqual(result['areas'][0]['discovery_evidence']['confirmed_property_count'],1)
        provisional=discover(study(),[],[{**valid,'status':'advertised'}])
        self.assertEqual(provisional['areas'][0]['discovery_evidence']['confirmed_property_count'],0)

    def test_cell_count_and_top_limit_are_bounded(self):
        coords=[[POINT[0]+i*.004,POINT[1]+j*.004] for i in range(-15,16) for j in range(-15,16)]
        result=discover(study(search_radius_km=200),[dataset('clinic',coords)],[],250,3)
        self.assertLessEqual(len(result['areas']),3)
        self.assertGreaterEqual(result['cell_size_m'],20000)


class DiscoveryPersistenceTests(unittest.TestCase):
    def test_rerun_preserves_assessment_evidence_for_unchanged_zone(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(main, 'DB', Path(tmp) / 'test.sqlite'):
            profile = main.assessment.build_profile('pharmacy')
            record = study(assessment_profile=profile)
            main.save('studies', record)
            main.save('imports', dataset('hospital', [POINT]))
            area = main.discover_areas(record['id'], main.DiscoveryRequest())['areas'][0]
            observation = dict(value='Fixture hospital location', source='Fixture map',
                               observed_at=NOW, reviewed=False, score=None, profile_id=profile['id'])
            area['assessment_observations'] = {'institutions_logistics': observation}
            area['assessment_gates'] = {'access': {'status': 'unresolved'}}
            record['areas'] = [area]
            main.save('studies', record)

            refreshed = main.discover_areas(record['id'], main.DiscoveryRequest())['areas'][0]
            self.assertEqual(refreshed['id'], area['id'])
            self.assertEqual(refreshed['assessment_observations'], area['assessment_observations'])
            self.assertEqual(refreshed['assessment_gates'], area['assessment_gates'])
            result = main.analyze(record['id'])['results'][0]
            metric = result['metrics']['institutions_logistics']
            self.assertEqual(metric['raw'], observation['value'])
            self.assertEqual(metric['source'], observation['source'])
            self.assertIsNone(metric['score'])
            self.assertEqual(result['coverage'], 0)

            changed = main.discover_areas(record['id'], main.DiscoveryRequest(cell_size_m=2000))['areas'][0]
            self.assertNotEqual(changed['id'], area['id'])
            self.assertNotIn('assessment_observations', changed)
            self.assertNotIn('assessment_gates', changed)


class DiscoveryApiTests(unittest.TestCase):
    # Reuse only setup/helpers rather than inheriting and rerunning the base tests.
    setUp=fixtures.ApiTests.setUp
    tearDown=fixtures.ApiTests.tearDown
    post=fixtures.ApiTests.post
    create_study=fixtures.ApiTests.study
    import_pois=fixtures.ApiTests.import_pois
    property_fixture=fixtures.ApiTests.property_fixture
    verify=fixtures.ApiTests.verify

    def anchor(self,coords=POINT,category='clinic',**changes):
        return self.post('/data-points',{'label':'Synthetic demand anchor','coordinates':coords,'category':category,
            'source':'Synthetic evidence source','license':'Synthetic testing only','observed_at':NOW,**changes})

    def test_auth_mode_and_bounds(self):
        s=self.create_study()
        self.post(f"/studies/{s['id']}/discover-areas",{},422)
        d=self.create_study(mode='DISCOVERY_NO_SITE',search_center=POINT)
        self.post(f"/studies/{d['id']}/discover-areas",{'cell_size_m':1},422)
        self.post(f"/studies/{d['id']}/discover-areas",{'max_results':11},422)
        self.assertEqual(self.client.post(f"/api/v1/studies/{d['id']}/discover-areas",json={},headers={'X-API-Key':'wrong'}).status_code,401)

    def test_manual_data_survives_and_is_reused_across_studies(self):
        self.anchor();self.anchor([POINT[0]+.002,POINT[1]])
        self.assertEqual(len(main.rows('imports')),2)
        for _ in range(2):
            s=self.create_study(mode='DISCOVERY_NO_SITE',search_center=POINT)
            result=self.post(f"/studies/{s['id']}/discover-areas",{})
            self.assertTrue(result['areas'])
            self.assertEqual(result['relevant_anchors'],2)
        self.assertEqual(self.client.get('/api/v1/pois?category=all').json()['total'],2)

    def test_generated_candidates_review_invalidation_and_provenance(self):
        self.anchor()
        s=self.create_study(mode='DISCOVERY_NO_SITE',search_center=POINT)
        result=self.post(f"/studies/{s['id']}/discover-areas",{})
        area=result['areas'][0]
        run=self.post(f"/studies/{s['id']}/analyze")
        self.assertEqual(run['snapshot']['sources'][0]['category'],'clinic')
        self.assertIsNone(run['results'][0]['score'])
        self.post(f"/studies/{s['id']}/review")
        self.post(f"/studies/{s['id']}/areas/{area['id']}/evidence",{'factor':'access','value':'Synthetic access check','source':'Synthetic access evidence','observed_at':NOW,'rule':'Synthetic comparable rubric','score':80,'verification':'verified'})
        refreshed=self.post(f"/studies/{s['id']}/discover-areas",{})
        self.assertEqual(refreshed['areas'][0]['observations']['access']['score'],80)
        self.assertEqual(self.client.get(f"/api/v1/studies/{s['id']}/report").status_code,422)
        self.assertEqual(len(main.rows('discovery_runs')),2)

    def test_requirements_change_requires_regeneration(self):
        self.anchor();s=self.create_study(mode='DISCOVERY_NO_SITE',search_center=POINT)
        self.post(f"/studies/{s['id']}/discover-areas",{})
        intake={**main.Study.model_validate({k:v for k,v in s.items() if k in main.Study.model_fields}).model_dump(),'search_radius_km':2}
        r=self.client.put(f"/api/v1/studies/{s['id']}",json=intake)
        self.assertEqual(r.status_code,200,r.text)
        self.assertTrue(r.json()['discovery_stale'])
        self.post(f"/studies/{s['id']}/analyze",None,422)
        self.post(f"/studies/{s['id']}/discover-areas",{})
        self.post(f"/studies/{s['id']}/analyze")

    def test_import_anchor_categories_and_pdf_explanation(self):
        self.import_pois(category='clinic')
        s=self.create_study(mode='DISCOVERY_NO_SITE',search_center=POINT)
        result=self.post(f"/studies/{s['id']}/discover-areas",{})
        self.assertTrue(result['areas'])
        self.post(f"/studies/{s['id']}/analyze");self.post(f"/studies/{s['id']}/review")
        r=self.client.get(f"/api/v1/studies/{s['id']}/report")
        self.assertEqual(r.status_code,200)
        self.assertTrue(r.content.startswith(b'%PDF'))
