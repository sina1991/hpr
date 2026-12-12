"""Generate repeatable, executable candle fixtures for the strategy catalog."""

import json
from collections import defaultdict
from pathlib import Path
from random import Random

from hpr.backtest.engine import Candle
from hpr.backtest.research_catalog import CATALOG, ResearchDetector


def build():
    rng = Random(50150)
    scores = defaultdict(dict)
    detectors = {key: ResearchDetector(key, scores[spec.family.key]) for key,spec in CATALOG.items()}
    bars = []
    confirmed = {}
    examples = {}
    price = 4200.0
    for i in range(6000):
        drift = (-.65, 0, .65, .05)[(i//27)%4]
        close = round(price + rng.gauss(drift, 1.65), 2)
        high = round(max(price,close) + rng.uniform(.03,.44), 2)
        low = round(min(price,close) - rng.uniform(.03,.44), 2)
        bar = Candle(i*60,price,high,low,close)
        price = close
        bars.append([bar.open,bar.high,bar.low,bar.close])
        for key,event in confirmed.items():
            side = 1 if event.direction == "bull" else -1
            if (bar.open-event.stop_reference)*side > 0:
                examples[key] = {"confirm": i-1, "trigger": event.swing_time//60,
                                 "direction": event.direction, "stop_reference": event.stop_reference,
                                 "trigger_price": event.swing_price}
                del detectors[key]
        if not detectors:
            break
        confirmed = {key: event for key,detector in detectors.items() if (event:=detector.on_bar(bar))}
    if detectors:
        raise RuntimeError(f"No executable guide found for {', '.join(detectors)}")
    return {"candles": bars, "examples": examples}


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "hpr/dashboard_assets/research-examples.json"
    path.write_text(json.dumps(build(), separators=(",",":"))+"\n", encoding="utf-8")
