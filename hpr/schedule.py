from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

def _clock(value):
    try:
        hh, mm = map(int, value.split(':'))
        if not (0 <= hh < 24 and 0 <= mm < 60):
            raise ValueError
        return time(hh, mm)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError('market clock must be HH:MM') from exc

def market_status(now, tz=None, opening=None, closing=None):
    """Sunday reopening, Friday close; only when source hours are configured."""
    if not all((tz, opening, closing)):
        return {'state': 'unknown', 'reason': 'market_schedule_not_configured'}
    try:
        local = datetime.fromtimestamp(now, timezone.utc).astimezone(ZoneInfo(tz))
    except ZoneInfoNotFoundError as exc:
        raise ValueError('unknown market timezone') from exc
    start, end = _clock(opening), _clock(closing)
    weekday, clock = local.weekday(), local.time()
    active = (weekday in (0, 1, 2, 3) or (weekday == 6 and clock >= start)
              or (weekday == 4 and clock < end))
    return {'state': 'open' if active else 'closed', 'timezone': tz,
            'session_open': opening, 'session_close': closing,
            'schedule_verified': False}
