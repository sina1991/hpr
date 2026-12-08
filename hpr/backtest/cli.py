from .engine import Config, run
from .reader import read_bars
from .strategies import MovingAverage, Breakout

def register(sub):
    p = sub.add_parser("backtest", help="simulate strategies on closed XAUUSD history")
    p.add_argument("--strategy", choices=["sma","breakout"], action="append", required=True)
    p.add_argument("--start",type=int)
    p.add_argument("--end",type=int)
    p.add_argument("--fast",type=int,default=10)
    p.add_argument("--slow",type=int,default=30)
    p.add_argument("--lookback",type=int,default=20)
    for name, default in vars(Config()).items():
        p.add_argument("--"+name,type=float,default=default)

def execute(args,path):
    config=Config(**{k:getattr(args,k) for k in vars(Config())})
    bars=read_bars(path,args.start,args.end)
    results=[]
    for name in args.strategy:
        parameters = dict(fast=args.fast,slow=args.slow) if name=="sma" else dict(lookback=args.lookback)
        strategy = (MovingAverage if name=="sma" else Breakout)(**parameters)
        results.append(dict(strategy=name,parameters=parameters,**run(bars,strategy,config)))
    return dict(symbol="XAUUSD",interval="1m",results=results)

def register_spike(sub):
    p = sub.add_parser("scan-spike", help="detect three-bar P-Gaps without trades")
    p.add_argument("--start", type=int)
    p.add_argument("--end", type=int)
    p.add_argument("--min-gap", type=float, default=0)
    p.add_argument("--min-body-ratio", type=float, default=0.6)
    p.add_argument("--min-close-location", type=float, default=0.75)

def execute_spike(args, path):
    from .spike import SpikeConfig, scan
    return scan(read_bars(path,args.start,args.end),
                SpikeConfig(args.min_gap,args.min_body_ratio,args.min_close_location))
