import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from api.gn_boundaries import import_boundaries
from api.gn_matches import propose, review
from scripts.import_gn_census import FIELDS, ingest
from test_gn_boundaries import collection, feature


class MatchFixture:
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'test.sqlite'
        self.path.touch()
        csv_path = self.path.with_suffix('.csv')
        with csv_path.open('w') as stream:
            csv.writer(stream).writerows([
                FIELDS, ['61', '03', '05', 'Fixture', 'Kotawehera', 100, 2024, 'Fixture only'],
                ['61', '04', '05', 'Other', 'Kotavehera', 300, 2024, 'Fixture only'],
                ['61', '04', '06', 'Other', 'Kotavehera', 200, 2024, 'Fixture only'],
            ])
        ingest(csv_path, self.path, '2024')
        features = [feature('one'), feature('two'), feature('three'), feature('four')]
        for f, name in zip(features, ['Fixture', 'Fixture', 'Other', 'Missing']):
            f['properties'].update(shapeName=name, ds_name='Kotavehera', census_code_verified=True)
        self.version = import_boundaries(
            self.path, collection(*features), filename='test.geojson',
            source='Fixture', license='Fixture', retrieved_at='2024',
        )['version']

    def decide(self, boundary, status, **extra):
        values = dict(key=('61', '03', '05'), reviewer='Test reviewer',
                      source='Fixture authority', evidence='Fixture code crosswalk')
        return review(self.path, self.version, '2024', boundary, status=status, **(values | extra))


class MatchTests(MatchFixture, unittest.TestCase):
    def test_candidates_alias_ambiguity_and_unmatched(self):
        self.assertEqual(propose(self.path, self.version, '2024'),
                         {'candidate': 2, 'ambiguous': 1, 'unmatched': 1})
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT DISTINCT reviewer FROM gn_census_matches').fetchall(), [(None,)])

    def test_review_audit_and_duplicate_guard(self):
        propose(self.path, self.version, '2024')
        with self.assertRaisesRegex(ValueError, 'supporting evidence'):
            self.decide('one', 'verified', evidence='')
        self.decide('one', 'verified')
        with self.assertRaisesRegex(ValueError, 'already has a verified polygon'):
            self.decide('two', 'verified')
        self.decide('two', 'verified', exception_reason='Fixture multipart exception')
        self.decide('one', 'rejected')
        self.assertEqual(propose(self.path, self.version, '2024'),
                         {'verified': 1, 'rejected': 1, 'ambiguous': 1, 'unmatched': 1})
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT status FROM gn_census_matches WHERE boundary_id='one' ORDER BY revision").fetchall(),
                             [('candidate',), ('verified',), ('rejected',)])
