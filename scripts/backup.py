"""Consistent local backups. Restore only to a new directory; never overwrite live data."""
import argparse
import hashlib
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


def backup(root,output):
    root=Path(root);output=Path(output)
    if output.exists(): raise ValueError('Choose a new backup filename')
    db=root/'data/branchgap.sqlite'
    if not db.exists(): raise ValueError('Workspace database not found')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        snapshot=Path(temporary)/'database.sqlite'
        src=sqlite3.connect(db);dest=sqlite3.connect(snapshot)
        try: src.backup(dest)
        finally: src.close();dest.close()
        manifest={}
        with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_DEFLATED) as archive:
            entries=[('data/branchgap.sqlite',snapshot)]
            for folder in ['data/raw','reports']:
                entries.extend((p.relative_to(root).as_posix(),p) for p in (root/folder).glob('*') if p.is_file())
            for name,path in entries:
                content=path.read_bytes();manifest[name]=hashlib.sha256(content).hexdigest();archive.writestr(name,content)
            archive.writestr('manifest.json',json.dumps(manifest,indent=2))
    return len(manifest)


def restore(archive_path,destination):
    destination=Path(destination)
    if destination.exists(): raise ValueError('Restore destination must not already exist')
    with zipfile.ZipFile(archive_path) as archive:
        manifest=json.loads(archive.read('manifest.json'))
        total=0
        for name,digest in manifest.items():
            path=Path(name)
            if path.is_absolute() or '..' in path.parts or not (name=='data/branchgap.sqlite' or name.startswith('data/raw/') or name.startswith('reports/')): raise ValueError('Invalid backup path')
            info=archive.getinfo(name);total+=info.file_size
            if total>500_000_000: raise ValueError('Backup exceeds local restore limit')
            if hashlib.sha256(archive.read(name)).hexdigest()!=digest: raise ValueError('Backup checksum mismatch')
        # Validate every entry before creating or writing the destination.
        destination.mkdir(parents=True)
        for name in manifest:
            path=destination/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(archive.read(name))
    db=sqlite3.connect(destination/'data/branchgap.sqlite')
    try:
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('Restored database failed integrity check')
    finally:db.close()
    return len(manifest)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    create=sub.add_parser('create');create.add_argument('--root',type=Path,default=ROOT);create.add_argument('--output',type=Path,required=True)
    load=sub.add_parser('restore');load.add_argument('--archive',type=Path,required=True);load.add_argument('--destination',type=Path,required=True)
    args=parser.parse_args()
    try:
        count=backup(args.root,args.output) if args.command=='create' else restore(args.archive,args.destination)
        print(f'{args.command}: {count} files verified')
    except (ValueError,sqlite3.Error,zipfile.BadZipFile) as e:parser.exit(1,str(e)+'\n')
