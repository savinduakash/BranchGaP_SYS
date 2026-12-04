import csv
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.import_gn_census import FIELDS, ingest


class GnCensusTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / 'branchgap.sqlite'
        self.file = self.database.with_name('fixture.csv')
        self.execute('CREATE TABLE records (id TEXT PRIMARY KEY)')
        self.execute("INSERT INTO records VALUES ('old-study')")
        self.row = ('061', '03', '005', 'Fixture GN', 'Fixture DS', '0', '2024',
                    'Fixture census source')

    def execute(self, sql):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            return connection.execute(sql).fetchall()

    def write(self, *rows):
        with self.file.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(FIELDS)
            writer.writerows(rows)

    def test_valid_import_preserves_codes_and_versions(self):
        self.write(self.row, ('061', '04', *self.row[2:]), ('062', *self.row[1:]))
        self.assertEqual(ingest(self.file, self.database, 'v1'), 3)
        self.write((*self.row[:5], '8', *self.row[6:]))
        self.assertEqual(ingest(self.file, self.database, 'v2'), 1)
        self.assertEqual(self.execute("""
            SELECT import_version, district_code, ds_code, gn_code, gn_name, ds_name,
                   total_population, census_year, source
            FROM gn_census_population ORDER BY import_version, district_code, ds_code
        """), [
            ('v1', *self.row[:5], 0, 2024, self.row[7]),
            ('v1', '061', '04', *self.row[2:5], 0, 2024, self.row[7]),
            ('v1', '062', *self.row[1:5], 0, 2024, self.row[7]),
            ('v2', *self.row[:5], 8, 2024, self.row[7]),
        ])
        self.assertEqual(self.execute('SELECT * FROM records'), [('old-study',)])

    def test_duplicate_composite_key_is_rejected(self):
        self.write(self.row, (*self.row[:3], 'Other name', *self.row[4:]))
        with self.assertRaisesRegex(ValueError, 'duplicate administrative key'):
            ingest(self.file, self.database, 'v1')

    def test_existing_version_cannot_be_overwritten(self):
        self.write(self.row)
        ingest(self.file, self.database, 'v1')
        self.write((*self.row[:5], '8', *self.row[6:]))
        with self.assertRaisesRegex(ValueError, 'version already exists'):
            ingest(self.file, self.database, 'v1')
        self.assertEqual(self.execute('SELECT total_population FROM gn_census_population'), [(0,)])

    def test_missing_data_is_rejected(self):
        for index, field in enumerate(FIELDS):
            with self.subTest(field=field):
                self.write(self.row, (*self.row[:index], ' ', *self.row[index+1:]))
                with self.assertRaisesRegex(ValueError, f'missing {field}'):
                    ingest(self.file, self.database, 'v1')
        self.assertEqual(self.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'gn_census_%'"
        ), [])

    def test_invalid_population_and_file_format_are_rejected(self):
        self.write((*self.row[:5], '-1', *self.row[6:]))
        with self.assertRaisesRegex(ValueError, 'nonnegative integer'):
            ingest(self.file, self.database, 'v1')
        self.file.write_text('{"type": "FeatureCollection", "features": []}')
        with self.assertRaisesRegex(ValueError, 'CSV header'):
            ingest(self.file, self.database, 'v1')

    def test_database_failure_rolls_back_batch_and_metadata(self):
        self.write(self.row)
        ingest(self.file, self.database, 'v1')
        self.execute("""
            CREATE TRIGGER reject_fixture BEFORE INSERT ON gn_census_population
            WHEN NEW.gn_code = '006'
            BEGIN SELECT RAISE(ABORT, 'fixture write failure'); END
        """)
        self.write(self.row, (*self.row[:2], '006', *self.row[3:]))
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'fixture write failure'):
            ingest(self.file, self.database, 'v2')
        for table in ('gn_census_imports', 'gn_census_population'):
            self.assertEqual(self.execute(f'SELECT import_version FROM {table}'), [('v1',)])
