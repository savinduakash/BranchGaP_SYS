import math
import unittest

from api.gn_boundaries import database
from api.gn_catchment import approve, calculate, get_run
from api.gn_matches import propose
from test_gn_matches import MatchFixture


class CatchmentTests(MatchFixture, unittest.TestCase):
    def calculate(self, lon, lat, provisional=False):
        return calculate(self.path, self.version, '2024',
                         {'id':'fixture','kind':'site','label':'Fixture', 'coordinates':[lon,lat]},
                         500, provisional)

    def test_outside_coverage(self):
        run = self.calculate(80.5, 7.5)
        self.assertAlmostEqual(run['catchment_area_m2'], math.pi * 500**2, delta=50)
        self.assertEqual(run['geographic_coverage'], 0)
        self.assertIsNone(run['verified_estimate'])
        self.assertEqual(run['contributions'], [])

    def test_overlap_excludes_population_and_approval_preserves_snapshot(self):
        propose(self.path, self.version, '2024')
        self.decide('one', 'verified')
        run = self.calculate(80.005, 7.005, provisional=True)
        self.assertAlmostEqual(run['geographic_coverage'], 1)
        self.assertAlmostEqual(run['overlap_area_m2'], run['catchment_area_m2'], places=3)
        self.assertIsNone(run['verified_estimate'])
        self.assertIsNone(run['development_only_candidate_estimate'])
        self.assertEqual(run['evidence_coverage'], 0)
        reviewed = approve(self.path, run['id'], 'Fixture analyst', 'Fixture approval')
        self.assertEqual(reviewed['approval']['reviewer'], 'Fixture analyst')
        self.decide('one', 'rejected')
        with database(self.path) as db:
            self.assertEqual(get_run(db, run['id']), reviewed)
        with self.assertRaisesRegex(ValueError, 'decisions have changed'):
            approve(self.path, run['id'], 'Other reviewer', 'Fixture approval')

    def test_full_and_partial_area_weighting(self):
        with database(self.path, write=True) as db:
            db.execute("DELETE FROM gn_boundaries WHERE boundary_id != 'one'")
        propose(self.path, self.version, '2024')
        provisional = self.calculate(80.005, 7.005, provisional=True)
        self.assertIsNone(provisional['verified_estimate'])
        self.assertGreater(provisional['development_only_candidate_estimate'], 0)
        self.decide('one', 'verified')
        for lon, complete in [(80.005, True), (80.0, False)]:
            with self.subTest(lon=lon):
                run = self.calculate(lon, 7.005)
                self.assertEqual(run['complete'], complete)
                self.assertAlmostEqual(run['geographic_coverage'], 1 if complete else 0.5, delta=0.002)
                piece, = run['contributions']
                self.assertAlmostEqual(run['verified_estimate'],
                                       100 * piece['intersection_area_m2'] / piece['gn_area_m2'])
