import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import assessment, main

NOW = datetime.now(timezone.utc)
OBSERVED = (NOW - timedelta(minutes=5)).isoformat()
COORD = [80.3647, 7.4863]


def article(profile, grade, at=OBSERVED):
    return dict(score=grade, value='Synthetic measured evidence', source='Fixture fieldwork',
                observed_at=at, reviewed=True, reviewer='Fixture analyst', profile_id=profile['id'],
                rule='Versioned shared test rating rubric')


def site_for(profile, identifier, grade):
    return dict(id=identifier, label='Fixture ' + identifier, coordinates=COORD,
                assessment_observations={i['id']:article(profile, grade) for i in profile['criteria'] if i['weight']},
                assessment_gates={key:dict(status='pass', evidence='Synthetic evidence', observed_at=OBSERVED,
                                           reviewer='Fixture analyst', profile_id=profile['id'])
                                  for key in profile['constraints']},
                assessment_financial=dict(transaction='rent', monthly_rent=1000, monthly_operating=125.25,
                                          deposit=200, setup=525.25, source='Fixture quote', observed_at=OBSERVED,
                                          measured_area_m2=100))


class FrameworkEngineTests(unittest.TestCase):
    def setUp(self):
        self.profile = assessment.build_profile('retail')
        self.study = dict(mode='KNOWN_SITE_COMPARE', sites=[site_for(self.profile,'a',80),
                                                            site_for(self.profile,'b',60)],
                          transaction='rent', radius=500, search_radius_km=2, search_center=COORD,
                          budget=2000, min_area=80)

    def evaluate(self, properties=None, **extra):
        return assessment.evaluate(self.study, self.profile, properties or {}, NOW, **extra)

    def test_profile_weights_and_industry_conditions(self):
        self.assertEqual(self.profile['weights'], dict(zip(assessment.CATEGORIES,[20,15,15,15,10,10,5,5,5])))
        for profile in assessment.profiles():
            self.assertEqual(sum(profile['weights'].values()),100)
            self.assertAlmostEqual(sum(c['weight'] for c in profile['criteria']),100)
            self.assertFalse(set(c['id'] for c in profile['criteria']) & profile['constraints'].keys())
        self.assertIn('require_clinical_operations',assessment.build_profile('healthcare')['constraints'])
        self.assertIn('require_freight_operations',assessment.build_profile('warehouse')['constraints'])
        with self.assertRaises(ValueError):
            assessment.build_profile('retail',weights={'demand':100})

    def test_mandatory_failures_and_unresolved(self):
        first, second = self.study['sites']
        first['assessment_financial']['monthly_rent'] = 3000
        second['assessment_gates'].pop('hazards')
        a,b = self.evaluate()['results']
        self.assertEqual(a['constraints']['price']['status'],'fail')
        self.assertEqual(a['disposition'],'Not recommended on current evidence')
        self.assertEqual(b['constraints']['hazards']['status'],'unresolved')
        self.assertEqual(b['disposition'],'Conditional option')
        self.assertIsNone(b['rank'])

    def test_stale_and_provisional_population_never_increase_coverage(self):
        target = self.study['sites'][0]
        old = (NOW - timedelta(days=500)).isoformat()
        target['assessment_observations'] = {c['id']:article(self.profile,100,old) for c in self.profile['criteria']}
        target['assessment_observations']['population_context'] = article(self.profile,100)
        result = self.evaluate()['results'][0]
        self.assertEqual(result['coverage'],0)
        self.assertIsNone(result['score'])
        self.assertIsNone(result['metrics']['population_context']['score'])

    def test_comparability_sensitivity_and_geographic_scope(self):
        near = dict(category='retail',coordinates=COORD,source='Fixture POIs',observed_at=OBSERVED,import_checksum='fixture')
        far = near | {'coordinates':[80.6,7.7]}
        result = self.evaluate(pois=[near,far])
        self.assertEqual(result['results'][0]['rank'],1)
        self.assertEqual(result['results'][0]['geographic_evidence']['observed_competitors'],1)
        self.assertIn('unknown',result['results'][0]['geographic_evidence']['coverage'])
        self.assertTrue(result['sensitivity'])
        self.study['sites'][1]['assessment_observations']['road_access']['rule']='Different observational methodology'
        result=self.evaluate()
        self.assertFalse(result['sensitivity'])
        self.assertTrue(all(r['rank'] is None for r in result['results']))

    def test_expired_inventory_and_costs(self):
        self.study['sites'][0]['inventory_id']='property-a'
        prop = dict(status='verified', verified_at=(NOW-timedelta(days=2)).isoformat(),
                    valid_until=(NOW-timedelta(hours=1)).isoformat(), evidence='Fixture verification',
                    rent=1000, transaction='rent', floor_area=100)
        first = self.evaluate({'property-a':prop})['results'][0]
        self.assertEqual(first['constraints']['availability']['status'],'unresolved')
        self.assertIsNone(first['rank'])
        self.assertEqual(first['financial']['monthly_cost_lkr'],1125.25)
        self.assertEqual(first['financial']['lease_upfront_lkr'],725.25)
        self.assertIsNone(first['financial']['acquisition_upfront_lkr'])


class FrameworkWorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root=Path(temporary.name)
        for key,value in [('DB',root/'test.sqlite'),('STORAGE',root),('TOKEN','framework-test')]:
            patcher=patch.object(main,key,value)
            patcher.start()
            self.addCleanup(patcher.stop)
        main.attempts.clear()
        self.client=TestClient(main.app,headers={'X-API-Key':'framework-test'})
        self.addCleanup(self.client.close)

    def request(self, method, path, payload=None, status=200):
        response=self.client.request(method,'/api/v1'+path,json=payload)
        self.assertEqual(response.status_code,status,response.text[:650])
        return response.json()

    def test_revision_inventory_and_signed_pdf(self):
        profiles=self.request('GET','/assessment/profiles')
        parent=next(p for p in profiles if p['industry']=='retail')
        weights=parent['weights'] | {'demand':25,'competition':10}
        revision=self.request('POST','/assessment/profiles',dict(parent=parent['id'],label='Fixture revised retail',
                              weights=weights,rationale='Fixture justifies alternate demand and competition weights'))
        prior=next(p for p in self.request('GET','/assessment/profiles') if p['id']==parent['id'])
        self.assertEqual(prior,parent)
        self.assertEqual(revision['parent'],parent['id'])
        study=self.request('POST','/studies',dict(title='Fixture framework discovery',client='Test client',
                                                 mode='DISCOVERY_NO_SITE',scope='Kurunegala',budget=4000))
        url='/studies/'+study['id']
        self.request('PUT',url+'/assessment/profile',{'profile_id':revision['id']})
        listing=self.request('POST','/properties',dict(label='Synthetic inventory candidate',coordinates=COORD,
                             source='Fixture owner',usage_rights='Fixture permission',area=100,floor_area=100,
                             rent=3000,town='Kurunegala'))
        groups=self.request('GET',url+'/assessment/inventory?locality=Kurunegala')
        self.assertEqual([p['id'] for p in groups['unverified']],[listing['id']])
        linked=self.request('POST',url+'/assessment/inventory',{'property_id':listing['id']})
        site=linked['sites'][0]['id']
        self.request('POST',url+'/assessment/'+site+'/evidence',
                     dict(indicator_id='population_context',value='Provisional GN count',score=100,
                          source='Fixture only',rule='A score is not allowed for context',observed_at=OBSERVED),status=422)
        self.request('PUT',url+'/assessment/'+site+'/financial',
                     dict(transaction='rent',monthly_rent=3000,monthly_operating=500,deposit=1000,setup=250,
                          source='Synthetic quote',observed_at=OBSERVED))
        result=self.request('POST',url+'/analyze')
        self.assertEqual(result['profile_version'],revision['id'])
        self.assertFalse(result['eligible_properties'])
        self.assertEqual(result['results'][0]['constraints']['availability']['status'],'unresolved')
        self.request('POST',url+'/review',status=422)
        self.request('POST',url+'/review',dict(analyst='Fixture analyst',
                                               recommendation='Gather current availability and unresolved safety evidence.'))
        response=self.client.get('/api/v1'+url+'/report')
        self.assertEqual(response.status_code,200,response.text[:500])
        pdf=subprocess.run(['pdftotext','-','-'],input=response.content,capture_output=True,check=True)
        content=' '.join(pdf.stdout.decode().split())
        for expected in ('Versioned industry assessment','No suitable available property was identified',
                         '3,500.00 LKR','Fixture analyst','Qualified weight'):
            self.assertIn(expected,content)
        changes=self.request('GET','/workspace')['audit']
        self.assertTrue(any(a['action']=='analysis.reviewed' and a['details']['run_id']==result['id'] for a in changes))
        self.request('POST',f"/properties/{listing['id']}/availability-checks",
                     dict(status='verified',method='owner confirmation',evidence='Fixture current confirmation',
                          verified_at=OBSERVED))
        self.assertEqual(self.client.get('/api/v1'+url+'/report').status_code,422)
        self.assertEqual(self.client.get('/api/v1/reports/'+response.headers['X-Report-ID']+'?download=true').status_code,200)


class GeographicQualificationTests(unittest.TestCase):
    setUp = FrameworkWorkflowTests.setUp
    request = FrameworkWorkflowTests.request

    def test_reviewed_sector_mapping_and_corroborated_evidence(self):
        from api import geodata as geo, geodata_sources as sources
        from test_geodata import OSM
        file=main.STORAGE/'geographic.osm'
        file.write_bytes(OSM)
        rules=sources.rule_set(['pharmacy','roads'])
        version=geo.import_snapshot(main.DB,file,sources.osm_features(file,rules,sources.PILOT),
            sources.osm_metadata('review-fixture',sources.PILOT,rules,'extract',OBSERVED,'Fixture release',
                                 'https://example.test/source'))['version']
        study=self.request('POST','/studies',dict(title='Geographic review fixture',mode='KNOWN_SITE_SINGLE'))
        url='/studies/'+study['id']
        self.request('PUT',url+'/assessment/profile',{'profile_id':'pharmacy-assessment-v1'})
        site=self.request('POST',url+'/sites',dict(label='Synthetic point',coordinates=COORD))['sites'][0]['id']
        evidence=url+'/assessment/'+site+'/evidence'
        def analyzed():
            return self.request('POST',url+'/analyze')['results'][0]
        self.assertEqual(analyzed()['metrics']['competitive_gap']['evidence_state'],'Data imported but not linked')
        preview=self.request('POST',url+'/geodata',dict(target_kind='site',target_id=site,radius=500,versions=[version]))
        self.assertEqual(analyzed()['metrics']['competitive_gap']['evidence_state'],'Data awaiting analyst review')
        body=dict(indicator_id='competitive_gap',value='Synthetic field survey',score=75,source='Fixture survey',
                  observed_at=OBSERVED,rule='Shared rubric and fixture justification',reviewer='Fixture reviewer',
                  reviewed=True,geographic_review_id=preview['id'],field_findings='Synthetic independent survey findings',
                  source_scope_review='Synthetic documentation of collection scope')
        self.request('POST',evidence,body,status=422)
        self.request('POST',evidence,body | {'geographic_rubric':'pharmacy-competition-v1'},status=422)
        review=self.request('POST',url+'/geodata/'+preview['id']+'/approve',
                            dict(reviewer='Fixture reviewer',evidence='Fixture geographic context only'))
        result=analyzed()
        self.assertEqual(result['geographic_evidence']['observed_competitors'],1)
        self.assertEqual(result['metrics']['competitive_gap']['evidence_state'],'Data available but not qualified')
        self.assertEqual(result['coverage'],0)
        valid=body | {'geographic_review_id': review['id'], 'geographic_rubric':'pharmacy-competition-v1'}
        self.request('POST',evidence,valid | {'reviewed':False})
        self.assertEqual(analyzed()['metrics']['competitive_gap']['evidence_state'],'Data awaiting analyst review')
        self.request('POST',evidence,valid)
        result=analyzed()
        self.assertEqual(result['metrics']['competitive_gap']['evidence_state'],'Approved evidence ready for scoring')
        self.assertEqual(result['metrics']['competitive_gap']['score'],75)
        self.assertEqual(result['coverage'],10)
        self.assertIsNone(result['score'])
        self.assertEqual(result['constraints']['hazards']['status'],'unresolved')
