import argparse
import logging
import uvicorn
from .config import Settings
from .storage import Store
from .collector import BiquoteClient, Collector

def main():
    parser = argparse.ArgumentParser(description='HPR phase-1 gold data')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('api')
    collect = sub.add_parser('collect')
    collect.add_argument('--once', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    cfg = Settings.from_env()
    if args.command == 'api':
        uvicorn.run('hpr.api:app', host=cfg.api_host, port=cfg.api_port)
    else:
        Collector(Store(cfg.db_path), BiquoteClient(cfg.upstream_url, cfg.api_token), cfg).run(args.once)

if __name__ == '__main__':
    main()
