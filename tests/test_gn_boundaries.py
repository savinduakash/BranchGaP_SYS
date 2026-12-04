import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from api.gn_boundaries import import_boundaries, parse_boundaries


RING = [[80, 7], [80.01, 7], [80.01, 7.01], [80, 7.01], [80, 7]]


def feature(identifier, geometry=None):
    return dict(type='Feature', id=identifier, properties={'shapeName': identifier},
                geometry=geometry or dict(type='Polygon', coordinates=[RING]))


def collection(*features, **extra):
    return json.dumps(dict(type='FeatureCollection', features=features, **extra)).encode()


class BoundaryTests(unittest.TestCase):
    def test_polygon_multipolygon_and_duplicate_import(self):
        raw = collection(feature('one'), feature('two', dict(type='MultiPolygon', coordinates=[[RING]])))
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'test.sqlite'
            provenance = dict(filename='fixture.geojson', source='Fixture', license='Fixture',
                              retrieved_at='2024-01-01T00:00:00+00:00')
            result = import_boundaries(path, raw, **provenance)
            self.assertEqual(result['feature_count'], 2)
            with self.assertRaisesRegex(ValueError, 'already been imported'):
                import_boundaries(path, raw, **provenance)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT original FROM gn_boundary_datasets').fetchall(), [(raw,)])
                self.assertEqual(db.execute('SELECT COUNT(*) FROM gn_boundaries').fetchone(), (2,))

    def test_invalid_format_geometry_and_identifiers(self):
        bow = [RING[0], RING[2], RING[1], RING[3], RING[0]]
        cases = [
            (b'{', 'malformed'), (collection(feature('a'), feature('a')), 'duplicate'),
            (collection(feature('a', dict(type='Polygon', coordinates=[bow]))), 'topology'),
            (collection(feature('a', dict(type='Polygon', coordinates=[RING[:-1]]))), 'closed'),
            (collection(feature('a'), crs={'type':'name', 'properties':{'name':'EPSG:3857'}}), 'EPSG:4326'),
        ]
        for raw, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                parse_boundaries(raw)
