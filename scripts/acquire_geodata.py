"""Acquire or refresh versioned external GIS data for BranchGap."""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from api import geodata as geo, geodata_sources as connector
from api.gn_boundaries import database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    storage = Path(os.environ.get('BRANCHGAP_STORAGE',ROOT))
    parser.add_argument('--database',type=Path,default=Path(os.environ.get('BRANCHGAP_DB',storage/'data/branchgap.sqlite')))
    commands = parser.add_subparsers(dest='command',required=True)
    fetch = commands.add_parser('overpass')
    extract = commands.add_parser('extract')
    for command in (fetch,extract):
        command.add_argument('--source-id',required=True)
        command.add_argument('--bbox',nargs=4,type=float,metavar=('WEST','SOUTH','EAST','NORTH'))
        command.add_argument('--categories',nargs='+',default=list(geo.TAGS))
        command.add_argument('--tag-rules',type=Path)
    fetch.add_argument('--contact',required=True)
    fetch.add_argument('--force',action='store_true')
    extract.add_argument('file',type=Path)
    extract.add_argument('--source-date',required=True)
    extract.add_argument('--release',required=True)
    extract.add_argument('--source-url',required=True)
    controlled = commands.add_parser('controlled')
    controlled.add_argument('file',type=Path)
    controlled.add_argument('--metadata',required=True,type=Path)
    controlled.add_argument('--epsg',type=int,default=4326)
    activate = commands.add_parser('activate')
    activate.add_argument('source_id')
    activate.add_argument('version')
    commands.add_parser('list')
    args = parser.parse_args()
    metadata = {}
    try:
        if args.command in ('overpass','extract'):
            bounds = geo.validate_bbox(args.bbox or connector.PILOT)
            custom = json.loads(args.tag_rules.read_text()) if args.tag_rules else None
            rules = connector.rule_set(args.categories,custom)
        if args.command=='overpass':
            result = connector.refresh(args.database,args.source_id,bounds,rules,args.contact,force=args.force)
        elif args.command=='extract':
            if not args.bbox:
                raise ValueError('Explicit --bbox required for extracts')
            metadata = connector.osm_metadata(args.source_id,bounds,rules,'extract',
                         args.source_date,args.release,args.source_url)
            result = geo.import_snapshot(args.database,args.file,connector.osm_features(args.file,rules,bounds),metadata)
        elif args.command=='controlled':
            metadata = json.loads(args.metadata.read_text())
            metadata.update(connector='controlled_geojson', source_epsg=args.epsg)
            if metadata.get('kind') not in geo.CONTROLLED:
                raise ValueError('Choose a controlled layer kind')
            result = geo.import_snapshot(args.database,args.file,connector.controlled_features(args.file,metadata,args.epsg),metadata)
        elif args.command=='activate':
            geo.activate(args.database,args.source_id,args.version)
            result = {'active':args.version}
        else:
            with database(args.database) as db:
                result = geo.versions(db)
    except (ValueError, OSError, RuntimeError, sqlite3.Error, KeyError, TypeError) as error:
        if args.command in {'controlled','extract'} and args.database.is_file():
            source_id = getattr(args,'source_id',None) or (metadata.get('source_id') if isinstance(metadata,dict) else None)
            if isinstance(source_id,str) and geo.SOURCE_KEY.fullmatch(source_id):
                try:
                    with database(args.database,write=True) as db:
                        geo.migrate(db)
                        geo.log(db,source_id,'error',f'{type(error).__name__}: {error}')
                except sqlite3.Error as log_error:
                    print(f'Could not record import failure: {log_error}',file=sys.stderr)
        parser.exit(1,f'Geographic data action failed: {error}\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
