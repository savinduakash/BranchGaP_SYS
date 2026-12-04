import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from scripts.backup import backup, restore

class BackupTests(unittest.TestCase):
    def test_restore_database_and_private_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'original';(root/'data/raw').mkdir(parents=True);(root/'reports').mkdir()
            with sqlite3.connect(root/'data/branchgap.sqlite') as db:
                db.execute('CREATE TABLE fixture(value TEXT)');db.execute("INSERT INTO fixture VALUES ('preserved')")
            (root/'data/raw/source.geojson').write_text('{"type":"FeatureCollection","features":[]}')
            (root/'reports/snapshot.pdf').write_bytes(b'%PDF-fixture')
            archive=base/'backup.zip';self.assertEqual(backup(root,archive),3)
            destination=base/'restored';self.assertEqual(restore(archive,destination),3)
            with sqlite3.connect(destination/'data/branchgap.sqlite') as db:self.assertEqual(db.execute('SELECT value FROM fixture').fetchone()[0],'preserved')
            self.assertEqual((destination/'reports/snapshot.pdf').read_bytes(),b'%PDF-fixture')
            with self.assertRaises(ValueError):restore(archive,destination)
    def test_archive_traversal_and_corruption_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);archive=base/'invalid.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('manifest.json',json.dumps({'../../outside':'bad'}))
            with self.assertRaises(ValueError):restore(archive,base/'restored')
            self.assertFalse((base/'restored').exists())
