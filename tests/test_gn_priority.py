import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import gn_authority, gn_matches, gn_priority, main
from api.gn_boundaries import database, geometry_library
from test_gn_authority import official
from test_gn_boundaries import collection
from test_gn_matches import MatchFixture


class PriorityTests(MatchFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        gn_matches.propose(self.path, self.version, '2024')
        centre = [80.005, 7.005]
        self.zone = dict(id='kurunegala', name='Fixture Kurunegala', coordinates=centre,
                         priority='A', radius_m=500, district_status='documented')
        self.another = dict(self.zone, id='pannala', name='Fixture Pannala', priority='B')

    def report(self, *selection, authority=None):
        with patch.object(gn_priority, 'registry', return_value=[self.zone, self.another]), database(self.path) as db:
            return gn_priority.report(db, self.version, '2024', authority, {}, [], [], [],
                                      gn_priority.WEIGHTS, selection, False)

    def test_registry_and_selection(self):
        towns = gn_priority.registry()
        self.assertEqual(len(towns), 22)
        self.assertEqual({key:sum(t['priority']==key for t in towns) for key in 'ABC'},
                         dict(A=8, B=8, C=6))
        for town in towns:
            gn_priority.valid_coordinates(town['coordinates'])
            self.assertEqual(town['district_code'], '61')
            self.assertTrue(town['source'].startswith('https://'))
        result = self.report('kurunegala')
        self.assertEqual([r['zone']['id'] for r in result['zones']], ['kurunegala'])
        with self.assertRaisesRegex(ValueError, 'Unknown priority town'):
            self.report('invented-town')

    def test_overlaps_deduplicate_and_flag_duplicate_identity(self):
        result = self.report()
        self.assertEqual(len(result['queue']), 4)
        self.assertEqual(len(result['administrative_queue']), 1)
        self.assertEqual(result['administrative_queue'][0]['boundary_ids'], ['one','two'])
        physical = next(row for row in result['queue'] if row['boundary_id']=='one')
        self.assertTrue(physical['duplicate_census_key'])
        self.assertEqual(len(physical['zones']), 2)
        for zone in result['zones']:
            self.assertAlmostEqual(zone['geographic_coverage'], 1)
            self.assertEqual(zone['verified_coverage'], 0)
            self.assertIsNone(zone['census_catchment_estimate'])

    def test_ranking_discloses_missing_metrics(self):
        missing = gn_priority.score(dict(evidence=0, businesses=4), gn_priority.WEIGHTS)
        self.assertEqual(missing['observed_weight'], 25)
        self.assertIsNone(missing['score'])
        supported = gn_priority.score(dict(population_households=5000, businesses=10, transport=2,
                                          employment_institutions=3), gn_priority.WEIGHTS)
        self.assertEqual(supported['observed_weight'], 75)
        self.assertEqual(supported['score'], 100)
        self.assertNotIn('growth', supported['indicators'])

    def test_bad_coordinates_and_polygon_membership(self):
        ogr = geometry_library()
        for point in ([7,80],[float('nan'),7],[True,7]):
            with self.assertRaises(ValueError):
                gn_priority.zone_shape(dict(self.zone, coordinates=point), ogr)
        shape = dict(type='Polygon', coordinates=[[[80.1,7],[80.2,7],[80.2,7.1],[80.1,7]]])
        with self.assertRaisesRegex(ValueError, 'inside'):
            gn_priority.zone_shape(dict(self.zone, geometry=shape), ogr)

    def test_only_approved_authoritative_geometry_counts(self):
        version = gn_authority.import_authoritative(
            self.path, collection(official()), filename='fixture.geojson', source='Fixture',
            license='Fixture licence', retrieved_at='2024-01-01T00:00:00Z',
            source_url='https://example.test/source', release_reference='Fixture date',
            provenance='Fixture provenance and mapping', census_version='2024',
            provisional_version=self.version)['version']
        with database(self.path) as db:
            pending = gn_authority.queue(db, version)['items'][0]['match']
        self.assertEqual(self.report('kurunegala', authority=version)['zones'][0]['verified_coverage'], 0)
        gn_authority.review(self.path, version, 'authority', decision='verified',
                            expected_revision=pending['revision'], reviewer='Fixture reviewer',
                            evidence='Fixture code evidence', evidence_url='https://example.test/evidence',
                            source_confirmed=True, discrepancy_resolution='Fixture overlap was reviewed')
        result = self.report('kurunegala', authority=version)['zones'][0]
        self.assertAlmostEqual(result['verified_coverage'], 1)
        self.assertGreater(result['residents_per_km2'], 0)
        self.assertTrue(all(row['status']!='verified' for row in result['gn']))

    def test_routes_authorize_and_audit_town_configuration(self):
        with patch.object(main, 'DB', self.path), patch.object(main, 'TOKEN', 'priority-test'):
            with TestClient(main.app, headers={'X-API-Key':'priority-test'}) as client:
                url = '/api/v1/gn/priority-zones'
                invalid = dict(coordinates=[7,80], radius_m=500, source='Fixture source evidence',
                               reviewer='Fixture', district_confirmed=True)
                self.assertEqual(client.put(url+'/kurunegala', json=invalid).status_code, 422)
                corrected = invalid | {'coordinates':self.zone['coordinates']}
                self.assertEqual(client.put(url+'/kurunegala', json=corrected | {'district_confirmed':False}).status_code, 422)
                self.assertEqual(client.put(url+'/kurunegala', json=corrected).status_code, 200)
                self.assertEqual(main.rows('audit')[-1]['action'], 'gn.priority_zone.configured')
                data = dict(boundary_version=self.version, census_version='2024',
                            towns=['kurunegala'], discover=False)
                failure = client.post(url+'/report', json=data, headers={'X-API-Key':'wrong'})
                self.assertEqual(failure.status_code, 401)
                response = client.post(url+'/report?download=true', json=data)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn('attachment', response.headers['content-disposition'])
                self.assertEqual(response.json()['zones'][0]['zone']['district_status'],'analyst-confirmed')
