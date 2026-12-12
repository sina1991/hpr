"""Persist chart controls by the authenticated account supplied by the gateway."""
from contextlib import closing
from datetime import datetime
import json
import re
import sqlite3

from .backtest.research_catalog import CATALOG

BOOLEAN_FIELDS = {
    "showGaps", "showAllGaps", "showTrades", "showSMA", "chartShift", "chartCrosshair",
    "showPriceLine", "displayImmediate", "displayPullback", "displayImmediate25",
    "displayRangeBreakout", "displayBreakoutRetest", "execBreakoutRetest", "displayFailedBreakout", "execFailedBreakout", "displayMovingAveragePullback", "execInsideBarBreakout", "displayInsideBarBreakout", "execSwingSweepReversal", "displaySwingSweepReversal", "execOpeningRangeBreakout", "displayOpeningRangeBreakout", "execCompressionBreakout", "displayCompressionBreakout", "execDoubleTopBottom", "displayDoubleTopBottom", "execDonchianATRBreakout", "displayDonchianATRBreakout", "execOutsideBarReversal", "displayOutsideBarReversal", "execStructureRetest", "displayStructureRetest", "execSecondPullbackBreakout", "displaySecondPullbackBreakout", "execThreeBarReversal", "displayThreeBarReversal", "execVWAPReclaim", "displayVWAPReclaim", "execPriorDayBreakout", "displayPriorDayBreakout", "execPriorDayRejection", "displayPriorDayRejection", "execEMAChannelBreakout", "displayEMAChannelBreakout", "execBollingerReentry", "displayBollingerReentry", "execTrendlineBreakout", "displayTrendlineBreakout", "execFlagBreakout", "displayFlagBreakout", "execFailedOutsideBreakout", "displayFailedOutsideBreakout", "execRsiBullishDivergence", "displayRsiBullishDivergence", "execNr7Breakout", "displayNr7Breakout", "execRisingThreeMethods", "displayRisingThreeMethods", "execGapFade", "displayGapFade", "execOpeningDrivePullback", "displayOpeningDrivePullback", "execPreviousDayMidpointRejection", "displayPreviousDayMidpointRejection", "execBollingerKeltnerSqueeze", "displayBollingerKeltnerSqueeze", "execMeasuredMoveContinuation", "displayMeasuredMoveContinuation", "execMacdZeroLinePullback", "displayMacdZeroLinePullback", "execClimacticRangeReversal", "displayClimacticRangeReversal", "execGapAndGo", "displayGapAndGo", "execOpeningRangeRetest", "displayOpeningRangeRetest", "execVwapFirstPullback", "displayVwapFirstPullback", "execInitialBalanceExtensionFade", "displayInitialBalanceExtensionFade", "execAsiaRangeSweep", "displayAsiaRangeSweep", "execRsiFailureSwing", "displayRsiFailureSwing", "execStochasticTrendPullback", "displayStochasticTrendPullback", "execAdxDmiTrendIgnition", "displayAdxDmiTrendIgnition", "execSupertrendFlip", "displaySupertrendFlip", "execPsarFlip", "displayPsarFlip", "execEma921Crossover", "displayEma921Crossover", "execCciRecross", "displayCciRecross", "execMacdHistogramHook", "displayMacdHistogramHook", "execHeikinAshiTurn", "displayHeikinAshiTurn", "execThreePushExhaustion", "displayThreePushExhaustion", "execSymmetricalTriangleBreakout", "displaySymmetricalTriangleBreakout", "execTweezerReversal", "displayTweezerReversal", "execMarubozuMidpointHold", "displayMarubozuMidpointHold", "execFailedOpeningDrive", "displayFailedOpeningDrive", "execMovingAveragePullback", "execImmediate", "execPullback", "execImmediate25", "execRangeBreakout",
}
BOOLEAN_FIELDS.update(f"{prefix}{key}" for key in CATALOG for prefix in ("exec", "display"))
LINE_PREFIXES = ("ENTRY", "SL", "TP")
COLOR_FIELDS = {f"color{line}" for line in LINE_PREFIXES} | {"priceLineColor"}
WIDTH_FIELDS = {f"width{line}" for line in LINE_PREFIXES} | {"priceLineWidth"}
DASH_OPTIONS = {"dash", "solid", "dot"}
OPTIONS = {
    "replayMode": {"hybrid", "m1", "samples"},
    "replaySpeed": {"1", "2", "5", "10", "30", "60", "120", "240", "480", "960", "1200"},
    "preferredStrategy": {"immediate", "pullback", "immediate_25pip", "range_breakout", "breakout_retest", "failed_breakout", "inside_bar_breakout", "swing_sweep_reversal", "opening_range_breakout", "compression_breakout", "double_top_bottom", "donchian_atr_breakout", "outside_bar_reversal", "structure_retest", "second_pullback_breakout", "three_bar_reversal", "vwap_reclaim", "prior_day_breakout", "prior_day_rejection", "ema_channel_breakout", "bollinger_reentry", "trendline_breakout", "flag_breakout", "failed_outside_breakout", "rsi_bullish_divergence", "nr7_breakout", "rising_three_methods", "gap_fade", "opening_drive_pullback", "previous_day_midpoint_rejection", "bollinger_keltner_squeeze", "measured_move_continuation", "macd_zero_line_pullback", "climactic_range_reversal", "gap_and_go", "opening_range_retest", "vwap_first_pullback", "initial_balance_extension_fade", "asia_range_sweep", "rsi_failure_swing", "stochastic_trend_pullback", "adx_dmi_trend_ignition", "supertrend_flip", "psar_flip", "ema_9_21_crossover", "cci_recross", "macd_histogram_hook", "heikin_ashi_turn", "three_push_exhaustion", "symmetrical_triangle_breakout", "tweezer_reversal", "marubozu_midpoint_hold", "failed_opening_drive", "moving_average_pullback", "compare"},
    "liveLimit": {"60", "120", "240", "480", "1000"},
    "chartTF": {"1", "5", "15", "60"},
    "chartType": {"candles", "line", "ohlc"},
    "liveGapStrategy": {"immediate", "pullback", "immediate_25pip", "range_breakout", "breakout_retest", "failed_breakout", "inside_bar_breakout", "swing_sweep_reversal", "opening_range_breakout", "compression_breakout", "double_top_bottom", "donchian_atr_breakout", "outside_bar_reversal", "structure_retest", "second_pullback_breakout", "three_bar_reversal", "vwap_reclaim", "prior_day_breakout", "prior_day_rejection", "ema_channel_breakout", "bollinger_reentry", "trendline_breakout", "flag_breakout", "failed_outside_breakout", "rsi_bullish_divergence", "nr7_breakout", "rising_three_methods", "gap_fade", "opening_drive_pullback", "previous_day_midpoint_rejection", "bollinger_keltner_squeeze", "measured_move_continuation", "macd_zero_line_pullback", "climactic_range_reversal", "gap_and_go", "opening_range_retest", "vwap_first_pullback", "initial_balance_extension_fade", "asia_range_sweep", "rsi_failure_swing", "stochastic_trend_pullback", "adx_dmi_trend_ignition", "supertrend_flip", "psar_flip", "ema_9_21_crossover", "cci_recross", "macd_histogram_hook", "heikin_ashi_turn", "three_push_exhaustion", "symmetrical_triangle_breakout", "tweezer_reversal", "marubozu_midpoint_hold", "failed_opening_drive", "moving_average_pullback"},
    **{f"dash{line}": DASH_OPTIONS for line in LINE_PREFIXES},
    "priceLineDash": DASH_OPTIONS,
}

for field in ("preferredStrategy", "liveGapStrategy"):
    OPTIONS[field].update(CATALOG)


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
