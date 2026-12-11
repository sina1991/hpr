"""Validated, per-strategy settings saved in the research state directory."""
import os
from typing import Literal
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, Field

from .backtest.advanced_patterns import (
    ADVANCED_STRATEGIES, BOLLINGER_REENTRY, EMA_CHANNEL, PRIOR_DAY_BREAKOUT, PRIOR_DAY_REJECTION,
    SHORT_WINDOWS, TRENDLINE, VWAP_RECLAIM, BollingerReentry, EMAChannelBreakout, PriorDayPattern,
    ShortWindowPattern, TrendlineBreakout, VWAPReclaim,
)
from .backtest.engine import Config
from .backtest.research_catalog import CATALOG, ResearchDetector
from .backtest.strategy_pack import PACK, SESSION, VWAP_FIRST, detector as pack_detector
from .backtest.spike import SpikeConfig, SpikeDetector
from .backtest.range_breakout import RangeBreakoutDetector

from .backtest.breakout_retest import BreakoutRetestDetector
from .backtest.failed_breakout import FailedBreakoutDetector
from .backtest.candle_patterns import (
    COMPRESSION, INSIDE_BAR, OPENING_RANGE, PATTERN_STRATEGIES, SWING_SWEEP,
    CompressionBreakout, InsideBarBreakout, OpeningRangeBreakout, SwingSweepReversal,
)
from .backtest.confirmation_patterns import (
    CONFIRMATION_STRATEGIES, DONCHIAN_ATR, DOUBLE_TOP_BOTTOM, OUTSIDE_BAR, STRUCTURE_RETEST,
    DonchianATRBreakout, DoubleTopBottom, OutsideBarReversal, StructureRetest,
)
from .backtest.moving_average_pullback import MovingAveragePullbackDetector

FIXED_STOP_STRATEGY = "immediate_25pip"
RANGE_BREAKOUT_STRATEGY = "range_breakout"
BREAKOUT_RETEST_STRATEGY = "breakout_retest"
FAILED_BREAKOUT_STRATEGY = "failed_breakout"
MOVING_AVERAGE_PULLBACK_STRATEGY = "moving_average_pullback"
RANGE_STRATEGIES = frozenset({RANGE_BREAKOUT_STRATEGY, BREAKOUT_RETEST_STRATEGY, FAILED_BREAKOUT_STRATEGY})
NEXT_OPEN_STRATEGIES = RANGE_STRATEGIES | PATTERN_STRATEGIES | CONFIRMATION_STRATEGIES | ADVANCED_STRATEGIES | PACK.keys() | CATALOG.keys() | {MOVING_AVERAGE_PULLBACK_STRATEGY}
DETECTION_FIELDS = frozenset({"min_gap", "body", "location"})
EXECUTION_FIELDS = frozenset({"capital", "quantity", "spread", "slippage", "commission"})
COMMON_FIELDS = DETECTION_FIELDS | EXECUTION_FIELDS | {"reward", "tp_price"}
PATTERN_FIELDS = {
    **dict.fromkeys(CATALOG, frozenset()),
    **{key: {"session_start_minute"} if number in SESSION - {36} or key == VWAP_FIRST else set()
       for key, (number, _) in PACK.items()},
    **dict.fromkeys(ADVANCED_STRATEGIES, frozenset()),
    VWAP_RECLAIM: {"session_start_minute"},
    BOLLINGER_REENTRY: {"bollinger_deviation"},
    TRENDLINE: {"swing_max_age"},
    DOUBLE_TOP_BOTTOM: {"double_tolerance_ticks", "double_window_bars"},
    DONCHIAN_ATR: {"donchian_bars", "atr_factor"},
    OUTSIDE_BAR: {"outside_close_location"},
    STRUCTURE_RETEST: {"swing_max_age", "retest_bars"},
    INSIDE_BAR: {"inside_wait_bars"},
    SWING_SWEEP: {"swing_max_age"},
    OPENING_RANGE: {"session_start_minute", "opening_minutes"},
    COMPRESSION: set(),
}
STRATEGY_FIELDS = {
    **{name: EXECUTION_FIELDS | {"tick_size", "reward"} | fields for name, fields in PATTERN_FIELDS.items()},
    "immediate": COMMON_FIELDS | {"sl_price", "sl_buffer"},
    "pullback": COMMON_FIELDS | {"sl_price", "sl_buffer", "wait"},
    FIXED_STOP_STRATEGY: COMMON_FIELDS | {"pip_size", "stop_pips"},
    RANGE_BREAKOUT_STRATEGY: EXECUTION_FIELDS | {"range_bars", "reward"},
    BREAKOUT_RETEST_STRATEGY: EXECUTION_FIELDS | {"range_bars", "retest_bars", "tick_size", "reward"},
    FAILED_BREAKOUT_STRATEGY: EXECUTION_FIELDS | {"range_bars", "failure_bars", "tick_size", "reward"},
    MOVING_AVERAGE_PULLBACK_STRATEGY: EXECUTION_FIELDS | {"tick_size", "reward"},
}


class StrategySettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    range_bars: int = Field(6, ge=2, le=120)
    retest_bars: int = Field(5, ge=1, le=120)
    failure_bars: int = Field(3, ge=1, le=120)
    inside_wait_bars: int = Field(5, ge=1, le=120)
    swing_max_age: int = Field(120, ge=3, le=720)
    session_start_minute: int = Field(0, ge=0, le=1439)
    opening_minutes: int = Field(15, ge=1, le=120)
    double_tolerance_ticks: int = Field(3, ge=1, le=10000)
    double_window_bars: int = Field(40, ge=3, le=720)
    donchian_bars: int = Field(20, ge=2, le=120)
    atr_factor: float = Field(1.5, gt=0)
    outside_close_location: float = Field(.75, gt=.5, le=1)
    bollinger_deviation: float = Field(2, gt=0, le=10)
    tick_size: float = Field(.01, gt=0)
    min_gap: float = Field(0, ge=0)
    body: float = Field(.6, ge=0, le=1)
    location: float = Field(.75, ge=0, le=1)
    capital: float = Field(10000, gt=0)
    quantity: float = Field(1, gt=0)
    spread: float = Field(0, ge=0)
    slippage: float = Field(0, ge=0)
    commission: float = Field(0, ge=0)
    reward: float = Field(2, gt=0)
    tp_price: float | None = Field(None, gt=0)
    sl_price: float | None = Field(None, gt=0)
    sl_buffer: float = Field(.01, ge=0)
    wait: int = Field(10, ge=1)
    pip_size: float = Field(.01, gt=0)
    stop_pips: float = Field(25, gt=0)

    def detector_config(self) -> SpikeConfig:
        return SpikeConfig(self.min_gap, self.body, self.location)

    def signal_detector(self, strategy):
        if strategy == BREAKOUT_RETEST_STRATEGY:
            return BreakoutRetestDetector(self.range_bars, self.retest_bars)
        if strategy == FAILED_BREAKOUT_STRATEGY:
            return FailedBreakoutDetector(self.range_bars, self.failure_bars)
        if strategy == MOVING_AVERAGE_PULLBACK_STRATEGY:
            return MovingAveragePullbackDetector()
        if strategy == RANGE_BREAKOUT_STRATEGY:
            return RangeBreakoutDetector(self.range_bars)
        if strategy == INSIDE_BAR:
            return InsideBarBreakout(self.inside_wait_bars)
        if strategy == SWING_SWEEP:
            return SwingSweepReversal(self.swing_max_age)
        if strategy == OPENING_RANGE:
            return OpeningRangeBreakout(self.session_start_minute, self.opening_minutes)
        if strategy == COMPRESSION:
            return CompressionBreakout()
        if strategy == DOUBLE_TOP_BOTTOM:
            return DoubleTopBottom(self.double_tolerance_ticks * self.tick_size, self.double_window_bars)
        if strategy == DONCHIAN_ATR:
            return DonchianATRBreakout(self.donchian_bars, self.atr_factor)
        if strategy == OUTSIDE_BAR:
            return OutsideBarReversal(self.outside_close_location)
        if strategy == STRUCTURE_RETEST:
            return StructureRetest(self.swing_max_age, self.retest_bars)
        if strategy in SHORT_WINDOWS:
            return ShortWindowPattern(*SHORT_WINDOWS[strategy])
        if strategy == VWAP_RECLAIM:
            return VWAPReclaim(self.session_start_minute)
        if strategy in (PRIOR_DAY_BREAKOUT, PRIOR_DAY_REJECTION):
            return PriorDayPattern(strategy)
        if strategy == EMA_CHANNEL:
            return EMAChannelBreakout()
        if strategy == BOLLINGER_REENTRY:
            return BollingerReentry(self.bollinger_deviation)
        if strategy == TRENDLINE:
            return TrendlineBreakout(self.swing_max_age)
        if strategy in CATALOG:
            return ResearchDetector(strategy)
        if strategy in PACK:
            return pack_detector(strategy, self)
        return SpikeDetector(self.detector_config())

    def execution_config(self) -> Config:
        return Config(**self.model_dump(include=EXECUTION_FIELDS))

    @property
    def fixed_distance(self):
        return self.stop_pips * self.pip_size

    @property
    def has_manual_exit(self):
        return self.tp_price is not None or self.sl_price is not None



class StrategySettingsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    strategy: str
    settings: StrategySettings


def load_settings(directory: Path, strategy: str, *, defaults=None) -> StrategySettings:
    path = directory / f"{strategy}.json"
    try:
        values = StrategySettings.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defaults if defaults is not None else StrategySettings()
    if values.model_fields_set - STRATEGY_FIELDS[strategy]:
        raise ValueError("Saved settings do not apply to this strategy")
    return values


def save_settings(directory: Path, strategy: str, values: StrategySettings):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = values.model_dump_json(include=STRATEGY_FIELDS[strategy], indent=2)
    temp_path = None
    try:
        with NamedTemporaryFile(dir=directory, mode="w", encoding="utf-8", delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(data + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        temp_path.replace(directory / f"{strategy}.json")
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
