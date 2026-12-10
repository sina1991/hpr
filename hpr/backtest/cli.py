from ..config import Settings
from .engine import Config, run
from .reader import read_bars
from .strategies import MovingAverage, Breakout

def register(sub, live=False):
    p = sub.add_parser("paper-replay" if live else "backtest", help="simulate strategies on closed market history")
    p.add_argument("--strategy", choices=["sma","breakout","spike-immediate","spike-pullback"], action="append", required=True)
    p.add_argument("--start",type=int)
    p.add_argument("--end",type=int)
    p.add_argument("--fast",type=int,default=10)
    p.add_argument("--slow",type=int,default=30)
    p.add_argument("--lookback",type=int,default=20)
    p.add_argument("--pullback-bars",type=int,default=10)
    p.add_argument("--sl-buffer",type=float,default=Settings.from_env().pip_size)
    p.add_argument("--reward-risk",type=float,default=2)
    p.add_argument("--min-gap",type=float,default=0)
    p.add_argument("--min-body-ratio",type=float,default=0.6)
    p.add_argument("--min-close-location",type=float,default=0.75)
    if live:
        p.add_argument("--poll-seconds",type=float,default=10)
        p.add_argument("--once",action="store_true")
    for name, default in vars(Config()).items():
        p.add_argument("--"+name,type=float,default=default)

def execute(args,path, *, liquidate=True):
    config=Config(**{k:getattr(args,k) for k in vars(Config())})
    bars=read_bars(path,args.start,args.end)
    results=[]
    for name in args.strategy:
        if name.startswith("spike-"):
            from .spike_strategy import SpikeStrategy, EntryConfig
            from .spike import SpikeConfig
            from dataclasses import asdict
            entry = EntryConfig(name.removeprefix("spike-"),args.pullback_bars,args.reward_risk,args.sl_buffer)
            detector = SpikeConfig(args.min_gap,args.min_body_ratio,args.min_close_location)
            parameters = dict(entry=asdict(entry),detector=asdict(detector))
            from .replay import run_spike
            results.append(dict(strategy=name,parameters=parameters,**run_spike(bars,config,detector,entry.mode,entry.pullback_bars,entry.reward_risk,args.sl_buffer,liquidate,pip_size=Settings.from_env().pip_size)))
            continue
        else:
            parameters = dict(fast=args.fast,slow=args.slow) if name=="sma" else dict(lookback=args.lookback)
            strategy = (MovingAverage if name=="sma" else Breakout)(**parameters)
        results.append(dict(strategy=name,parameters=parameters,**run(bars,strategy,config,liquidate=liquidate)))
    return dict(symbol=Settings.from_env().symbol,interval="1m",results=results)

def register_spike(sub):
    p = sub.add_parser("scan-spike", help="detect three-bar P-Gaps without trades")
    p.add_argument("--start", type=int)
    p.add_argument("--end", type=int)
    p.add_argument("--min-gap", type=float, default=0)
    p.add_argument("--min-body-ratio", type=float, default=0.6)
    p.add_argument("--min-close-location", type=float, default=0.75)

def execute_spike(args, path):
    from .spike import SpikeConfig, scan
    report = scan(read_bars(path,args.start,args.end),
                SpikeConfig(args.min_gap,args.min_body_ratio,args.min_close_location))
    return dict(report, symbol=Settings.from_env().symbol)

def paper_replay(args,path):
    """Polling research replay, anchored to a fixed start; no durable orders."""
    import json, time, math
    if not math.isfinite(args.poll_seconds) or args.poll_seconds <= 0:
        raise ValueError("poll interval must be positive")
    if args.start is None:
        # Explicit anchor prevents quietly changing historical window.
        raise ValueError("paper-replay requires --start UTC timestamp")
    previous = None
    while True:
        report = execute(args,path,liquidate=False)
        fingerprint = tuple(r["data"]["sha256"] for r in report["results"])
        if fingerprint != previous:
            print(json.dumps(report,allow_nan=False),flush=True)
            previous = fingerprint
        if args.once:
            return
        time.sleep(args.poll_seconds)
