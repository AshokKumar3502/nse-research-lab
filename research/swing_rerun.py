"""Step 2 of the 2-5 day swing plan: every existing swing rule, unchanged, through lab/honest.py. No new ideas, no tuning.

  python -m research.swing_rerun model5     walk-forward scores of the 5-day ranker (one stock a day), a few minutes
  python -m research.swing_rerun            all rules -> research/swing_rerun.json and state/lab/expected_range.json

Reads the warehouse and the lab dataset at NSEWH_DATA; writes only inside this checkout.
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

from lab import backtest, honest, scoreboard, skeptic, spec as specmod
from swing import model as swing_model
from warehouse import config, db

N_TRIALS = 348                  # every variant in research/variant_log.csv; a rerun of an old rule is not a new try
OOS5 = os.path.join(config.ROOT, "data", "research", "oos-h5.parquet")
OUT = os.path.join(config.ROOT, "research", "swing_rerun.json")
EXPECTED = scoreboard.PATH
SLIPS = (0.0005, 0.001)


def model5():
    df = backtest.load()
    if "excess_5" not in df:
        df["excess_5"] = df.fwd_5 - df.groupby("date").fwd_5.transform("mean")
    o = swing_model.walk_forward(df, "excess_5")
    os.makedirs(os.path.dirname(OOS5), exist_ok=True)
    o[["date", "sym_id", "pred"]].to_parquet(OOS5, index=False)


def cohort(df, hold, rank, k, ascending=False, days=None):
    """The top k by `rank` on every hold-th session, the lab's rebalance."""
    keep = np.array(sorted((df if days is None else days).date.unique()))[::hold]
    h = df[df.date.isin(keep)].sort_values(["date", rank, "sym_id"], ascending=[True, ascending, True]).groupby("date").head(k)
    return h.assign(priority=-h[rank] if ascending else h[rank])


def idea(df, sp):
    h = backtest.select(df, sp)
    if sp["mode"] == "event":
        return h.assign(priority=h.result_turn_mult if "result_turn_mult" in sp["filter"] else h.turn_ratio_5_60)
    return cohort(h, int(sp["hold"]), sp["rank"].lstrip("-"), int(sp["k"]), not sp["rank"].startswith("-"), df)


def bulk_sells(con, df):
    from papertrade import bulk_sell as B
    rows = set()
    for f in glob.glob(os.path.join(config.DATA, "raw", "deals", "deals_bulk", "*.json")):
        with open(f, encoding="utf-8") as fh:
            rows |= {(x["date"], x["symbol"], x["client"].strip().upper(), 1 if x["side"].upper().startswith("B") else -1, x["value_inr"] or 0.0)
                     for x in json.load(fh)}
    fo = con.execute("SELECT date, symbol FROM fo_universe").df()
    fo = set(zip(pd.to_datetime(fo.date), fo.symbol))
    s = pd.DataFrame(B.signals(sorted(rows), {r[1] for r in rows}))
    s = s.assign(date=pd.to_datetime(s.day))
    s = s[[k in fo for k in zip(s.date, s.symbol)]]
    m = {}
    for sym, a, b, sid in con.execute("SELECT symbol, valid_from, valid_until, sym_id FROM symbol_map").fetchall():
        m.setdefault(sym, []).append((pd.Timestamp(a or "1990-01-01"), pd.Timestamp(b or "2100-01-01"), sid))
    s["sym_id"] = [next((i for a, b, i in m.get(x, []) if a <= d <= b), x) for d, x in zip(s.date, s.symbol)]
    return df.merge(s[["date", "sym_id", "sold_cr"]].drop_duplicates(["date", "sym_id"]), on=["date", "sym_id"]).assign(priority=lambda x: x.sold_cr)


def strategies(con, df, px):
    """[(id, signals, hold, stop)]"""
    out = [(s["id"], idea(df, s), int(s["hold"]), "atr" if s["stop_atr"] else None) for s in specmod.load_ideas()[0]]
    rj = next(s for i, s, *_ in out if i == "results_jump")
    out += [("rjump5_all_prices", rj, 5, 0.07), ("rjump5_to_1000 (as published)", rj[rj.close <= 1000], 5, 0.07)]
    t, s = df.date.map(px.di).to_numpy(int), df.sym_id.map(px.si).to_numpy(int)
    mom = np.where(t >= 252, px.c[np.maximum(t - 21, 0), s] / px.c[np.maximum(t - 252, 0), s] - 1, np.nan)
    d = df.assign(mom12_1=mom)
    out.append(("momentum_12_1", cohort(d[(d.mom12_1 > 0.2) & (d.ma50_over_ma200 > 0) & ~d.avoid], 20, "mom12_1", 10, days=d), 20, None))
    o = df.merge(pd.read_parquet(os.path.join(config.DATA, "models", "swing", "oos-h10.parquet"), columns=["date", "sym_id", "pred"]),
                 on=["date", "sym_id"])
    out += [("model_top_10d", cohort(o, 10, "pred", 10), 10, None),
            ("model_top_regime_10d", cohort(o[o.nifty_above_ma200 == 1], 10, "pred", 10, days=o), 10, None)]
    if os.path.exists(OOS5):
        o = df.merge(pd.read_parquet(OOS5), on=["date", "sym_id"])
        out.append(("one_a_day_5d", cohort(o[(o.close <= 1000) & ~o.avoid], 1, "pred", 1), 5, 0.07))
    from research.step4_tests import pit_events
    p = df.merge(pit_events(df), on=["date", "sym_id"])
    p = p[p.pit_buy_cr >= 1]
    out += [("promoter_buying", p.assign(priority=p.pit_buy_cr), 20, None), ("bulk_sell_5d", bulk_sells(con, df), 5, 0.10)]
    return out


def early_price(con, tr):
    """Real 09:20 price over the 09:15 open for these trades' entry days (2022 on, stocks with minute candles)."""
    con.register("want", tr[["day", "sym_id"]].drop_duplicates())
    q = con.execute("""SELECT w.day, w.sym_id, max(CASE WHEN m.ts::TIME = TIME '09:20' THEN m.open END)
                              / max(CASE WHEN m.ts::TIME = TIME '09:15' THEN m.open END) AS r0920
                       FROM want w JOIN minute_bars m ON m.symbol = w.sym_id AND m.date = w.day
                       WHERE m.ts::TIME IN (TIME '09:15', TIME '09:20') GROUP BY 1, 2""").df()
    con.unregister("want")
    return q.assign(day=pd.to_datetime(q.day))


def main():
    con = db.connect(read_only=True)
    df = backtest.load()
    df["date"] = pd.to_datetime(df.date)
    df["avoid"] = df.avoid.astype(bool)
    n0 = len(df)
    df = df.merge(honest.universe(con), on=["date", "sym_id"])          # only stocks in that day's own top 500
    df["atr_abs"] = df.atr_pct * df.adj_close
    raw = con.execute("SELECT date, sym_id, close FROM eq_daily").df()
    df = df.merge(raw.assign(date=pd.to_datetime(raw.date)), on=["date", "sym_id"])
    px = honest.load_prices(con, df.sym_id.unique())
    print("dataset rows %d, in that day's top 500: %d, stocks %d" % (n0, len(df), len(px.syms)), flush=True)
    cols, pools, res, trades = ["date", "sym_id", "atr_abs"], {}, {}, []
    for name, sg, hold, stop in strategies(con, df, px):
        r = {"hold": hold, "stop": stop, "signals": len(sg)}
        for slip in SLIPS:
            if (hold, stop, slip) not in pools:
                pools[hold, stop, slip] = honest.pool_by_day(px, df[cols], hold, stop, slip)
            tr = honest.forward(px, sg[cols + ["priority"]].reset_index(drop=True), hold, stop, slip)
            key = "slip_%.2f" % (slip * 100)
            r[key] = {}
            for part, m in (("all", tr.date.dt.year > 0), ("2017-22", tr.date.dt.year < honest.TEST_FROM), ("2023-26", tr.date.dt.year >= honest.TEST_FROM)):
                x = tr[m & (tr.status == "done")]
                r[key][part] = honest.measure(x, pools[hold, stop, slip], N_TRIALS)
                if len(x):
                    a = df.date.min() if part != "2023-26" else pd.Timestamp("2023-01-01")
                    b = df.date.max() if part != "2017-22" else pd.Timestamp("2022-12-31")
                    r[key][part]["account"] = honest.on_capital(px, tr, max(a, x.date.min()), b)
        r["status"] = tr.status.value_counts().to_dict()
        res[name] = r
        done = tr[tr.status == "done"]
        trades.append(done.assign(id=name, day=px.dates[done.t + 1]))
        a, b = r["slip_0.10"]["all"], r["slip_0.10"].get("2023-26", {})
        print("%-30s n %5d net %+.3f nifty %+.3f rand %+.3f p %.3f t %5.2f | 23-26 n %4d net %+.3f t %5.2f" % (
            name[:30], a["trades"], a["net_pct"], a["nifty_pct"], a["random_pct"], a["random_p"], a["t"], b.get("trades", 0), b.get("net_pct") or 0, b.get("t") or 0), flush=True)
    tr = pd.concat(trades, ignore_index=True)
    tr = tr[tr.day >= "2022-01-03"].merge(early_price(con, tr[tr.day >= "2022-01-03"]), on=["day", "sym_id"], how="left")
    for name, g in tr.groupby("id"):
        h = g[g.r0920.notna()]
        res[name]["entry_0920"] = {"trades_since_2022": len(g), "with_minute_price": len(h), "net_at_open_pct": honest._pct(h.net.mean()),
                                   "net_at_0920_pct": honest._pct(((h.net + 1 + _fee()) / h.r0920 - 1 - _fee()).mean())}
    hurdle = skeptic.t_hurdle(N_TRIALS)
    doc = {"dataset": "%s to %s" % (df.date.min().date(), df.date.max().date()), "n_trials": N_TRIALS, "t_hurdle": hurdle, "rules": res}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    exp = {k: {f: res[k]["slip_0.10"]["all"][f] for f in ("day_net_pct", "day_sd_pct", "signal_days", "trades")}
           for k in scoreboard.RULE.values() if k in res}
    os.makedirs(os.path.dirname(EXPECTED), exist_ok=True)
    with open(EXPECTED, "w", encoding="utf-8") as fh:
        json.dump(exp, fh, indent=1)


def _fee():
    from swing import charges
    return charges.cnc_round_trip(honest.NOTIONAL, 0)


if __name__ == "__main__":
    model5() if "model5" in sys.argv else main()
