import argparse
import logging
import json
import sqlite3
import uvicorn
from .config import Settings
from .storage import Store
from .collector import BiquoteClient, Collector
from .import_history import import_history
from .backtest.cli import register, execute, register_spike, execute_spike, paper_replay

def main():
    eurusd = Settings.from_env().symbol == 'EURUSD'
    parser = argparse.ArgumentParser(description='HPR market data and historical research')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('api')
    web = sub.add_parser('dashboard')
    web.add_argument('--port',type=int,default=8768 if eurusd else 8765)
    web.add_argument('--root-path', default='/hpr-eurousd' if eurusd else '')
    history = sub.add_parser('historical-dashboard')
    history.add_argument('--port', type=int, default=8769)
    history.add_argument('--root-path', default='')
    history.add_argument('--data-dir', required=True)
    collect = sub.add_parser('collect')
    collect.add_argument('--once', action='store_true')
    migration = sub.add_parser('import-history', help='import a legacy SQLite snapshot once')
    migration.add_argument('--source', required=True)
    migration.add_argument('--assume-closed', action='store_true')
    migration.add_argument('--dry-run', action='store_true')
    register(sub)
    register(sub, live=True)
    register_spike(sub)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    cfg = Settings.from_env()
    if args.command == 'dashboard':
        from .dashboard import create_app
        uvicorn.run(create_app(cfg.db_path, root_path=args.root_path, settings=cfg),host='127.0.0.1',port=args.port)
    elif args.command == 'historical-dashboard':
        from .historical import create_historical_app
        uvicorn.run(create_historical_app(args.data_dir, args.root_path), host='127.0.0.1', port=args.port)
    elif args.command == 'paper-replay':
        try:
            paper_replay(args, cfg.db_path)
        except KeyboardInterrupt:
            return
        except (OSError, ValueError, sqlite3.Error) as exc:
            parser.exit(1, f'Paper replay failed: {exc}\n')
    elif args.command in ('backtest', 'scan-spike'):
        try:
            action = execute if args.command == "backtest" else execute_spike
            print(json.dumps(action(args, cfg.db_path), allow_nan=False))
        except (OSError, ValueError, sqlite3.Error) as exc:
            parser.exit(1, f'Backtest failed: {exc}\n')
    elif args.command == 'import-history':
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
