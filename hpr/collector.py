from datetime import datetime, timezone
import fcntl
import json
import logging
import os
import time
import httpx
from .storage import parse_bar
from .schedule import market_status

LOG = logging.getLogger(__name__)

class BiquoteClient:
    def __init__(self, url, token=None, client=None):
        self.url = url
        self.token = token
        self.client = client

    def fetch(self, limit, before=None):
        if type(limit) is not int or not 1 <= limit <= 300:
            raise ValueError('upstream request limit must be 1..300')
        params = {'interval': '1m', 'limit': limit}
        if before is not None:
            params['to'] = datetime.fromtimestamp(before, timezone.utc).isoformat().replace('+00:00', 'Z')
        headers = {'Accept': 'application/json'}
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        if self.client is not None:
            response = self.client.get(self.url, params=params, headers=headers)
            response.raise_for_status()
            raw = response.content
        else:
            with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
                with client.stream('GET', self.url, params=params, headers=headers) as response:
                    response.raise_for_status()
                    raw_buf = bytearray()
                    for chunk in response.iter_bytes():
                        raw_buf.extend(chunk)
                        if len(raw_buf) > 1_000_000:
                            raise ValueError('upstream response too large')
                    raw = bytes(raw_buf)
        if len(raw) > 1_000_000:
            raise ValueError('upstream response too large')
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not isinstance(payload.get('bars'), list):
            raise ValueError('invalid upstream response')
        if len(payload['bars']) > 300:
            raise ValueError('upstream exceeded candle limit')
        return payload['bars']

class Collector:
    def __init__(self, store, client, settings):
        self.store, self.client, self.settings = store, client, settings

    def ingest_latest(self):
        bars = self.client.fetch(300)
        self.store.save_bars(bars)
        return len(bars)

    def backfill(self, max_pages=None):
        max_pages = self.settings.max_backfill_pages if max_pages is None else max_pages
        if not 0 <= max_pages <= 100000:
            raise ValueError('invalid backfill pages')
        state = self.store.status().get('backfill_state')
        if state == 'no_older_data':
            return 0
        previous, _, _ = self.store.bounds()
        if previous is None:
            return 0
        pages = 0
        while pages < max_pages:
            bars = self.client.fetch(300, before=previous - 60)
            if not bars:
                self.store.set_status('backfill_state', 'no_older_data')
                break
            parsed = [parse_bar(b) for b in bars]
            older = [b['time'] for b in parsed if not b['is_open'] and b['time'] < previous]
            if not older:
                self.store.set_status('backfill_state', 'no_older_data')
                break
            self.store.save_bars(bars, historical=True)
            previous = min(older)
            pages += 1
            self.store.set_status('backfill_state', 'pending')
        return pages

    def cycle(self, *, backfill_pages=1, now=None):
        now = time.time() if now is None else now
        market = market_status(now, self.settings.schedule_tz,
                               self.settings.market_open, self.settings.market_close)
        if market['state'] == 'closed':
            self.store.set_status('market_state', 'closed')
            return 0
        self.store.set_status('market_state', market['state'])
        try:
            count = self.ingest_latest()
            if backfill_pages:
                self.backfill(max_pages=backfill_pages)
            return count
        except (httpx.HTTPError, ValueError, TypeError, KeyError, OSError) as exc:
            LOG.exception('Collector error: %s', type(exc).__name__)
            self.store.set_status('error', f'{type(exc).__name__}: {exc}')
            raise

    def run(self, once=False):
        if self.settings.poll_seconds <= 0:
            raise ValueError('poll interval must be positive')
        lock_path = self.store.path.with_suffix('.collector.lock')
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while True:
                try:
                    self.cycle(backfill_pages=self.settings.max_backfill_pages if once else 1)
                except (httpx.HTTPError, ValueError, TypeError, KeyError, OSError):
                    if once:
                        raise
                if once:
                    break
                time.sleep(self.settings.poll_seconds)
        finally:
            os.close(fd)
