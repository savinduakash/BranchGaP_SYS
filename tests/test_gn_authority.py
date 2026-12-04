import base64
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import gn_authority, gn_matches, main
from api.gn_boundaries import database
from test_gn_boundaries import RING, collection, feature
from test_gn_matches import MatchFixture


def official(identifier='authority', key=('61', '03', '05'), ring=RING):
    polygon = feature(identifier, dict(type='Polygon', coordinates=[ring]))
    polygon['properties'].update(zip(gn_matches.KEY, key))
    polygon['properties']['gn_name'] = 'Official name differs from provisional name'
    return polygon


class AuthorityTests(MatchFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        gn_matches.propose(self.path, self.version, '2024')
        self.metadata = dict(filename='official-fixture.geojson', source='Test publisher',
                             license='Permission for fixture tests', retrieved_at='2024-01-01T00:00:00Z',
                             source_url='https://example.test/source', release_reference='Synthetic release',
                             provenance='Synthetic mapping for a test fixture only',
                             census_version='2024', provisional_version=self.version)

    def ingest(self, *features):
        return gn_authority.import_authoritative(self.path, collection(*features), **self.metadata)

    def test_invalid_codes_and_duplicate_inputs(self):
        for key, message in [(('61', 3, '05'), 'exact digit strings'),
                             (('61', 'wrong', '05'), 'exact digit strings'),
                             (('61', '3', '05'), 'absent from'),
                             (('61', '03', '06'), 'absent from')]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, message):
                self.ingest(official(key=key))
        with self.assertRaisesRegex(ValueError, 'duplicate census key'):
            self.ingest(official(), official('duplicate'))
        with self.assertRaisesRegex(ValueError, 'duplicate boundary identifier'):
            self.ingest(official(), official(key=('61', '04', '05')))
        self.ingest(official())
        with self.assertRaisesRegex(ValueError, 'already been imported'):
            self.ingest(official())

    def test_authority_validates_projection_and_provenance(self):
        for raw, options, message in [
            (collection(official()), {'source_url':'http://example.test/source'}, 'HTTPS'),
            (collection(official()), {'license':'   '}, 'licence'),
            (collection(official(), crs={'type':'name','properties':{'name':'EPSG:3857'}}), {}, 'EPSG:4326'),
            (collection(official(), metadata={'status':'PROVISIONAL_TEST_ONLY'}), {}, 'provisional'),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                gn_authority.import_authoritative(self.path, raw, **(self.metadata | options))

    def test_reconciliation_and_evidence_gates(self):
        shifted = [[x + 0.005, y] for x, y in RING]
        normalized = self.ingest(official(ring=shifted))
        version = normalized['version']
        with database(self.path) as db:
            report = gn_authority.queue(db, version)
            item, = report['items']
            self.assertEqual(item['match']['status'], 'candidate')
            self.assertEqual(gn_matches.census_key(item['match']), ('61','03','05'))
            self.assertIn('boundary_difference', item['comparison']['flags'])
            self.assertIn('ambiguous_overlap', item['comparison']['flags'])
            self.assertAlmostEqual(item['comparison']['provisional_polygons'][0]['iou'], 1/3, places=3)
            self.assertEqual(report['review_history'], [])
            self.assertEqual(len(report['census_without_official_boundary']), 2)
        values = dict(decision='verified', expected_revision=item['match']['revision'],
                      reviewer='Fixture analyst', evidence='I checked the synthetic code register',
                      evidence_url='https://example.test/crosswalk', source_confirmed=True,
                      discrepancy_resolution='Synthetic resolution retains the authority geometry')
        for changes, message in [({'source_confirmed':False}, 'Confirm'),
                                 ({'evidence':''}, 'retained'),
                                 ({'discrepancy_resolution':None}, 'flagged'),
                                 ({'expected_revision':1}, 'updated')]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                gn_authority.review(self.path, version, 'authority', **(values | changes))
        with self.assertRaisesRegex(ValueError, 'reconciliation queue'):
            gn_matches.review(self.path, version, '2024', 'authority', status='verified',
                              key=('61','03','05'), reviewer='Fixture', source='Fixture', evidence='Fixture')
        decision = gn_authority.review(self.path, version, 'authority', **values)
        self.assertEqual(decision['status'], 'verified')
        with database(self.path) as db:
            release = gn_authority.queue(db, version)
            evidence, = release['review_history']
            self.assertEqual(evidence['evidence_url'], values['evidence_url'])
            self.assertEqual(evidence['discrepancy_resolution'], values['discrepancy_resolution'])
            self.assertEqual(gn_matches.current(db, self.version, '2024')['one']['status'], 'candidate')

    def test_failed_reconciliation_rolls_back_all_writes(self):
        original = gn_authority.compare
        calls = 0

        def fail_second(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError('Simulated overlay failure')
            return original(*args)

        with patch.object(gn_authority, 'compare', side_effect=fail_second):
            with self.assertRaisesRegex(ValueError, 'overlay failure'):
                self.ingest(official(), official('second', ('61','04','05')))
        self.assertEqual(calls, 2)
        with database(self.path) as db:
            self.assertFalse(gn_matches.exists(db, 'gn_authoritative_datasets'))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM gn_boundary_datasets').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM gn_census_matches').fetchone()[0], 4)

    def test_authenticated_routes_support_import_queue_and_report(self):
        raw = collection(official())
        with patch.object(main, 'DB', self.path), patch.object(main, 'TOKEN', 'authority-fixture'):
            with TestClient(main.app, headers={'X-API-Key':'authority-fixture'}) as client:
                url = '/api/v1/gn/authoritative-boundaries'
                payload = self.metadata | {'raw_base64':base64.b64encode(raw).decode()}
                self.assertEqual(client.post(url, json=payload, headers={'X-API-Key':'bad'}).status_code, 401)
                response = client.post(url, json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                version = response.json()['version']
                queue = client.get(f'{url}/{version}/queue')
                self.assertEqual(queue.json()['status_counts'], {'candidate':1})
                export = client.get(f'{url}/{version}/report')
                self.assertEqual(export.status_code, 200, export.text)
                self.assertIn('attachment', export.headers['content-disposition'])
                self.assertEqual(export.json()['review_history'], [])
                original = client.get(f'/api/v1/gn/boundaries/{version}/original')
                self.assertEqual(original.content, raw)
                item, = queue.json()['items']
                decision = client.post(f'{url}/{version}/review', params={'boundary_id':'authority'},
                                       json=dict(decision='rejected', expected_revision=item['match']['revision'],
                                                 reviewer='Fixture reviewer', evidence='Fixture provenance incomplete',
                                                 evidence_url='https://example.test/source'))
                self.assertEqual(decision.status_code, 200, decision.text)
                self.assertEqual(decision.json()['status'], 'rejected')
