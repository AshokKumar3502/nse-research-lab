"""The 2-5 day swing ideas, exactly as fixed in research/prereg_swing_2_5.md.

  python -m research.swing_2_5 dev     2017-2022 only -> research/swing_2_5_dev.json (with the variants chosen)
  python -m research.swing_2_5 test    2023-2026 for the chosen variants, once -> research/swing_2_5_test.json
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

from lab import backtest, honest, skeptic
from warehouse import config, db

N_TRIALS = 356
DEV, TEST = [os.path.join(config.ROOT, "research", "swing_2_5_%s.json" % x) for x in ("dev", "test")]
HOLDS, SLIPS = (3, 5), (0.001, 0.0005)
COLS = ["date", "sym_id", "atr_abs", "priority"]


def volume_delivery(con):
    """Per stock and day: the breakout flag inputs, using only that day and earlier. Delivery follows a stock through renames."""
    return con.execute("""
        SELECT e.date, e.sym_id, e.adj_close > max(e.adj_high) OVER p10 AS above_hi10, count(*) OVER p20 AS n20,
               e.adj_volume / nullif(avg(e.adj_volume) OVER p20, 0) AS vol_mult,
               e.adj_high > e.adj_low AND e.adj_close >= e.adj_low + 0.75 * (e.adj_high - e.adj_low) AS top_quarter,
               d.deliv_pct > avg(d.deliv_pct) OVER p20 AS deliv_up
        FROM eq_daily e LEFT JOIN delivery d ON d.date = e.date AND d.symbol = e.symbol AND d.series = e.series
        WINDOW p10 AS (PARTITION BY e.sym_id ORDER BY e.date ROWS BETWEEN 10 PRECEDING AND 1 PRECEDING),
               p20 AS (PARTITION BY e.sym_id ORDER BY e.date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)""").df()


def breakout(x):
    ok = [x[c].fillna(False).astype(bool) for c in ("above_hi10", "top_quarter", "deliv_up")]
    return ok[0] & ok[1] & ok[2] & (x.n20 == 20) & (x.vol_mult >= 2) & (x.nifty_above_ma200 == 1)


def net_buys(rows, min_cr=5.0):
    """rows: {(day, symbol, client, +1/-1, Rs)}. Two-sided clients dropped; stocks with net buying of min_cr crore or more."""
    d = pd.DataFrame(sorted(rows), columns=["date", "symbol", "client", "side", "v"])
    d = d[d.groupby(["date", "symbol", "client"]).side.transform("nunique") == 1]
    s = (d.side * d.v).groupby([d.date, d.symbol]).sum().reset_index(name="net")
    return s[s.net >= min_cr * 1e7]


def deal_rows():
    rows = set()
    for f in glob.glob(os.path.join(config.DATA, "raw", "deals", "deals_*", "*.json")):
        with open(f, encoding="utf-8") as fh:
            rows |= {(x["date"], x["symbol"], x["client"].strip().upper(), 1 if x["side"].upper().startswith("B") else -1, x["value_inr"] or 0.0)
                     for x in json.load(fh)}
    return rows


def to_sym_id(con, s):
    """The stock behind an exchange symbol on that date."""
    m = con.execute("SELECT DISTINCT date, symbol, sym_id FROM eq_daily").df()
    return s.assign(date=pd.to_datetime(s.date)).merge(m.assign(date=pd.to_datetime(m.date)), on=["date", "symbol"])


def ban_list(con):
    out = []
    for f in glob.glob(os.path.join(config.DATA, "raw", "fo_ban", "*.csv")):
        day = pd.Timestamp(os.path.basename(f)[:8])
        with open(f, encoding="utf-8", errors="replace") as fh:
            out += [(day, ln.split(",")[1].strip()) for ln in fh if "," in ln and ln.split(",")[0].strip().isdigit()]
    s = to_sym_id(con, pd.DataFrame(out, columns=["date", "symbol"]))
    return set(zip(s.date, s.sym_id))


def results_days(con, px):
    """{stock: sorted session numbers of its results days}"""
    r = con.execute("""SELECT symbol, CASE WHEN announced_at::TIME >= TIME '15:30' THEN announced_at::DATE + 1 ELSE announced_at::DATE END d
                       FROM results_dates""").df()
    r["t"] = np.searchsorted(px.dates.values, pd.to_datetime(r.d).values)
    return {s: np.unique(g.to_numpy()) for s, g in r.groupby("symbol").t}


def skip(px, sig, hold, ban, results=None):
    """Rows to keep: not banned on the entry day and, when `results` is given, no results day from entry to exit."""
    T, keep = len(px.dates), []
    for r in sig.itertuples():
        t = px.di[r.date]
        ok = t + 1 >= T or (px.dates[t + 1], r.sym_id) not in ban
        if ok and results is not None and r.sym_id in results:
            a = results[r.sym_id]
            ok = np.searchsorted(a, t + 1) == np.searchsorted(a, t + hold, side="right")
        keep.append(ok)
    return sig[np.array(keep, bool)]


def load(con):
    df = backtest.load()
    df["date"] = pd.to_datetime(df.date)
    df = df.merge(honest.universe(con), on=["date", "sym_id"])
    df["atr_abs"] = df.atr_pct * df.adj_close
    v = volume_delivery(con)
    df = df.merge(v.assign(date=pd.to_datetime(v.date)), on=["date", "sym_id"], how="left")
    a = df[(df.days_since_result == 0) & (df.result_ret >= 0.04) & (df.result_turn_mult >= 2) & (df.result_close_loc >= 0.75) & (df.nifty_above_ma200 == 1)]
    deals = to_sym_id(con, net_buys(deal_rows())).drop_duplicates(["date", "sym_id"])
    ideas = {"A": a.assign(priority=a.result_turn_mult), "C": df[breakout(df)].assign(priority=lambda x: x.vol_mult),
             "D": df.merge(deals[["date", "sym_id"]], on=["date", "sym_id"]).assign(priority=lambda x: x.vol_mult.fillna(0))}
    return df, {k: x[COLS] for k, x in ideas.items()}


def run(px, df, ideas, variants, start, end, ban, results):
    """The gate numbers (account trades) and all signals for each variant, for signals in [start, end]."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    uni, out = df.loc[(df.date >= start) & (df.date <= end), ["date", "sym_id", "atr_abs"]], {}
    for name in variants:
        k, hold = name[0], int(name[1])
        sg = ideas[k]
        sg = sg[(sg.date >= start) & (sg.date <= end)]
        n0 = len(sg)
        sg = skip(px, sg, hold, ban, None if k == "A" else results).reset_index(drop=True)
        r = {"signals": n0, "after_skips": len(sg)}
        for stop in ("atr", None):
            for slip in SLIPS:
                pool = honest.pool_by_day(px, uni, hold, stop, slip)
                tr = honest.forward(px, sg, hold, stop, slip)
                taken, _ = honest.book(px, tr)
                r["%s_%.2f" % ("stop" if stop else "nostop", slip * 100)] = {
                    "account": honest.measure(taken, pool, N_TRIALS), "all_signals": honest.measure(tr, pool, N_TRIALS),
                    "years_pct": {str(y): honest._pct(g.mean()) for y, g in taken.groupby(taken.date.dt.year).net},
                    "capital": honest.on_capital(px, tr, max(start, sg.date.min()), end)}
        out[name] = r
        m = r["stop_0.10"]["account"]
        print("%s signals %d kept %d | account n %d net %+.3f nifty %+.3f rand %+.3f p %.3f t %.2f dsr %.3f years %d/%d wo5 %+.3f" % (
            name, n0, len(sg), m["trades"], m["net_pct"], m["nifty_pct"], m["random_pct"], m["random_p"], m["t"], m["dsr"], m["years_up"], m["years"], m["without_best5_pct"]), flush=True)
    return out


def choose(dev):
    m = {k: v["stop_0.10"]["account"] for k, v in dev.items()}
    return sorted((k for k in m if m[k]["net_pct"] > 0), key=lambda k: -m[k]["t"])[:2]


def gate(dev, test):
    """{check: passed} for one variant."""
    d, m = dev["stop_0.10"]["account"], test["stop_0.10"]["account"]
    return {"2017-22 t clears the hurdle": d["t"] >= skeptic.t_hurdle(N_TRIALS), "profitable": m["net_pct"] > 0,
            "beats NIFTY": m["net_pct"] > m["nifty_pct"], "beats random": m["net_pct"] > m["random_pct"] and m["random_p"] < 0.05, "t above 1.65": m["t"] > 1.65,
            "most years positive": m["years_up"] > m["years"] / 2, "without best 5%": m["without_best5_pct"] > 0, "200 trades": m["trades"] >= 200}


def main(phase):
    path = DEV if phase == "dev" else TEST
    if os.path.exists(path):
        raise SystemExit("%s exists: this period is run once" % path)
    dev = json.load(open(DEV, encoding="utf-8")) if phase == "test" else None
    if dev and not dev["chosen"]:
        raise SystemExit("no variant was chosen on 2017-2022")
    con = db.connect(read_only=True)
    df, ideas = load(con)
    px = honest.load_prices(con, df.sym_id.unique())
    ban, results = ban_list(con), results_days(con, px)
    if phase == "dev":
        r = run(px, df, ideas, ["%s%d" % (k, h) for k in "ACD" for h in HOLDS], "2017-01-01", "2022-12-31", ban, results)
        doc = {"n_trials": N_TRIALS, "hurdle": skeptic.t_hurdle(N_TRIALS), "variants": r, "chosen": choose(r)}
        print("chosen for 2023-2026:", doc["chosen"])
    else:
        r = run(px, df, ideas, dev["chosen"], "2023-01-01", df.date.max(), ban, results)
        doc = {"to": str(df.date.max().date()), "variants": r, "gate": {k: gate(dev["variants"][k], v) for k, v in r.items()}}
        for k, g in doc["gate"].items():
            print(k, "PASS" if all(g.values()) else "REJECTED, failed: " + ", ".join(c for c, ok in g.items() if not ok))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, default=lambda x: x.item())


if __name__ == "__main__":
    main(sys.argv[1])
