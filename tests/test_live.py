"""Opt-in single request to real Biquote; no production DB writes."""
import os
import pytest
from hpr.collector import BiquoteClient
from hpr.config import Settings
from hpr.storage import parse_bar

pytestmark = pytest.mark.live

@pytest.mark.skipif(os.environ.get('HPR_LIVE_SMOKE') != '1', reason='requires HPR_LIVE_SMOKE=1')
def test_live_biquote_three_bars():
    cfg = Settings.from_env()
    bars = BiquoteClient(cfg.upstream_url, cfg.api_token).fetch(3)
    assert isinstance(bars, list) and len(bars) <= 3
    for candle in bars:
        parse_bar(candle)
