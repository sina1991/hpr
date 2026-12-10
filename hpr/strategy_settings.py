"""Validated, per-strategy settings saved in the research state directory."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, Field

FIXED_STOP_STRATEGY = "immediate_25pip"
COMMON_FIELDS = frozenset({"reward", "tp_price"})
STRATEGY_FIELDS = {
    "immediate": COMMON_FIELDS | {"sl_price", "sl_buffer"},
    "pullback": COMMON_FIELDS | {"sl_price", "sl_buffer", "wait"},
    FIXED_STOP_STRATEGY: COMMON_FIELDS | {"pip_size", "stop_pips"},
}


class StrategySettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    reward: float = Field(2, gt=0)
    tp_price: float | None = Field(None, gt=0)
    sl_price: float | None = Field(None, gt=0)
    sl_buffer: float = Field(.01, ge=0)
    wait: int = Field(10, ge=1)
    pip_size: float = Field(.01, gt=0)
    stop_pips: float = Field(25, gt=0)

    @property
    def fixed_distance(self):
        return self.stop_pips * self.pip_size

    @property
    def has_manual_exit(self):
        return self.tp_price is not None or self.sl_price is not None


def load_settings(directory: Path, strategy: str) -> StrategySettings:
    path = directory / f"{strategy}.json"
    try:
        return StrategySettings.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return StrategySettings()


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
