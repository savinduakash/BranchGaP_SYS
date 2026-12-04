import base64
import csv
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from api import main
from api.engine import evaluate
from scripts.import_gn_census import FIELDS, ingest
from test_gn_boundaries import collection, feature


class PopulationScoringTests(unittest.TestCase):
    def test_scoring_requires_opt_in_complete_reviewed_evidence_and_original_coverage(self):
        site = dict(id='one', label='Fixture', coordinates=[80, 7], observations={})
        study = dict(sector='pharmacy', radius=500, sites=[site])
        run = dict(complete=True, approval={'reviewer':'Fixture'}, verified_estimate=75,
                   radius_m=500, census_version='census', boundary_version='boundary',
                   calculation_version='algorithm')
        evidence = {'one': run}
        self.assertNotIn('population_context', evaluate(study, [], population_evidence=evidence)['weights'])
        study['population_scoring'] = dict(weight=10, sector='pharmacy', minimum=50, maximum=100,
                                           rationale='Fixture population context rubric')
        for change in ({'approval':None}, {'complete':False}, {'stale':True}):
            result = evaluate(study, [], population_evidence={'one':run | change})
            self.assertNotIn('population_context', result['weights'])
        result = evaluate(study, [], population_evidence=evidence)['results'][0]
        self.assertEqual(result['metrics']['population_context']['score'], 100)
        self.assertIsNone(result['score'])
        for key in ('demand','access','cost'):
            site['observations'][key] = dict(verification='verified', source='Fixture', observed_at='2024',
                                            rule='Fixture rubric', score=50)
        site['gates'] = {'permissions':{'status':'fail','evidence':'Fixture','observed_at':'2024'}}
        result = evaluate(study, [], population_evidence=evidence)['results'][0]
        self.assertGreater(result['score'], 50)
        self.assertIn('permissions', result['blockers'])


class PopulationWorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.database = root / 'test.sqlite'
        for setting, value in [('DB', self.database), ('STORAGE', root), ('TOKEN', 'test-gn-fixture')]:
            patcher = patch.object(main, setting, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        main.attempts.clear()
        self.client = TestClient(main.app, headers={'X-API-Key':'test-gn-fixture'})
        self.addCleanup(self.client.close)

    def call(self, method, path, data=None, status=200):
        response = self.client.request(method, '/api/v1' + path, json=data)
        self.assertEqual(response.status_code, status, response.text[:700])
        return response.json()

    def test_analysis_review_attachment_and_pdf(self):
        self.call('GET', '/workspace')
        csv_path = self.database.with_suffix('.csv')
        with csv_path.open('w') as stream:
            csv.writer(stream).writerows([FIELDS, ['61','03','05','Fixture','DS',100,'2024','Test census']])
        ingest(csv_path, self.database, 'fixture-census')
        polygon = feature('fixture')
        polygon['properties'].update(shapeName='Fixture', ds_name='DS')
        raw = collection(polygon)
        boundary = self.call('POST', '/gn/boundaries',
                             dict(filename='fixture.geojson', source='Fixture', license='Test only',
                                  retrieved_at='2024-01-01T00:00:00Z',
                                  raw_base64=base64.b64encode(raw).decode()))
        versions = dict(boundary_version=boundary['version'], census_version='fixture-census')
        self.assertEqual(self.call('POST', '/gn/matches/propose', versions), {'candidate':1})
        decision = dict(versions, boundary_id='fixture', status='verified', key=['61','03','05'],
                        reviewer='Test analyst', source='Fixture', evidence='Fixture official crosswalk')
        self.call('POST', '/gn/matches/review', decision, status=422)
        study = self.call('POST', '/studies',
                          dict(title='GN fixture study', mode='KNOWN_SITE_SINGLE', scope='Fixture'))
        study_path = '/studies/' + study['id']
        study = self.call('POST', study_path+'/sites', dict(label='Fixture site', coordinates=[80.005,7.005]))
        request = dict(versions, study_id=study['id'], target_id=study['sites'][0]['id'],
                       radius=500, include_candidates=True)
        draft = self.call('POST', '/gn/catchments', request)
        self.assertIsNone(draft['verified_estimate'])
        self.assertGreater(draft['development_only_candidate_estimate'], 0)
        self.call('POST', study_path+'/population-evidence', {'calculation_id':draft['id']}, status=422)
        self.call('POST', '/gn/matches/review', dict(decision, authoritative_code_evidence=True))
        self.call('POST', '/gn/catchments/'+draft['id']+'/approve',
                  dict(reviewer='Test analyst', evidence='Test coverage review'), status=422)
        run = self.call('POST', '/gn/catchments', request)
        self.assertTrue(run['complete'])
        self.call('POST', '/gn/catchments/'+run['id']+'/approve',
                  dict(reviewer='Test analyst', evidence='Test coverage review'))
        self.call('POST', study_path+'/population-evidence', {'calculation_id':run['id']})
        self.call('POST', study_path+'/analyze')
        self.assertEqual(self.client.get('/api/v1'+study_path+'/report').status_code, 422)
        self.call('POST', study_path+'/review')
        pdf = self.client.get('/api/v1'+study_path+'/report')
        self.assertEqual(pdf.status_code, 200)
        result = subprocess.run(['pdftotext', '-', '-'], input=pdf.content, capture_output=True, check=True)
        report = ' '.join(result.stdout.decode().split())
        for expected in ('Population and Catchment Analysis', 'Area-weighted population estimate',
                         'Estimated population: approximately', 'uniform population',
                         'Geographic coverage 100.0%', 'fixture-census'):
            self.assertIn(expected, report)

        partial = self.call('POST', '/gn/catchments', request | {'radius':3000})
        self.assertFalse(partial['complete'])
        self.assertGreater(partial['verified_estimate'], 0)
        self.call('POST', '/gn/catchments/'+partial['id']+'/approve',
                  dict(reviewer='Test analyst', evidence='Test partial coverage review'))
        self.call('POST', study_path+'/population-evidence', {'calculation_id':partial['id']})
        self.call('POST', study_path+'/analyze')
        self.call('POST', study_path+'/review')
        incomplete_pdf = self.client.get('/api/v1'+study_path+'/report')
        self.assertEqual(incomplete_pdf.status_code, 200)
        self.assertNotEqual(incomplete_pdf.headers['X-Report-ID'], pdf.headers['X-Report-ID'])
        result = subprocess.run(['pdftotext', '-', '-'], input=incomplete_pdf.content,
                                capture_output=True, check=True)
        report = ' '.join(result.stdout.decode().split())
        self.assertIn('Whole-catchment population unavailable', report)
        self.assertNotIn('Estimated population: approximately', report)

    def test_population_routes_require_authentication(self):
        response = self.client.get('/api/v1/gn/datasets', headers={'X-API-Key':'incorrect'})
        self.assertEqual(response.status_code, 401)
