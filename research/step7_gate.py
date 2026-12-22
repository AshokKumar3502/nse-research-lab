"""Step 7 acceptance gate: every live or recorded strategy through the SAME checks, from the backtest trades on disk.

Checks (user's brief): >= 200 trades (else TOO LITTLE DATA); profitable after costs and at 2x costs; t >= hurdle and
DSR >= 0.95 with N = 349 trials; positive in at least 2/3 of years; still positive without the best 5% of trades;
beats NIFTY and a random pick (where the source has them); nearby parameters (from the source study, where run).
One bet = one period (a day, or a rebalance for swing). Labels: PAPER CANDIDATE (all pass) / SHADOW (profitable,
t >= 2) / REJECTED / TOO LITTLE DATA. Writes DATA/research/step7_gate.json.
Run: .venv/Scripts/python -m research.step7_gate
"""
import json
import math
import os

import numpy as np
import pandas as pd

from intraday import charges as mis
from lab.skeptic import t_hurdle
from research.step4_tests import dsr
from swing import charges as cnc
from warehouse import config

N = 349
R = os.path.join(config.DATA, "research")


def tstat(s):
    s = pd.Series(s).dropna()
    return float(s.mean() / (s.std(ddof=1) / math.sqrt(len(s)))) if len(s) > 2 and s.std(ddof=1) > 0 else float("nan")


def nifty_fwd(h):
    """date D -> NIFTY 50 from D+1's open to D+h's close (what holding NIFTY over the same trade window earned)."""
    from warehouse import db
    n = db.connect(read_only=True).execute(
        "SELECT date, open, close FROM idx_daily WHERE index_key = 'nifty 50' ORDER BY date").df()
    n["date"] = pd.to_datetime(n.date)
    return pd.Series((n.close.shift(-h) / n.open.shift(-1) - 1).values, index=n.date)


def vs_nifty(tr, h):
    """Per-period mean net minus NIFTY over the same window; -> (pass, text)."""
    tr = tr.assign(date=pd.to_datetime(tr.date))
    diff = (tr.groupby("date").net.mean() - nifty_fwd(h)).dropna()
    return (diff.mean() > 0, "vs NIFTY (D+1 open to D+%d close) %+.2f%% a period, t %.2f" % (h, 100 * diff.mean(), tstat(diff)))


def gate(name, tr, cost, price, extra=None):
    """tr: DataFrame(date, net) per trade, net = fraction after 1x costs; cost = round-trip cost fraction added again for 2x."""
    tr = tr.dropna(subset=["net"]).copy()
    tr["date"] = pd.to_datetime(tr.date)
    per = tr.groupby("date").net.mean()
    per2 = (tr.net - cost).groupby(tr.date).mean()
    yrs = per.groupby(per.index.year).mean()
    top = tr.net.sort_values(ascending=False)
    wo5 = float(top.iloc[max(1, len(top) // 20):].mean()) if len(top) else float("nan")
    t, h, d = tstat(per), t_hurdle(N), dsr(per, N)
    c = {"trades_200": (len(tr) >= 200, "%d trades, %d periods" % (len(tr), len(per))),
         "profitable": (per.mean() > 0, "%+.3f%% a period" % (100 * per.mean())),
         "cost_x2": (per2.mean() > 0, "%+.3f%% at 2x costs" % (100 * per2.mean())),
         "significance": (t >= h, "t %.2f vs hurdle %.2f" % (t, h)),
         "dsr": (d >= 0.95, "DSR %.3f (N %d)" % (d, N)),
         "years": ((yrs > 0).mean() >= 2 / 3, "%d of %d years positive" % ((yrs > 0).sum(), len(yrs))),
         "without_best_5pct": (wo5 > 0, "%+.3f%% a trade without the best 5%%" % (100 * wo5))}
    for k, v in (extra or {}).items():
        c[k] = v
    if len(tr) < 200:
        label = "TOO LITTLE DATA"
    elif all(v[0] for v in c.values() if v[0] is not None):
        label = "PAPER CANDIDATE"
    elif per.mean() > 0 and t >= 2:
        label = "SHADOW"
    else:
        label = "REJECTED"
    out = dict(name=name, price=price, label=label, trades=len(tr), periods=len(per), mean_pct=round(100 * per.mean(), 3),
               t=round(t, 2), dsr=round(d, 3), from_=str(tr.date.min().date()), to=str(tr.date.max().date()),
               by_year_pct={int(y): round(100 * v, 2) for y, v in yrs.items()},
               checks={k: ("PASS " if v[0] else "n/a " if v[0] is None else "FAIL ") + v[1] for k, v in c.items()})
    print(name, label, out["trades"], out["mean_pct"], out["t"], out["dsr"], flush=True)
    return out


def swing_top1():
    """Stock of the day (live since 17 Dec): the model's top pick, 10-session hold, no stop; every 10th day so holds do not overlap."""
    o = pd.read_parquet(os.path.join(R, "step4_oos_control.parquet"))
    lab = pd.read_parquet(os.path.join(config.DATA, "lab", "dataset.parquet"), columns=["date", "sym_id", "fwd_10"])
    o = o.merge(lab, on=["date", "sym_id"], how="left")
    days = sorted(o.date.unique())[::10]
    o = o[o.date.isin(days) & o.fwd_10.notna()]
    top = o.sort_values(["date", "pred"], ascending=[True, False]).groupby("date").head(1)
    c = cnc.cnc_round_trip()
    rnd = o.groupby("date").fwd_10.mean() - c                       # an average random pick of the same day
    diff = (top.set_index("date").fwd_10 - c) - rnd
    return gate("swing stock of the day (model top 1, 10 days, no stop)", top.assign(net=top.fwd_10 - c), c, "REAL daily",
                {"beats_nifty": vs_nifty(top.assign(net=top.fwd_10 - c), 10),
                 "beats_random": (tstat(diff) >= 1.65, "vs same-day average stock %+.2f%%, t %.2f" % (100 * diff.mean(), tstat(diff)))})


def swing_top10():
    from research import step4_g
    o = pd.read_parquet(os.path.join(R, "step4_oos_control.parquet"))
    s, tr = step4_g.cohort(o)
    g = json.load(open(os.path.join(R, "step4_g.json")))["control"]
    return gate("swing top 10 (model, 2-ATR stop, 10 days)", tr.reset_index(drop=True)[["date", "net"]], cnc.cnc_round_trip(), "REAL daily",
                {"beats_nifty": vs_nifty(tr[["date", "net"]], 10),
                 "beats_random": (g["vs_random_t"] >= 1.65, "vs random 10 same days %+.2f%%, t %.2f" % (g["vs_random_pct"], g["vs_random_t"])),
                 "robust": (g["checks"]["robust"] == "PASS", "k = 8 / 12: %s" % g["near_k"])})


def intraday():
    o = pd.read_parquet(os.path.join(config.DATA, "models", "intraday", "oos-0930.parquet"))
    c = mis.round_trip()
    top = o.sort_values(["date", "pred"], ascending=[True, False]).groupby("date").head(5)
    allx = o.groupby("date").ret_close.mean() - c
    diff = top.groupby("date").ret_long_stop.mean() - c - allx
    return gate("intraday 9:30 model (top 5 long, window stop)", top.assign(net=top.ret_long_stop - c), c, "REAL minute",
                {"beats_random": (tstat(diff) >= 1.65, "vs all stocks long %+.3f%%, t %.2f" % (100 * diff.mean(), tstat(diff)))})


def rjump5():
    b = json.load(open(os.path.join(config.ROOT, "docs", "data", "backtest-rjump5.json"), encoding="utf-8"))
    t = pd.DataFrame(b["trades"])
    t = t.assign(net=t.ret / 100)
    return gate("results jump 5 days, 7% stop (cards off since 14 Dec)", t, cnc.cnc_round_trip(), "REAL daily",
                {"beats_nifty": vs_nifty(t, 5)})


def plain_bo():
    t = pd.read_parquet(os.path.join(R, "plainbo_trades.parquet"))
    return gate("plain 9:45 breakout, 11 instruments (underlying to 15:15)", t.assign(net=t.ret), 0.0005, "REAL minute (underlying)",
                {"note_bias": (None, "the 11 instruments were chosen because breakouts worked on them")})


def option_pick():
    r = pd.read_parquet(os.path.join(R, "realcandles.parquet"))
    prem = r.entry * r.lot
    t = pd.DataFrame({"date": r.date, "net": r.real_live_net_1x / prem})
    c = float(((r.real_live_net_1x - r.real_live_net_2x) / prem).mean())
    return gate("option pick of the day (live exits, real option candles)", t, c, "REAL option candles")


def step4(key, name, df, spec):
    """Step 4 result as recorded, with the NIFTY check replaced by a real NIFTY comparison (Step 4 used excess_h,
    which is vs the same day's average stock, not NIFTY)."""
    from lab import backtest
    g = json.load(open(os.path.join(R, "step4_results.json")))[key]
    h = int(spec["hold"])
    hits = backtest.select(df[df["fwd_%d" % h].notna()], spec)
    tr = hits.assign(net=hits["fwd_%d" % h] - cnc.cnc_round_trip())[["date", "net"]]
    ck = dict(g["checks"])
    ck["beats_avg_stock"] = ck.pop("beats_nifty").replace("excess vs NIFTY", "vs the same day's average stock")
    ok, txt = vs_nifty(tr, h)
    ck["beats_nifty"] = ("PASS " if ok else "FAIL ") + txt
    return dict(name=name, price="REAL daily", label=g["label"], trades=g["trades"], periods=g["periods"], mean_pct=g["mean_pct"],
                t=g["t"], dsr=g["dsr"], by_year_pct=g["by_year_pct"], checks=ck, note="from research/step4_tests.py")


def earlier(name, label, text):
    return dict(name=name, price="see note", label=label, note=text)


def main():
    from lab import backtest, spec as specmod
    from research import step4_tests
    df = backtest.load()
    A = json.load(open(os.path.join(specmod.IDEAS_DIR, "results_jump.json"), encoding="utf-8"))
    x = df.merge(step4_tests.pit_events(df), on=["date", "sym_id"], how="left")
    specmod.ALLOWED_NAMES.add("pit_buy_cr")
    E = {"id": "promoter_buying", "mode": "event", "hold": 20, "stop_atr": None, "filter": "pit_buy_cr >= {min_cr}",
         "params": {"min_cr": 1.0}}
    out = [option_pick(), plain_bo(), swing_top1(), swing_top10(), intraday(), rjump5(),
           step4("A results_jump", "A results jump 20 days (shadow)", df, A), step4("E promoter buying", "E promoter buying (shadow)", x, E),
           earlier("fake breakout NIFTY / SENSEX", "REJECTED", "20 Dec study, 2022-26 option model: t about 0.75, far below the "
                   "hurdle; FINNIFTY/MIDCPNIFTY/BANKEX = random side (memory fakebo-other-indices). Not recomputed."),
           earlier("bulk-sell contrarian (paper cards)", "SHADOW", "20 Dec study, F&O stocks 5 days: t 2.2 (hurdle 3.80), "
                   "driven by distressed stocks. Not recomputed."),
           earlier("NIFTY option ORB model backtest 2022-26", "REJECTED", "docs/data/backtest.json: +Rs 89,087 on modelled prices, "
                   "-Rs 94,273 to -Rs 2,89,093 after the known model bias correction (memory option-model-buyer-bias).")]
    json.dump(out, open(os.path.join(R, "step7_gate.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
