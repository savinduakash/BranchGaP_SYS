import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from fastapi.testclient import TestClient

from api import geodata as geo, geodata_sources as sources, main
from api.gn_boundaries import database, geometry_library

CENTRE = [80.3647,7.4863]
SOURCE = '2024-01-01T00:00:00Z'
OSM = b'''<osm version="0.6"><meta osm_base="2024-01-01T00:00:00Z"/>
<node id="1" lat="7.4863" lon="80.3647"><tag k="amenity" v="pharmacy"/><tag k="name" v="Fixture"/></node>
<node id="2" lat="7.4873" lon="80.3647"/>
<node id="3" lat="7.4873" lon="80.3670"/>
<way id="12"><nd ref="2"/><nd ref="3"/><tag k="highway" v="residential"/><tag k="surface" v="unpaved"/></way></osm>'''


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.db=self.root/'test.sqlite'
        self.file=self.root/'fixture.osm'
        self.file.write_bytes(OSM)
        self.rules=sources.rule_set(['pharmacy','roads'])
        self.ogr=geometry_library()

    def load(self, release='fixture'):
        meta=sources.osm_metadata('fixture',sources.PILOT,self.rules,'extract',SOURCE,release,'https://example.test/extract')
        return geo.import_snapshot(self.db,self.file,sources.osm_features(self.file,self.rules,sources.PILOT),meta)

    def test_xml_preserves_ids_tags_geometry_and_licence(self):
        data=list(sources.osm_features(self.file,self.rules,sources.PILOT))
        self.assertEqual({r['id'] for r in data},{'node/1','way/12'})
        self.assertEqual(data[1]['tags']['surface'],'unpaved')
        result=self.load()
        with database(self.db) as db:
            self.assertEqual(geo.versions(db)[0]['license'],'ODbL 1.0')
            self.assertEqual(db.execute('SELECT original FROM geo_versions').fetchone()[0],OSM)
        report=geo.screen(self.db,CENTRE,500,[result['version']],'pharmacy')
        self.assertEqual(report['observed_counts'],{'pharmacy':1,'roads':1})
        self.assertAlmostEqual(report['roads']['nearest_m'],110.59,places=1)
        self.assertEqual(report['hazards']['flood'][0]['status'],'not assessed')

    def test_local_filter_retains_complete_geometry_at_extent_edge(self):
        self.file.write_bytes(OSM.replace(b'lon="80.3670"',b'lon="80.3800"'))
        records=list(sources.osm_features(self.file,self.rules,sources.PILOT))
        highway=next(r for r in records if r['id']=='way/12')
        self.assertEqual(highway['geometry']['coordinates'][-1],[80.38,7.4873])

    def test_projection_and_invalid_geometry(self):
        from osgeo import osr
        src=osr.SpatialReference(); src.ImportFromEPSG(4326)
        dst=osr.SpatialReference(); dst.ImportFromEPSG(3857)
        src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        xy=osr.CoordinateTransformation(src,dst).TransformPoint(*CENTRE)[:2]
        record=geo.geometry_record({'type':'Point','coordinates':list(xy)},self.ogr,3857)
        for found,expected in zip(record['coordinates'],CENTRE):
            self.assertAlmostEqual(found,expected,places=7)
        with self.assertRaisesRegex(ValueError,'rings'):
            geo.geometry_record({'type':'Polygon','coordinates':[[CENTRE,[80.365,7.487],[80.367,7.485], [80.363,7.48]]]},self.ogr)

    def test_changes_and_rollback_preserve_historical_sources(self):
        original=self.load()
        self.assertTrue(self.load()['unchanged'])
        updated=OSM.replace(b'v="Fixture"',b'v="Changed pharmacy"').split(b'<way id=')[0]+b'</osm>'
        self.file.write_bytes(updated)
        next_version=self.load('fixture revision')
        self.assertEqual(next_version['changes'],{'added':0,'changed':1,'removed':1})
        geo.activate(self.db,'fixture',original['version'])
        with database(self.db) as db:
            self.assertEqual(len(geo.versions(db)),2)
            self.assertEqual(next(v['version'] for v in geo.versions(db) if v['active']),original['version'])

    def test_conflicting_duplicate_rolls_back_and_identical_duplicate_collapses(self):
        features=list(sources.osm_features(self.file,self.rules,sources.PILOT))
        metadata=sources.osm_metadata('duplicate',sources.PILOT,self.rules,'extract',SOURCE,'fixture','https://example.test/extract')
        with self.assertRaisesRegex(ValueError,'Conflicting duplicate'):
            geo.import_snapshot(self.db,self.file,features + [dict(features[0],tags={'name':'Different'})],metadata)
        with database(self.db) as db:
            self.assertEqual(geo.versions(db),[])
        self.assertEqual(geo.import_snapshot(self.db,self.file,features+[features[0]],metadata)['count'],2)

    def test_timeout_preserves_history_and_logs_error(self):
        def fail(query,path,contact):
            raise URLError('synthetic network failure')
        with self.assertRaises(URLError):
            sources.refresh(self.db,'pilot',sources.PILOT,self.rules,'fixture contact',fetch=fail)
        with database(self.db) as db:
            self.assertEqual(geo.versions(db),[])
            self.assertEqual([r[0] for r in db.execute('SELECT status FROM geo_refresh_log ORDER BY id')],
                             ['overpass_started','error'])
        with self.assertRaisesRegex(ValueError,'two minutes'):
            sources.refresh(self.db,'pilot',sources.PILOT,self.rules,'fixture contact',fetch=fail)

    def test_overpass_cache_and_incomplete_response(self):
        seen=[]
        def fetch(query,path,contact):
            seen.append(query)
            path.write_bytes(OSM)
        result=sources.refresh(self.db,'pilot',sources.PILOT,self.rules,'fixture contact',fetch=fetch)
        cached=sources.refresh(self.db,'pilot',sources.PILOT,self.rules,'fixture contact',fetch=fetch)
        self.assertEqual(result['version'],cached['version'])
        self.assertEqual(len(seen),1)
        self.file.write_bytes(OSM.replace(b'</osm>',b'<remark>timeout</remark></osm>'))
        with self.assertRaisesRegex(ValueError,'incomplete'):
            sources.validate_xml(self.file,require_timestamp=True)
        with self.assertRaises(ValueError):
            sources.query_for([80,7,81,8],self.rules)

    def test_controlled_hazard_requires_permission_and_never_means_clear(self):
        path=self.root/'hazard.geojson'
        ring=[[80.36,7.48],[80.37,7.48],[80.37,7.49],[80.36,7.49],[80.36,7.48]]
        path.write_text(json.dumps(dict(type='FeatureCollection',features=[dict(type='Feature',id='fixture',
            properties={'class':'synthetic risk'},geometry=dict(type='Polygon',coordinates=[ring]))])))
        meta=sources.osm_metadata('hazard',sources.PILOT,self.rules,'controlled_geojson',SOURCE,'fixture','https://example.test')
        meta.update(kind='flood',license='unspecified',resolution_m=25,coverage_note='Synthetic fixture coverage',reuse_confirmed=True)
        with self.assertRaisesRegex(ValueError,'license'):
            geo.import_snapshot(self.db,path,sources.controlled_features(path,meta,4326),meta)
        meta['license']='Fixture permission'
        result=geo.import_snapshot(self.db,path,sources.controlled_features(path,meta,4326),meta)
        findings=geo.screen(self.db,CENTRE,500,[result['version']],'pharmacy')['hazards']['flood'][0]
        self.assertEqual(findings['status'],'not assessed')
        self.assertTrue(findings['mapped_intersection'])

    def test_analyst_review_required_for_study_pdf_context(self):
        version=self.load()['version']
        with patch.object(main,'DB',self.db), patch.object(main,'STORAGE',self.root), patch.object(main,'TOKEN','geo-test-key'):
            with TestClient(main.app,headers={'X-API-Key':'geo-test-key'}) as client:
                base='/api/v1'
                study=client.post(base+'/studies',json=dict(title='Fixture site study',mode='KNOWN_SITE_SINGLE')).json()
                url=base+'/studies/'+study['id']
                site=client.post(url+'/sites',json=dict(label='Fixture site',coordinates=CENTRE)).json()['sites'][0]
                run=client.post(url+'/geodata',json=dict(target_id=site['id'],target_kind='site',radius=500,versions=[version]))
                self.assertEqual(run.status_code,200,run.text)
                first=client.post(url+'/analyze').json()
                self.assertNotIn('external_geodata',first['snapshot']['study'])
                approved=client.post(url+'/geodata/'+run.json()['id']+'/approve',
                                     json={'reviewer':'Fixture analyst','evidence':'Reviewed synthetic geographic reference'})
                self.assertEqual(approved.status_code,200,approved.text)
                analyzed=client.post(url+'/analyze').json()
                self.assertEqual(first['results'][0]['score'], analyzed['results'][0]['score'])
                self.assertEqual(first['results'][0]['coverage'], analyzed['results'][0]['coverage'])
                client.post(url+'/review')
                pdf=client.get(url+'/report')
                self.assertEqual(pdf.status_code,200,pdf.text[:200])
                output=subprocess.run(['pdftotext','-','-'],input=pdf.content,capture_output=True,check=True).stdout
                self.assertIn(b'Reviewed external geographic evidence',output)
                self.assertIn(b'ODbL 1.0',output)
