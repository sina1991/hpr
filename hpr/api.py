import time
import sqlite3
from fastapi import FastAPI, HTTPException, Query
from .config import Settings
from .schedule import market_status
from .storage import Store, SOURCE, INTERVAL

def create_app(db_path=None, settings=None):
    cfg = settings or Settings.from_env()
    store = Store(db_path or cfg.db_path, read_only=True)
    app = FastAPI(title=f'HPR {cfg.symbol} Data API', version='1.0.0')

    @app.get('/health')
    def health():
        try:
            state = store.status()
        except sqlite3.Error:
            raise HTTPException(503, 'Database unavailable') from None
        return {'status': 'ok', 'service': 'hpr-eurousd-data' if cfg.symbol == 'EURUSD' else 'hpr-gold-data',
                'market': market_status(time.time(), cfg.schedule_tz,
                                        cfg.market_open, cfg.market_close),
                'collector_error': state.get('error') or None,
                'last_success': float(state['last_success']) if state.get('last_success') else None}

    @app.get('/api/v1/price')
    def price():
        candle = store.latest()
        if candle is None:
            raise HTTPException(404, 'No candles available')
        return {'symbol': cfg.symbol, 'interval': INTERVAL, 'price': candle['close'],
                'time': candle['time'], 'source': SOURCE, 'is_open': candle['is_open']}

    @app.get('/api/v1/candles')
    def candles(limit: int = Query(100, ge=1, le=10000),
                start_time: int | None = Query(None, ge=0, le=2**63-1),
                end_time: int | None = Query(None, ge=0, le=2**63-1),
                include_open: bool = True):
        if start_time is not None and end_time is not None and start_time > end_time:
            raise HTTPException(400, 'start_time must be less than or equal to end_time')
        result = store.candles(limit=limit, start_time=start_time, end_time=end_time,
                               include_open=include_open)
        return {'symbol': cfg.symbol, 'interval': INTERVAL, 'source': SOURCE,
                'count': store.count(), 'returned': len(result), 'candles': result}

    return app

app = create_app()
