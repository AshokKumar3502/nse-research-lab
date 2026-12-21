"""Breakdowns for the Stocks in Play report (reads DATA/research/sip/trades_<v>_<year>.parquet at 0.05% slippage).
Run: .venv/Scripts/python -m research.sip_report C
"""
import json
import os
import sys

import numpy as np
import pandas as pd

from research import stocks_in_play as sip
from warehouse import db


def summary(t):
    if t.empty:
        return dict(trades=0)
    w, l = t.net[t.net > 0], t.net[t.net <= 0]
    daily = t.groupby("date").net.sum()
    return dict(trades=len(t), win_pct=round(100 * len(w) / len(t), 1), net_rs=round(t.net.sum()),
                net_pct=round(100 * (t.net / t.notional).mean(), 3),
                pf=round(w.sum() / -l.sum(), 2) if l.sum() < 0 else None, t=round(sip.tstat(daily), 2))


def breakdown(t, res_days):
    t = t.copy()
    t["year"] = t.date.dt.year
    t["dir"] = np.where(t.side > 0, "long", "short")
    t["band"] = pd.cut(t.rvol, [2, 3, 5, np.inf], right=False, labels=["2-3", "3-5", "5+"])
    t["results"] = ["results day" if (np.datetime64(d, "ns"), s) in res_days else "other" for d, s in zip(t.date, t.symbol)]
    out = {k: {str(g): summary(x) for g, x in t.groupby(k, observed=True)} for k in ("year", "dir", "band", "results")}
    daily = t.groupby("date").net.sum()
    best5 = daily.nlargest(5).index
    top = t.net.sort_values(ascending=False)
    out["without_best_5_days_rs"] = round(t[~t.date.isin(best5)].net.sum())
    out["without_best_5pct_trades_rs"] = round(top.iloc[max(1, len(top) // 20):].sum())
    out["trades_per_month"] = round(t.groupby(t.date.dt.to_period("M")).size().reindex(
        pd.period_range(t.date.min(), t.date.max(), freq="M"), fill_value=0).mean(), 1)
    out["gross_rs"], out["cost_rs"] = round(t.gross.sum()), round(t.cost_rs.sum())
    gp = t.gross[t.gross > 0].sum()
    out["cost_share_of_gross_profit_pct"] = round(100 * t.cost_rs.sum() / gp, 1) if gp > 0 else None
    out["cost_share_of_net_gross_pct"] = round(100 * t.cost_rs.sum() / t.gross.sum(), 1) if t.gross.sum() > 0 else None
    return out


if __name__ == "__main__":
    v = sys.argv[1]
    rd = sip.results_days(db.connect(read_only=True))
    out = {}
    for y in ("2022", "2025"):
        f = os.path.join(sip.OUT, "trades_%s_%s.parquet" % (v, y))
        if os.path.exists(f):
            out[y] = breakdown(pd.read_parquet(f), rd)
            print(y, json.dumps(out[y], default=str))
    json.dump(out, open(os.path.join(sip.OUT, "breakdown_%s.json" % v), "w"), indent=1, default=str)
