"""Run the Anamaduwa demonstration in two fresh, private temporary workspaces."""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import mkdtemp
from unittest.mock import patch
import xml.etree.ElementTree as ET

import anyio.to_thread
from httpx import ASGITransport, AsyncClient

from api.engine import distance

MARK = 'DEMONSTRATION — SYNTHETIC DATA — NOT FOR CUSTOMER USE'
SIM = 'SIMULATED — NOT FIELD VERIFIED'
CENTER = [80.01094, 7.87764]
PROPERTIES = (
    ('A', 'Town Centre Shop', [80.0032, 7.8852], 80, 100, 65000, 130000, 250000, 70, 2),
    ('B', 'Main Road Premises', [80.0090, 7.8782], 95, 110, 75000, 150000, 320000, 55, 5),
    ('C', 'Outer Commercial Premises', [80.0285, 7.8660], 75, 90, 45000, 90000, 180000, 20, 4),
)
HOSPITAL_ID = 'f045cba3-86c3-43f6-865f-bb7122d3f8d4'


def read_hospital(path):
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
        result = db.execute("SELECT body FROM records WHERE kind='imports' AND id=?", (HOSPITAL_ID,)).fetchone()
    if not result:
        raise ValueError('The original ODbL hospital record was not found.')
    hospital = json.loads(result[0])
    if ('ODbL' not in hospital['license'] or 'way/286396419' not in hospital['source']
            or hospital['verification'] != 'unverified'
            or hospital['points'][0]['coordinates'] != [80.0025756, 7.8850677]):
        raise ValueError('Check the hospital provenance before copying it.')
    return hospital


async def inline_worker(function, *args, **kwargs):
    return function(*args)


async def request(client, method, path, body=None, status=200):
    response = await client.request(method, '/api/v1' + path, json=body)
    assert response.status_code == status, (method, path, response.status_code, response.text[:600])
    return response if response.headers.get('content-type') == 'application/pdf' else response.json()


def validate_pdf(path):
    bbox = subprocess.check_output(['pdftotext', '-bbox', str(path), '-'])
    pages = ET.fromstring(bbox).findall('.//{*}page')
    assert 2 <= len(pages) <= 40
    for page_number, page in enumerate(pages, 1):
        width, height = float(page.attrib['width']), float(page.attrib['height'])
        words = page.findall('{*}word')
        assert words, 'Unexpected blank page'
        boxes = sorted(tuple(float(word.attrib[key]) for key in ('yMin','xMin','yMax','xMax'))
                       for word in words)
        for index, (top, left, bottom, right) in enumerate(boxes):
            assert 0 <= left < right <= width and 0 <= top < bottom <= height, page_number
            for other_top, other_left, other_bottom, other_right in boxes[index+1:]:
                if other_top >= bottom:
                    break
                shared_height = min(bottom, other_bottom) - other_top
                shared_width = min(right, other_right) - max(left, other_left)
                if shared_width > 0:
                    smallest = min((right-left)*(bottom-top),
                                   (other_right-other_left)*(other_bottom-other_top))
                    assert shared_width * shared_height <= smallest * .5, f'Overlapping PDF words on page {page_number}'
    text = subprocess.check_output(['pdftotext', '-layout', str(path), '-'], text=True)
    path.with_suffix('.txt').write_text(text)
    normalized = ' '.join(text.split())
    for expected in (MARK, '286396419', 'straight-line', 'LKR 80,000', '2026-11-12',
                     'No investment or opening recommendation', 'LKR 65,000', 'LKR 75,000',
                     'LKR 45,000', 'LKR 380,000', 'LKR 470,000', 'LKR 270,000',
                     'DEMO-PROP-A', 'DEMO-PROP-B', 'DEMO-PROP-C',
                     'OpenStreetMap contributors', 'SIMULATED', 'Usable-area headroom +10'):
        assert expected in normalized, f'PDF missing {expected}'
    assert 6 <= len(pages) <= 10
    subprocess.run(['pdftoppm', '-r', '100', '-png', str(path), str(path.with_suffix(''))], check=True)
    return len(pages)


def import_demo_map(database):
    from osgeo import ogr
    from api.geodata import feature, import_snapshot

    path = Path(__file__).resolve().parents[1] / 'tests/fixtures/anamaduwa_demo/map.geojson'
    collection = json.loads(path.read_text())
    metadata = dict(source_id='anamaduwa-osm-report-demo', publisher='OpenStreetMap contributors',
        attribution='© OpenStreetMap contributors', license='ODbL 1.0',
        license_url='https://www.openstreetmap.org/copyright',
        source_url='https://download.geofabrik.de/asia/sri-lanka.html',
        source_at='2026-11-18T21:21:02Z', retrieved_at='2026-11-19T10:29:47Z',
        release='Geofabrik Sri Lanka sequence 4688; local cropped roads, water and place extract',
        kind='osm', bbox=[79.983,7.852,80.043,7.904], categories=['roads','water','places'],
        connector='extract')
    extract = (
        feature(f"{row['properties']['category']}/{row['properties'].get('osm_id') or f'extract-{index}'}", row['geometry'],
                row['properties'], [row['properties']['category']], ogr)
        for index, row in enumerate(collection['features'])
    )
    return import_snapshot(database, path, extract, metadata)


async def run_scenario(root, hospital, full):
    # Import only after the runner has set a safe default storage directory.
    from api import main

    root.mkdir()
    db = root / 'branchgap_anamaduwa_demo.sqlite'
    assert db.resolve().parent == root.resolve() and not db.exists()
    at = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    actor = 'DEMO-ANALYST-01 (fictional test actor)'
    scenario = 'B — synthetic workflow' if full else 'A — incomplete research'
    with patch.object(main, 'DB', db), patch.object(main, 'STORAGE', root), patch.object(anyio.to_thread, 'run_sync', inline_worker):
        assert main.DB.parent == main.STORAGE and not main.DB.exists()
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url='http://testserver',
                               headers={'X-API-Key':main.TOKEN}) as client:
            async def call(method, path, body=None, status=200):
                return await request(client, method, path, body, status)

            assert not (await call('GET', '/workspace'))['studies']
            import_demo_map(db)
            main.save('imports', hospital.copy())
            assert main.get('imports', HOSPITAL_ID) == hospital
            for name, point in [('Synthetic competitor stand-in 1', [80.0029, 7.8859]),
                                ('Synthetic competitor stand-in 2', [80.0121, 7.8787])]:
                await call('POST', '/data-points', dict(label=name, coordinates=point, category='pharmacy',
                           observed_at=at, source=SIM + ' | DEMO-POI', license='Synthetic test data only'))
            client_row = await call('POST', '/clients', dict(name='DEMO-CeylonCare Pharmacy', industry='pharmacy',
                                    customer_type='SME', town='Anamaduwa', district='Puttalam'), 201)
            project = await call('POST', '/projects', dict(client_id=client_row['id'], industry='pharmacy',
                name='DEMO — Anamaduwa Pharmacy Expansion 2026', package='LOCATION_DISCOVERY',
                workflow='DISCOVERY', district='Puttalam', town='Anamaduwa',
                objective=MARK, scope='Testing / demonstration'), 201)
            study = await call('POST', '/studies', dict(title=f'{MARK} | Scenario {scenario}',
                client=client_row['name'], mode='DISCOVERY_NO_SITE', sector='pharmacy', scope='Anamaduwa, Puttalam, Sri Lanka',
                search_center=CENTER, search_radius_km=5, radius=500, budget=80000, min_area=70))
            base = '/studies/' + study['id']
            project_path = '/projects/' + project['id']
            await call('PUT', base+'/assessment/profile', {'profile_id':'pharmacy-assessment-v1'})
            await call('POST', project_path+'/studies', {'study_id':study['id']})
            for state in ('SCOPING','AWAITING_APPROVAL','ACTIVE'):
                await call('PUT', project_path+'/status', {'status':state})
            listings = []
            for code, label, coordinates, area, floor, rent, deposit, setup, people, parking in PROPERTIES:
                assert coordinates != CENTER and distance(CENTER, coordinates) < 5000
                prop = await call('POST', '/properties', dict(label=f'DEMO-PROP-{code} | Anamaduwa {label}',
                    coordinates=coordinates, area=area, floor_area=floor, rent=rent, deposit=deposit, fitout=setup,
                    source=f'{SIM} | DEMO-PROP-{code}; fictional coordinates, not a parcel',
                    town='Anamaduwa', district='Puttalam', usage_rights='Fictional lead; no owner or usage permission',
                    intended_industries=['pharmacy']))
                assert prop['status'] == 'advertised'
                listings.append(prop)
            discovery = await call('POST', base+'/discover-areas', {})
            assert discovery['relevant_anchors']==1 and discovery['matching_property_leads']==3
            inventory = await call('GET', base+'/assessment/inventory?use_budget=true&minimum_area=true')
            assert {p['id'] for p in inventory['unverified']} == {p['id'] for p in listings}
            assert not inventory['confirmed']
            observations = []
            task_id = None
            financials = {}
            for prop, (code, label, point, area, floor, rent, deposit, setup, people, parking) in zip(listings, PROPERTIES):
                linked = await call('POST', base+'/assessment/inventory', {'property_id':prop['id']})
                site = linked['sites'][-1]
                cpath = base+'/assessment/'+site['id']
                financials[code] = dict(property_id=prop['id'], candidate_id=site['id'], usable_area_m2=area,
                    documented_floor_area_m2=floor, usable_area_above_minimum_m2=area-70, rent_lkr_per_month=rent,
                    rent_below_ceiling_lkr_per_month=80000-rent, deposit_plus_fitout_lkr=deposit+setup)
                await call('PUT', cpath+'/financial', dict(monthly_rent=rent, deposit=deposit, setup=setup,
                    measured_area_m2=area, transaction='rent', source=f'{SIM} | DEMO-COST-{code}', observed_at=at))
                factors = [
                    ('customer_activity', f'{people} pedestrians / 30 minutes; no daily extrapolation', 'Timed 30-minute count'),
                    ('parking_loading', f'{parking} customer parking spaces', 'Simulated space count'),
                    ('road_access', 'Needs further verification' if code=='C' else 'Usable in simulation', 'Simulated access inspection'),
                    ('visibility_frontage', 'Moderate in simulation' if code=='C' else 'High in simulation', 'Simulated frontage inspection'),
                    ('utility_capacity', 'Water and electricity available in simulation', 'Simulated service inspection'),
                    ('financial_fit', f'LKR {rent:,}/month; headroom LKR {80000-rent:,}/month; deposit + fit-out LKR {deposit+setup:,}', 'Simulated itemized quote; omitted expenses remain unknown'),
                    ('property_fit', f'{area} m² usable; {floor} m² documented floor area; usable headroom {area-70} m²', 'Simulated usable-area survey'),
                ]
                units = dict(customer_activity='pedestrians / 30 minutes', parking_loading='spaces',
                             financial_fit='LKR/month and LKR upfront', property_fit='m²')
                for indicator, value, method in factors:
                    raw = dict(indicator_id=indicator, value=f'{SIM} | {value}', source=f'DEMO-OBS-{code}-{indicator} | {actor}',
                               observed_at=at, rule=method, reviewed=False)
                    observations.append({**raw, 'candidate_id':site['id'], 'coordinates':point,
                                         'observer_id':actor, 'unit':units.get(indicator, 'categorical observation')})
                    await call('POST', cpath+'/evidence', raw)
                if full:
                    await call('POST','/properties/'+prop['id']+'/availability-checks', dict(status='verified',
                        evidence=f'{SIM} | Fictional test actor DEMO-OWNER-{code}; no actual owner',
                        method='owner confirmation', verified_at=at))
                    await call('PUT', cpath+'/gates', {'access':{'status':'unresolved'}})
                    if code=='A':
                        qualified = {key:value for key,value in observations[-7].items()
                                     if key not in ('candidate_id','coordinates','observer_id','unit')}
                        await call('POST', cpath+'/evidence', qualified | dict(reviewed=True, reviewer=actor), 422)
                        await call('POST', cpath+'/evidence', qualified | dict(reviewed=True, reviewer=actor,
                            score=75, rule='SYNTHETIC EXPERIMENTAL rating fixture; no production rubric or threshold'))
                        options = await call('GET', project_path+'/tasks/evidence-options?study_id='+study['id']+'&candidate_id='+site['id'])
                        evidence = next(item for item in reversed(main.rows('evidence_items'))
                                        if item.get('candidate_id')==site['id'] and item.get('reviewed'))
                        assert evidence['id'] in json.dumps(options)
                        task = await call('POST', project_path+'/tasks', dict(title='DEMO: Review simulated count',
                            category='ANALYST_REVIEW', study_id=study['id'], candidate_id=site['id'],
                            evidence_id=evidence['id'], analyst=actor, notes=SIM), 201)
                        task_id = task['id']
                        for state in ('IN_PROGRESS','SUBMITTED','COMPLETED'):
                            task = await call('PUT', project_path+'/tasks/'+task['id']+'/status', {'status':state})
                            assert task['status']==state
            (root/'observations.json').write_text(json.dumps(observations, indent=2, ensure_ascii=False))
            (root/'financials.json').write_text(json.dumps(financials, indent=2))
            assert [(v['rent_below_ceiling_lkr_per_month'],v['deposit_plus_fitout_lkr']) for v in financials.values()] == [(15000,380000),(5000,470000),(35000,270000)]
            current = await call('GET', base)
            for candidate in current['areas'] + current['sites']:
                proposed = await call('POST', base+'/candidates/'+candidate['id']+'/score-proposals')
                rows = {r['indicator']:r for r in proposed['rows']}
                assert ('property_fit' in rows and 'financial_fit' in rows)==('geometry' not in candidate)
                assert all(r['proposed_score'] is None for r in rows.values())
                if 'geometry' not in candidate:
                    assert proposed['scope']['radius_m']==500
                    item = next(v for v in financials.values() if v['candidate_id']==candidate['id'])
                    assert rows['financial_fit']['metrics'][0]['value']==-item['rent_below_ceiling_lkr_per_month']
                    assert rows['property_fit']['metrics'][0]['value']==item['usable_area_above_minimum_m2']
                else:
                    assert proposed['scope']['discovery_radius_m']==5000 and proposed['scope']['radius_m'] is None
                if full and candidate['id']==financials['A']['candidate_id']:
                    path = base+'/candidates/'+candidate['id']+'/score-proposals/'+proposed['id']+'/review'
                    await call('POST', path, dict(indicator='financial_fit', decision='approve', reviewer=actor,
                                                 justification='Synthetic approval safeguard test'), 422)
            result = await call('POST', base+'/analyze')
            assert not result['eligible_properties'] and not result['area_shortlist']
            for row in result['results']:
                assert row['score'] is None
                assert row['coverage']==(12.5 if full and row['id']==financials['A']['candidate_id'] else 0)
                assert row['constraints']['hazards']['status']=='unresolved'
                assert row['metrics']['population_context']['raw'] is None
                if row['kind']=='property':
                    item = next(v for v in financials.values() if v['candidate_id']==row['id'])
                    assert row['constraints']['area']['actual']==item['usable_area_m2']
                    assert row['constraints']['availability']['status']==('pass' if full else 'unresolved')
                    assert row['constraints']['permissions']['status']=='unresolved'
            readiness = await call('GET', project_path+'/readiness')
            assert all(not c['scoring_allowed'] for st in readiness['studies'] for c in st['candidates'])
            await call('GET', base+'/report', status=422)
            await call('POST', base+'/review', dict(analyst=actor,
                recommendation=f'{MARK}. No investment or opening recommendation. Missing evidence and constraints remain unresolved.'))
            report_type = 'detailed' if full else 'preliminary'
            response = await call('GET', base+'/report?report_type='+report_type)
            archive_id = response.headers['X-Report-ID']
            archive = await call('GET', '/reports/'+archive_id)
            assert archive['study_id']==study['id'] and archive['run_id']==result['id']
            assert (await call('GET', '/reports/'+archive_id+'?download=true')).content==response.content
            pdf = root/'reports'/f'{archive_id}.pdf'
            assert pdf.read_bytes()==response.content
            pages = validate_pdf(pdf)
            return dict(database=str(db), client_id=client_row['id'], project_id=project['id'], study_id=study['id'],
                        properties=financials, zone_ids=[z['id'] for z in discovery['areas']],
                        report_id=archive_id, task_id=task_id, pdf=str(pdf), pages=pages, scenario=scenario,
                        sources=dict(hospital=hospital['id'], substitutes={
                            'Luxury Pharmacy':'Synthetic competitor stand-in 1',
                            'Rajya Osusala':'Synthetic competitor stand-in 2'}))


async def run(source, output):
    hospital = read_hospital(source)
    results = [await run_scenario(output / name, hospital, full)
               for name, full in [('baseline', False), ('synthetic-review', True)]]
    (output/'manifest.json').write_text(json.dumps(results, indent=2, ensure_ascii=False))
    return results


if __name__ == '__main__':
    import os

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('data/branchgap.sqlite'))
    args = parser.parse_args()
    output = Path(mkdtemp(prefix='branchgap-anamaduwa-')).resolve()
    os.environ['BRANCHGAP_STORAGE'] = str(output)
    os.environ['BRANCHGAP_DB'] = str(output/'unused.sqlite')
    print(f'Isolated output directory: {output}', flush=True)
    print(json.dumps(asyncio.run(run(args.source, output)), indent=2, ensure_ascii=False))
