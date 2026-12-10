"""Persist chart controls by the authenticated account supplied by the gateway."""
from contextlib import closing
from datetime import datetime
import json
import re
import sqlite3

BOOLEAN_FIELDS = {
    "showGaps", "showAllGaps", "showTrades", "showSMA", "chartShift", "chartCrosshair",
    "showPriceLine", "displayImmediate", "displayPullback", "displayImmediate25",
    "displayRangeBreakout", "displayBreakoutRetest", "execBreakoutRetest", "displayFailedBreakout", "execFailedBreakout", "displayMovingAveragePullback", "execInsideBarBreakout", "displayInsideBarBreakout", "execSwingSweepReversal", "displaySwingSweepReversal", "execOpeningRangeBreakout", "displayOpeningRangeBreakout", "execCompressionBreakout", "displayCompressionBreakout", "execDoubleTopBottom", "displayDoubleTopBottom", "execDonchianATRBreakout", "displayDonchianATRBreakout", "execOutsideBarReversal", "displayOutsideBarReversal", "execStructureRetest", "displayStructureRetest", "execSecondPullbackBreakout", "displaySecondPullbackBreakout", "execThreeBarReversal", "displayThreeBarReversal", "execVWAPReclaim", "displayVWAPReclaim", "execPriorDayBreakout", "displayPriorDayBreakout", "execPriorDayRejection", "displayPriorDayRejection", "execEMAChannelBreakout", "displayEMAChannelBreakout", "execBollingerReentry", "displayBollingerReentry", "execTrendlineBreakout", "displayTrendlineBreakout", "execFlagBreakout", "displayFlagBreakout", "execFailedOutsideBreakout", "displayFailedOutsideBreakout", "execMovingAveragePullback", "execImmediate", "execPullback", "execImmediate25", "execRangeBreakout",
}
LINE_PREFIXES = ("ENTRY", "SL", "TP")
COLOR_FIELDS = {f"color{line}" for line in LINE_PREFIXES} | {"priceLineColor"}
WIDTH_FIELDS = {f"width{line}" for line in LINE_PREFIXES} | {"priceLineWidth"}
DASH_OPTIONS = {"dash", "solid", "dot"}
OPTIONS = {
    "replayMode": {"hybrid", "m1", "samples"},
    "replaySpeed": {"1", "2", "5", "10", "30", "60", "120", "240", "480", "960", "1200"},
    "preferredStrategy": {"immediate", "pullback", "immediate_25pip", "range_breakout", "breakout_retest", "failed_breakout", "inside_bar_breakout", "swing_sweep_reversal", "opening_range_breakout", "compression_breakout", "double_top_bottom", "donchian_atr_breakout", "outside_bar_reversal", "structure_retest", "second_pullback_breakout", "three_bar_reversal", "vwap_reclaim", "prior_day_breakout", "prior_day_rejection", "ema_channel_breakout", "bollinger_reentry", "trendline_breakout", "flag_breakout", "failed_outside_breakout", "moving_average_pullback", "compare"},
    "liveLimit": {"60", "120", "240", "480", "1000"},
    "chartTF": {"1", "5", "15", "60"},
    "chartType": {"candles", "line", "ohlc"},
    "liveGapStrategy": {"immediate", "pullback", "immediate_25pip", "range_breakout", "breakout_retest", "failed_breakout", "inside_bar_breakout", "swing_sweep_reversal", "opening_range_breakout", "compression_breakout", "double_top_bottom", "donchian_atr_breakout", "outside_bar_reversal", "structure_retest", "second_pullback_breakout", "three_bar_reversal", "vwap_reclaim", "prior_day_breakout", "prior_day_rejection", "ema_channel_breakout", "bollinger_reentry", "trendline_breakout", "flag_breakout", "failed_outside_breakout", "moving_average_pullback"},
    **{f"dash{line}": DASH_OPTIONS for line in LINE_PREFIXES},
    "priceLineDash": DASH_OPTIONS,
}


def valid_preference(name, value):
    if name in {"start", "end"}:
        if value == "":
            return True
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", value):
            return False
        try:
            datetime.fromisoformat(value)
        except ValueError:
            return False
        return True
    if name in BOOLEAN_FIELDS:
        return type(value) is bool
    if name in WIDTH_FIELDS:
        return type(value) is int and 1 <= value <= 5
    if name in COLOR_FIELDS:
        return isinstance(value, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", value) is not None
    return isinstance(value, str) and value in OPTIONS.get(name, ())


def read_chart_preferences(connection, account):
    row = connection.execute(
        "SELECT settings FROM chart_preferences WHERE account = ?", (account,)
    ).fetchone()
    if row is None:
        return {}
    return json.loads(row[0])


def supported_preferences(settings):
    return {name: value for name, value in settings.items() if valid_preference(name, value)}


def chart_preferences(path, account, changes=None):
    if changes is None and not path.exists():
        return {}
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS chart_preferences
                      (account TEXT PRIMARY KEY, settings TEXT NOT NULL)""")
        if changes is None:
            return supported_preferences(read_chart_preferences(db, account))
        db.execute("BEGIN IMMEDIATE")
        settings = read_chart_preferences(db, account)
        settings.update(changes)
        db.execute("""INSERT INTO chart_preferences(account, settings) VALUES(?, ?)
                      ON CONFLICT(account) DO UPDATE SET settings = excluded.settings""",
                   (account, json.dumps(settings)))
        return supported_preferences(settings)
