import argparse
import logging
import json
import sqlite3
import uvicorn
from .config import Settings
from .storage import Store
from .collector import BiquoteClient, Collector
from .import_history import import_history

def main():
    parser = argparse.ArgumentParser(description='HPR phase-1 gold data')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('api')
    collect = sub.add_parser('collect')
    collect.add_argument('--once', action='store_true')
    migration = sub.add_parser('import-history', help='import a legacy SQLite snapshot once')
    migration.add_argument('--source', required=True)
    migration.add_argument('--assume-closed', action='store_true')
    migration.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    cfg = Settings.from_env()
    if args.command == 'import-history':
        try:
            report = import_history(args.source, cfg.db_path,
                                    assume_closed=args.assume_closed, dry_run=args.dry_run)
        except (OSError, ValueError, sqlite3.Error) as exc:
            parser.exit(1, f"Import failed: {exc}\n")
        print(json.dumps(report, indent=2))
    elif args.command == 'api':
        uvicorn.run('hpr.api:app', host=cfg.api_host, port=cfg.api_port)
    else:
        Collector(Store(cfg.db_path), BiquoteClient(cfg.upstream_url, cfg.api_token), cfg).run(args.once)

if __name__ == '__main__':
    main()
