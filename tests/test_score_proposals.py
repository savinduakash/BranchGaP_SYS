import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request
from api.reporting import render_pdf

from api import main, score_proposals
from test_discovery import dataset, study
from test_system import POINT


class ScoreProposalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        database = patch.object(main, 'DB', Path(temporary.name) / 'test.sqlite')
        database.start()
        self.addCleanup(database.stop)
        self.now = datetime.now(timezone.utc)
        self.record = study(title='Isolated pharmacy proposal test', client='', assessment_profile=main.assessment.build_profile('pharmacy'))
        main.save('studies', self.record)
        source = dataset('hospital', [POINT, [POINT[0]+.006, POINT[1]]], 'hospital-source')
        source['retrieved_at'] = (self.now - timedelta(days=1)).isoformat()
        source['verification'] = 'unverified'
        main.save('imports', source)
        self.candidate = main.discover_areas(self.record['id'], main.DiscoveryRequest())['areas'][0]
        self.args = self.record['id'], self.candidate['id']

    def test_measurement_scope_missing_data_and_staleness(self):
        run = main.calculate_score_proposals(*self.args)
        institutions = self.indicator(run)
        self.assertEqual(institutions['metrics'][0]['value'], 2)
        self.assertGreater(institutions['metrics'][1]['value'], 500)
        self.assertLess(institutions['metrics'][1]['value'], 710)
        self.assertIn('straight-line', institutions['metrics'][1]['method'])
        self.assertIsNone(institutions['proposed_score'])
        self.assertEqual(institutions['status'], 'MEASUREMENT_ONLY')
        self.assertTrue(any(row['status'] == 'NOT_CALCULABLE' for row in run['rows']))
        self.assertFalse(main.candidate_score_proposals(*self.args)[0]['stale'])
        with self.assertRaises(HTTPException) as rejected:
            self.review(run, 'approve')
        self.assertEqual(rejected.exception.status_code, 422)
        self.assertEqual(self.review(run, 'request_evidence')['status'], 'NEEDS_REVIEW')
        changed = main.study(self.record['id'])
        changed['budget'] = 300
        main.save('studies', changed)
        self.assertTrue(main.candidate_score_proposals(*self.args)[0]['stale'])
        with self.assertRaises(HTTPException):
            self.review(run, 'request_evidence')

    def test_radius_and_duplicate_ids(self):
        sources = main.rows('imports')
        duplicate = {**sources[0], 'id':'duplicate', 'source_key':'duplicate'}
        point = dict(id='point', coordinates=POINT)
        snapshot = score_proposals.calculate(self.record, point, sources + [duplicate], self.now)
        self.assertEqual(self.indicator(snapshot)['metrics'][0]['value'], 1)
        self.assertEqual(self.indicator(snapshot)['metrics'][1]['value'], 0)

    def test_approval_coverage_hard_constraints_and_stale_invalidation(self):
        scope = main.calculate_score_proposals(*self.args)['scope']
        source = main.rows('imports')[0]
        source.update(verification='verified', coverage_scope=scope, coverage_fraction=1)
        main.save('imports', source)
        rubric = dict(
            industry='pharmacy', indicator='institutions_logistics', geometry_type='Polygon',
            metric='mapped_count', unit='records', required_categories=['hospital'], minimum_completeness=1,
            max_age_days=7, bands=[dict(upper_bound=2, score=75)], justification='Isolated rubric fixture',
            direction='fixture', version='fixture-2', validation_status='validated',
            effective_date=self.now.date().isoformat())
        earlier = {**rubric, 'version':'fixture-1', 'effective_date':'2000-01-01'}
        draft = {**rubric, 'version':'fixture-3', 'validation_status':'draft'}
        with patch.object(score_proposals, 'RUBRICS', (earlier, draft, rubric)):
            run = main.calculate_score_proposals(*self.args)
            self.assertEqual(self.indicator(run)['proposed_score'], 75)
            self.assertEqual(self.indicator(run)['rubric']['version'], 'fixture-2')
            result = main.analyze(self.args[0])['results'][0]
            self.assertEqual(result['coverage'], 0)
            rejected = main.calculate_score_proposals(*self.args)
            self.assertEqual(self.review(rejected, 'reject')['status'], 'REJECTED')
            self.assertEqual(self.review(run, 'approve')['status'], 'APPROVED')
            main.discover_areas(self.args[0], main.DiscoveryRequest())
            result = main.analyze(self.args[0])['results'][0]
            self.assertEqual(result['metrics']['institutions_logistics']['score'], 75)
            self.assertTrue(result['unknown_gates'])
            self.assertIsNone(result['score'])
            source['retrieved_at'] = (self.now - timedelta(days=30)).isoformat()
            main.save('imports', source)
            self.assertTrue(main.candidate_score_proposals(*self.args)[0]['stale'])
            self.assertIn('freshness', self.indicator(main.calculate_score_proposals(*self.args))['reason'])
            self.assertEqual(main.analyze(self.args[0])['results'][0]['coverage'], 0)
            self.assertEqual(len(main.rows('evidence_items')), 1)

    def test_study_boundary(self):
        other = study(id='other', assessment_profile=self.record['assessment_profile'])
        main.save('studies', other)
        with self.assertRaises(HTTPException) as error:
            main.candidate_score_proposals(other['id'], self.candidate['id'])
        self.assertEqual(error.exception.status_code, 404)

    def test_route_authentication(self):
        routes = [route for route in main.app.routes if 'score-proposals' in getattr(route, 'path', '')]
        self.assertEqual(len(routes), 3)
        for route in routes:
            self.assertIn(main.auth, [dependency.call for dependency in route.dependant.dependencies])
        with patch.object(main, 'attempts', main.defaultdict(main.deque)):
            with self.assertRaises(HTTPException) as error:
                main.auth(Request({'type':'http','headers':[]}))
            self.assertEqual(error.exception.status_code, 401)

    @unittest.skipUnless(shutil.which('pdftotext'), 'PDF text extractor unavailable')
    def test_report_separates_measurements_and_scores(self):
        main.calculate_score_proposals(*self.args)
        analysis = main.analyze(self.args[0])
        snapshot = main.study(self.args[0])
        snapshot['reviewed_at'] = analysis['at']
        pdf = render_pdf(snapshot, main.shortlist(self.args[0]), appendix=True)
        content = subprocess.run(['pdftotext', '-', '-'], input=pdf, capture_output=True, check=True).stdout.decode()
        self.assertIn('Technical evidence appendix', content)
        self.assertIn('straight-line from zone bounding-box centre', content)
        self.assertIn('Suggested score N/A', ' '.join(content.split()))

    def test_linked_property_values_remain_context(self):
        property_record = dict(id='listing', source='Fixture listing', transaction='rent', rent=250,
                               floor_area=60, deposit=100, fitout=400)
        record = {**self.record, 'min_area': 50}
        point = dict(id='point', coordinates=POINT)
        snapshot = score_proposals.calculate(record, point, [], self.now, property_record=property_record)
        rows = {row['indicator']: row for row in snapshot['rows']}
        self.assertEqual(rows['financial_fit']['metrics'][0]['value'], 50)
        self.assertEqual(rows['property_fit']['metrics'][0]['id'], 'documented_floor_area')
        point['assessment_financial'] = dict(measured_area_m2=55, transaction='rent',
                                            observed_at=self.now.isoformat(), source='Fixture measured area')
        measured = score_proposals.calculate(record, point, [], self.now, property_record=property_record)
        fit = next(row for row in measured['rows'] if row['indicator']=='property_fit')
        self.assertEqual(fit['metrics'][0]['value'], 5)
        self.assertNotEqual(measured['input_hash'], snapshot['input_hash'])
        self.assertIsNone(rows['financial_fit']['proposed_score'])

    def test_property_indicators_require_a_property_candidate_and_comparison_inputs(self):
        record = {**self.record, 'budget':None, 'min_area':None}
        listing = dict(id='listing', source='Fixture listing', transaction='rent', rent=65000,
                       area=80, floor_area=100, deposit=130000, fitout=250000, status='advertised')
        zone = score_proposals.calculate(record, self.candidate, [], self.now)
        self.assertFalse({'property_fit', 'financial_fit'} & {row['indicator'] for row in zone['rows']})

        point = dict(id='point', coordinates=POINT, inventory_id=listing['id'])
        snapshot = score_proposals.calculate(record, point, [], self.now, property_record=listing)
        rows = {row['indicator']: row for row in snapshot['rows']}
        self.assertEqual(rows['property_fit']['status'], 'NOT_CALCULABLE')
        self.assertEqual({metric['id'] for metric in rows['financial_fit']['metrics']}, {'deposit', 'fitout'})
        self.assertIsNone(rows['financial_fit']['proposed_score'])
        gates = main.assessment.constraints_for(record, point, record['assessment_profile'], listing, self.now)
        self.assertEqual(gates['price']['status'], 'not_applicable')
        self.assertEqual(gates['area']['status'], 'not_applicable')
        self.assertEqual(gates['availability']['status'], 'unresolved')

    def review(self, run, decision):
        return main.review_score_proposal(*self.args, run['id'], main.ScoreProposalReview(
            indicator='institutions_logistics', reviewer='Test reviewer',
            justification='Documented isolated test decision', decision=decision))

    @staticmethod
    def indicator(run):
        return next(r for r in run['rows'] if r['indicator'] == 'institutions_logistics')
