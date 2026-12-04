import unittest
from api.reporting import activity_leader, applicable_metrics, detailed_supported, property_rows
from api.report_maps import frame, map_extent


class ClientReportTests(unittest.TestCase):
    def test_projection_positions_distances_and_viewport(self):
        study = dict(radius=500, sites=[{'coordinates':[80.01,7.88]},{'coordinates':[80.02,7.87]}])
        bounds = map_extent(study)
        project, scale = frame(bounds, 490, 430)
        west, lower = project([80.01, 7.87])
        east, upper = project([80.02, 7.88])
        self.assertTrue(0 < west < east < 490)
        self.assertTrue(0 < lower < upper < 430)
        self.assertAlmostEqual((upper-lower)/scale, 1111.95, places=2)
        self.assertAlmostEqual((east-west)/scale, 1101.5, delta=1)

    def test_scope_uses_profile_applicability(self):
        metrics = {'property_fit': {}, 'financial_fit': {}, 'market_demand': {}}
        profile = {'criteria':[{'id':k,'scope':'property' if k != 'market_demand' else 'zone and property'}
                               for k in metrics]}
        self.assertEqual([k for k,v in applicable_metrics(dict(kind='area',metrics=metrics),profile)],['market_demand'])
        self.assertEqual(len(applicable_metrics(dict(kind='property',metrics=metrics),profile)),3)

    def test_narrative_does_not_substitute_floor_or_rank_incomparable_counts(self):
        sites = [dict(id=k,label=k,inventory_id=k,coordinates=[80,7]) for k in ('one','two')]
        inventory = {s['id']:dict(source='SIMULATED listing', floor_area=120, rent=65000, deposit=130000,
                                  fitout=250000) for s in sites}
        results = [dict(id=s['id'],kind='property',financial={'inputs':{'measured_area_m2':80}},
                        metrics={'customer_activity':{'raw':f'{count} pedestrians / {duration} minutes',
                                                      'rule':'Timed observation'}})
                   for s,count,duration in zip(sites,(70,55),(30,30))]
        study = {'run':{'results':results,'snapshot':{'study':{'sites':sites},'assessment_inventory':inventory}}}
        rows = property_rows(study)
        self.assertEqual((rows[0]['usable'],rows[0]['rent'],rows[0]['upfront']),(80,65000,380000))
        self.assertTrue(detailed_supported(study))
        self.assertEqual(activity_leader(rows),'A')
        results[1]['metrics']['customer_activity']['raw']='55 pedestrians / 20 minutes'
        self.assertIsNone(activity_leader(property_rows(study)))
        results[1]['financial']['inputs'].clear()
        self.assertIsNone(property_rows(study)[1]['usable'])
        self.assertFalse(detailed_supported(study))
