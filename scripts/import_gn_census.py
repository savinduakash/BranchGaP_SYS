"""Import versioned GN administrative census totals into BranchGap."""
import argparse
import csv
import hashlib
import io
import os
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('district_code', 'ds_code', 'gn_code', 'gn_name', 'ds_name',
          'total_population', 'census_year', 'source')
WORKBOOK_COLUMNS = {
    'district_code': 'A', 'ds_code': 'C', 'gn_code': 'E', 'gn_name': 'F',
    'ds_name': 'D', 'population_2024': 'G', 'population_verification': 'O',
}
VERIFIED = 'MATCHES_BOTH_DCS_2024_TABLES'


def csv_rows(content):
    reader = csv.DictReader(io.StringIO(content.decode('utf-8-sig'), newline=''),
                            strict=True)
    if reader.fieldnames is None or sorted(reader.fieldnames) != sorted(FIELDS):
        raise ValueError('CSV header must contain each of: ' + ', '.join(FIELDS))
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f'CSV line {reader.line_num}: wrong number of columns')
        yield f'CSV line {reader.line_num}', row


def workbook_rows(content, filename):
    # Reuse the existing read-only XLSX parser.
    sys.path.insert(0, str(ROOT))
    from scripts.import_population import sheets

    matches = [
        sheet for sheet in sheets(io.BytesIO(content))
        if sheet['rows'] and all(
            sheet['rows'][0]['cells'].get(column) == field
            for field, column in WORKBOOK_COLUMNS.items()
        )
    ]
    if len(matches) != 1:
        raise ValueError('Expected exactly one verified 2024 GN population sheet')
    for entry in matches[0]['rows'][1:]:
        cells = entry['cells']
        location = f'Workbook row {entry["row"]}'
        if cells.get('O') != VERIFIED:
            raise ValueError(f'{location}: missing 2024 census verification marker')
        row = {field: cells.get(WORKBOOK_COLUMNS[field], '') for field in FIELDS[:5]}
        row.update(total_population=cells.get('G', ''), census_year='2024',
                   source=f'{filename} | {VERIFIED}')
        yield location, row


def unsigned_integer(value, maximum):
    return (re.fullmatch(r'[0-9]+', value) and len(value) <= 19
            and int(value) <= maximum)


def validated_rows(rows):
    result = []
    keys = {}
    for location, row in rows:
        row = {field: row[field].strip() for field in FIELDS}
        missing = [field for field, value in row.items() if not value]
        if missing:
            raise ValueError(f'{location}: missing ' + ', '.join(missing))
        if any('\x00' in value for value in row.values()):
            raise ValueError(f'{location}: unexpected NUL character')
        population = row['total_population']
        year = row['census_year']
        if not unsigned_integer(population, 2**63 - 1):
            raise ValueError(f'{location}: total_population must be a nonnegative integer')
        if not (len(year) == 4 and unsigned_integer(year, 9999) and int(year) > 0):
            raise ValueError(f'{location}: census_year must be a positive four-digit year')
        key = tuple(row[field] for field in FIELDS[:3])
        if key in keys:
            raise ValueError(f'{location}: duplicate administrative key {key} (first at {keys[key]})')
        keys[key] = location
        result.append((*[row[field] for field in FIELDS[:5]], int(population),
                       int(year), row['source']))
    if not result:
        raise ValueError('No GN census records found')
    return result


def ingest(path, database, version):
    version = version.strip()
    if not version:
        raise ValueError('Import version is required')
    suffix = path.suffix.lower()
    if suffix not in {'.csv', '.xlsx'}:
        raise ValueError('Expected a .csv or .xlsx file')
    content = path.read_bytes()
    rows = csv_rows(content) if suffix == '.csv' else workbook_rows(content, path.name)
    records = validated_rows(rows)
    if not database.is_file():
        raise ValueError(f'BranchGap database not found: {database}')
    with closing(sqlite3.connect(database, timeout=15)) as connection, connection:
        connection.execute('PRAGMA foreign_keys = ON')
        connection.execute('BEGIN IMMEDIATE')
        connection.execute("""
            CREATE TABLE IF NOT EXISTS gn_census_imports (
                import_version TEXT PRIMARY KEY NOT NULL,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                imported_at TEXT NOT NULL,
                row_count INTEGER NOT NULL CHECK (row_count > 0)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS gn_census_population (
                import_version TEXT NOT NULL REFERENCES gn_census_imports(import_version),
                district_code TEXT NOT NULL,
                ds_code TEXT NOT NULL,
                gn_code TEXT NOT NULL,
                gn_name TEXT NOT NULL,
                ds_name TEXT NOT NULL,
                total_population INTEGER NOT NULL CHECK (total_population >= 0),
                census_year INTEGER NOT NULL CHECK (census_year BETWEEN 1 AND 9999),
                source TEXT NOT NULL,
                PRIMARY KEY (import_version, district_code, ds_code, gn_code)
            )
        """)
        if connection.execute('SELECT 1 FROM gn_census_imports WHERE import_version = ?',
                              (version,)).fetchone():
            raise ValueError(f'Import version already exists: {version}')
        connection.execute('INSERT INTO gn_census_imports VALUES (?, ?, ?, ?, ?)', (
            version, path.name, hashlib.sha256(content).hexdigest(),
            datetime.now(timezone.utc).isoformat(), len(records),
        ))
        connection.executemany("""
            INSERT INTO gn_census_population VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ((version, *record) for record in records))
    return len(records)


def main():
    storage = Path(os.environ.get('BRANCHGAP_STORAGE', ROOT))
    default_database = Path(os.environ.get('BRANCHGAP_DB', storage / 'data/branchgap.sqlite'))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    parser.add_argument('--version', required=True, help='Unique dataset version')
    parser.add_argument('--database', type=Path, default=default_database)
    args = parser.parse_args()
    try:
        count = ingest(args.file, args.database, args.version)
    except (ValueError, csv.Error, OSError, sqlite3.Error, zipfile.BadZipFile,
            ET.ParseError, KeyError, IndexError) as error:
        parser.exit(1, f'GN census import failed: {error}\n')
    print(f'Imported {count} GN census rows as version {args.version.strip()}')


if __name__ == '__main__':
    main()
