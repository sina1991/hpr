from contextlib import closing
from ..storage import Store
from .engine import Candle

def read_bars(path, start=None, end=None, *, include_volume=False):
    """One read-only SQLite snapshot, no HTTP limit; inclusive UTC open timestamps."""
    for value in (start,end):
        if value is not None and (type(value) is not int or not 0 <= value < 2**63):
            raise ValueError("invalid UTC timestamp")
    if start is not None and end is not None and start > end:
        raise ValueError("start must precede end")
    fields = "time,open,high,low,close,tick_volume" if include_volume else "time,open,high,low,close"
    sql = f"SELECT {fields} FROM candles WHERE is_open=0"
    params = []
    for field, value in (("time>=?",start),("time<=?",end)):
        if value is not None:
            sql += " AND "+field
            params.append(value)
    with closing(Store(path,read_only=True).connect()) as db:
        return [Candle(*row) for row in db.execute(sql+" ORDER BY time",params)]
