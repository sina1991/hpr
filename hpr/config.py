from dataclasses import dataclass
import os
from pathlib import Path

@dataclass(frozen=True)
class Settings:
    db_path: Path
    api_host: str
    api_port: int
    poll_seconds: float
    upstream_url: str
    api_token: str | None
    max_backfill_pages: int
    schedule_tz: str | None
    market_open: str | None
    market_close: str | None
    symbol: str = "XAUUSD"

    @property
    def pip_size(self) -> float:
        return .0001 if self.symbol == "EURUSD" else .01

    @classmethod
    def from_env(cls):
        data_home = os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local' / 'share'))
        symbol = os.environ.get("HPR_SYMBOL", "XAUUSD")
        if symbol not in {"XAUUSD", "EURUSD"}:
            raise ValueError("HPR_SYMBOL must be XAUUSD or EURUSD")
        eurusd = symbol == "EURUSD"
        return cls(
            symbol=symbol,
            db_path=Path(os.environ.get('HPR_DB_PATH', str(Path(data_home) / ('hpr-eurousd' if eurusd else 'hpr') / (symbol.lower() + '.sqlite3')))).expanduser(),
            api_host=os.environ.get('HPR_API_HOST', '127.0.0.1'),
            api_port=int(os.environ.get('HPR_API_PORT', '18081' if eurusd else '8000')),
            poll_seconds=float(os.environ.get('HPR_POLL_SECONDS', '10')),
            upstream_url=os.environ.get('HPR_BIQUOTE_URL', f'https://biquote.io/api/{symbol}/ohlc'),
            api_token=os.environ.get('HPR_BIQUOTE_TOKEN') or None,
            max_backfill_pages=int(os.environ.get('HPR_BACKFILL_PAGES', '20')),
            schedule_tz=os.environ.get('HPR_MARKET_TIMEZONE') or None,
            market_open=os.environ.get('HPR_MARKET_OPEN') or None,
            market_close=os.environ.get('HPR_MARKET_CLOSE') or None,
        )
