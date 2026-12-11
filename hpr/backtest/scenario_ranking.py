"""Deterministic descriptive ranking; selection never reads final holdout data."""
from pydantic import BaseModel, ConfigDict, Field

WEIGHTS = {"profit":25,"drawdown":25,"pf":15,"stability":15,"oos":15,"trades":5}

class RankingFilters(BaseModel):
    model_config = ConfigDict(extra="forbid",allow_inf_nan=False)
    min_trades: int = Field(100,ge=1)
    min_pf: float = Field(1.2,ge=0)
    max_drawdown_pct: float = Field(15,ge=0)
    require_oos: bool = True
    min_oos_trades: int = Field(1,ge=1)


def profit_factor(m):
    # Existing engine stores null when there are no losing trades.
    return m["profit_factor"] if m["profit_factor"] is not None else (float("inf") if m["net_profit"]>0 else 0.)


def rank_scenarios(training, validation, filters):
    oos = {r["id"]:r["validation"]["metrics"] for r in validation}
    eligible = []
    rejected = dict(trades=0,profit=0,pf=0,drawdown=0,oos=0)
    for r in training:
        m=r["metrics"]; v=oos.get(r["id"])
        if m["trades"] < filters.min_trades: rejected["trades"]+=1
        elif m["net_profit"] <= 0: rejected["profit"]+=1
        elif profit_factor(m)<filters.min_pf: rejected["pf"]+=1
        elif m["max_drawdown_pct"]>filters.max_drawdown_pct: rejected["drawdown"]+=1
        elif filters.require_oos and (not v or v["trades"]<filters.min_oos_trades or v["net_profit"]<=0): rejected["oos"]+=1
        else: eligible.append(dict(**r,oos=v))
    weights=dict(WEIGHTS)
    # Missing metrics are not fabricated; all candidates share identical weighting.
    if not filters.require_oos: weights.pop("oos")
    if any(r["metrics"].get("equity_stability") is None for r in eligible): weights.pop("stability")
    def values(r):
        m=r["metrics"]
        return dict(profit=m["net_profit"],drawdown=-m["max_drawdown_pct"],pf=profit_factor(m),
                    stability=m.get("equity_stability"),oos=r["oos"]["net_profit"] if r["oos"] else None,trades=m["trades"])
    raw={r["id"]:values(r) for r in eligible}
    ranks={r["id"]:{} for r in eligible}
    for key in weights:
        ordered=sorted((raw[r["id"]][key],r["id"]) for r in eligible)
        i=0
        while i<len(ordered):
            j=i+1
            while j<len(ordered) and ordered[j][0]==ordered[i][0]: j+=1
            pct=100*(i+j-1)/2/(len(ordered)-1) if len(ordered)>1 else 100
            for _,sid in ordered[i:j]: ranks[sid][key]=pct
            i=j
    for r in eligible:
        r["components"]=ranks[r["id"]]
        r["score"]=round(sum(r["components"][k]*w for k,w in weights.items())/sum(weights.values()),4)
    eligible.sort(key=lambda r:(-r["score"],r["id"]))
    def winner(key,subset=None):
        rows=eligible if subset is None else subset
        return max(rows,key=lambda r:(raw[r["id"]][key],-r["id"]))["id"] if rows else None
    winners=dict(overall=eligible[0]["id"] if eligible else None,profit=winner("profit"),
                 low_drawdown=winner("drawdown"),stability=winner("stability") if "stability" in weights else None,
                 oos=winner("oos",[r for r in eligible if r["oos"] and r["oos"]["trades"]>=filters.min_oos_trades]))
    return dict(filters=filters.model_dump(),weights=weights,omitted=[k for k in WEIGHTS if k not in weights],
                eligible=len(eligible),total=len(training),rejected=rejected,winners=winners,rows=eligible)
