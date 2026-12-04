"""Import user-supplied census workbooks without executing workbook content."""
import argparse
import hashlib
import json
import shutil
import sys
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.main import STORAGE, save, rows, audit
NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}

def sheets(path):
    with zipfile.ZipFile(path) as archive:
        strings = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            strings = [''.join(n.itertext()) for n in ET.fromstring(archive.read('xl/sharedStrings.xml')).findall('s:si', NS)]
        for name in archive.namelist():
            if not (name.startswith('xl/worksheets/sheet') and name.endswith('.xml')):
                continue
            result = []
            with archive.open(name) as stream:
                for _, row in ET.iterparse(stream, events=('end',)):
                    if row.tag != '{'+NS['s']+'}row':
                        continue
                    cells = {}
                    for cell in row.findall('s:c', NS):
                        value = cell.find('s:v', NS)
                        text = value.text if value is not None else ''
                        if cell.get('t') == 's':
                            text = strings[int(text)]
                        elif cell.get('t') == 'inlineStr':
                            text = ''.join(cell.find('s:is', NS).itertext())
                        if text and text.strip():
                            column = ''.join(c for c in cell.get('r', '') if c.isalpha())
                            cells[column] = text.strip()
                    if cells:
                        result.append({'row': int(row.get('r')), 'cells': cells})
                    row.clear()
            yield {'sheet': name, 'rows': result}

def ingest(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if any(d['checksum'] == digest for d in rows('population_datasets')):
        return {'file': path.name, 'status': 'already imported'}
    tables = list(sheets(path))
    records = []
    if path.name == 'GN_population_excel.xlsx':
        for table in tables:
            for row in table['rows']:
                c = row['cells']
                if not all(c.get(k, '').isdigit() for k in ('C','E','G','J','K','L')):
                    continue
                records.append({'district_code': c['C'], 'district': c.get('D',''), 'ds_code': c['E'], 'ds': c.get('F',''), 'gn_code': c['G'], 'gn': c.get('H',''), 'population': int(c['J']), 'male': int(c['K']), 'female': int(c['L']), 'source_row': row['row']})
        if not records or any(r['male']+r['female'] != r['population'] for r in records):
            raise ValueError('Population sex-total validation failed')
        keys = [(r['district_code'],r['ds_code'],r['gn_code']) for r in records]
        if len(keys) != len(set(keys)):
            raise ValueError('Duplicate administrative codes')
    target = STORAGE/'data/raw'
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target/f'{digest}.xlsx')
    (target/f'{digest}.population.json').write_text(json.dumps({'tables':tables, 'records':records}, ensure_ascii=False), encoding='utf-8')
    metadata = save('population_datasets', {'filename':path.name, 'checksum':digest, 'imported_at':datetime.now(timezone.utc).isoformat(), 'source':'User-supplied workbook; publisher and permitted use not independently verified', 'reference_year':2024 if records else None, 'verification':'unverified', 'gn_records':len(records), 'sheets':len(tables), 'nonempty_rows':sum(len(t['rows']) for t in tables), 'limitations':'Administrative totals; no boundary geometry or catchment allocation. Supplementary tables retained as source cells; overlapping totals must not be summed.'})
    audit('population.imported', metadata['id'])
    return metadata

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('files', nargs='+', type=Path)
    for path in parser.parse_args().files:
        print(json.dumps(ingest(path)))
