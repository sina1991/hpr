from pathlib import Path
import sqlite3
import tempfile
import unittest
from hpr.import_history import import_history
from hpr.storage import Store
from hpr.collector import Collector
from hpr.config import Settings
from datetime import datetime, timezone

BASE = 1794000000


class ImportHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / 'legacy.db'
        self.dst = Path(self.tmp.name) / 'hpr.db'

    def create_source(self, count, state=True, invalid=False):
        with sqlite3.connect(self.src) as db:
            db.execute('CREATE TABLE candles(time INTEGER PRIMARY KEY, open REAL, high REAL, low REAL, close REAL, tick_volume INTEGER' +
                       (', is_open INTEGER' if state else '') + ')')
            for i in range(count):
                values = (BASE+i*60, 100, 110, 90, 999 if invalid and i == count-1 else 105, 12)
                if state:
                    values += (int(i == count-1 and not invalid),)
                db.execute('INSERT INTO candles VALUES (' + ','.join('?' for _ in values) + ')', values)

    def test_import_unbounded_idempotent_and_no_collector_success(self):
        self.create_source(1501)
        first = import_history(self.src, self.dst)
        second = import_history(self.src, self.dst)
        self.assertEqual(first['changed'], 1500)
        self.assertEqual(first['skipped_open'], 1)
        self.assertEqual(second['changed'], 0)
        self.assertEqual(Store(self.dst).count(), 1500)
        self.assertEqual(Store(self.dst).status(), {})

    def test_legacy_requires_explicit_closed_confirmation(self):
        self.create_source(310, state=False)
        with self.assertRaises(ValueError):
            import_history(self.src, self.dst)
        report = import_history(self.src, self.dst, assume_closed=True, dry_run=True)
        self.assertEqual(report['closed'], 310)
        self.assertFalse(self.dst.exists())
        self.assertEqual(import_history(self.src, self.dst, assume_closed=True)['changed'], 310)

    def test_bad_source_rolls_back_all_rows(self):
        self.create_source(500, invalid=True)
        with self.assertRaises(ValueError):
            import_history(self.src, self.dst)
        self.assertEqual(Store(self.dst).count(), 0)

    def test_existing_closed_wins_and_open_can_complete(self):
        self.create_source(3, state=False)
        store = Store(self.dst)
        with store.connect() as db:
            db.execute('INSERT INTO candles VALUES (?,?,?,?,?,?,?)', (BASE,100,110,90,108,12,0))
            db.execute('INSERT INTO candles VALUES (?,?,?,?,?,?,?)', (BASE+60,100,110,90,108,12,1))
        import_history(self.src, self.dst, assume_closed=True)
        rows = store.candles()
        self.assertEqual(rows[0]['close'], 108)
        self.assertEqual(rows[1]['close'], 105)
        self.assertFalse(rows[1]['is_open'])
        self.assertEqual(store.count(), 3)

    def test_collector_bridges_imported_history_and_restart(self):
        self.create_source(300, state=False)
        import_history(self.src, self.dst, assume_closed=True)
        def bar(n):
            return dict(openTime=datetime.fromtimestamp(BASE+n*60, timezone.utc).isoformat(),
                        open=100, high=110, low=90, close=105, isOpen=False)
        class Client:
            def fetch(self, limit, before=None):
                assert limit <= 300
                end = 1200 if before is None else (before-BASE)//60+1
                return [bar(i) for i in range(max(0, end-limit), end)]
        store = Store(self.dst)
        col = Collector(store, Client(), Settings.from_env())
        col.ingest_latest()
        self.assertEqual(col.catch_up(1), 1)
        self.assertEqual(store.status()['catchup_state'], 'pending')
        restarted = Collector(Store(self.dst), Client(), Settings.from_env())
        self.assertEqual(restarted.catch_up(1), 1)
        self.assertEqual(store.count(), 1200)
        self.assertEqual(store.status()['catchup_state'], 'reached_previous_history')

    def test_same_file_rejected(self):
        self.create_source(1)
        with self.assertRaises(ValueError):
            import_history(self.src, self.src)


if __name__ == '__main__':
    unittest.main()
