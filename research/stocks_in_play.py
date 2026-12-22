"""Stocks in Play: intraday MIS share picker by opening relative volume (research/prereg_stocks_in_play.md).

Stage 1 (`build`, cached per month in DATA/research/sip/): for every universe stock-day, the first 5-minute
candle, rvol, ATR, and a simulated trade for both sides x 3 stop types (A 0.1 ATR, B candle, C 0.5 ATR).
Stage 2 (`run`): pick sets (top-5 rvol, controls), sizing, cost-skip, daily limits, metrics.

Run: .venv/Scripts/python -m research.stocks_in_play build      (slow once, then cached)
     .venv/Scripts/python -m research.stocks_in_play dev         (2022-24, all 4 versions, choose one)
     .venv/Scripts/python -m research.stocks_in_play holdout X   (2025-26, chosen version X, run once)
"""
import glob
import json
import math
import os
import sys

import numpy as np
import pandas as pd

from intraday import charges
from lab.skeptic import t_hurdle
from warehouse import config, db

OUT = os.path.join(config.DATA, "research", "sip")
N_COLS = 350                      # 09:20 .. 15:09
ENTRY_COLS = 100                  # 09:20 .. 10:59
LAST_OK = 340                     # a bar at or after 15:00 must exist
STOPS = {"A": ("atr", 0.10), "B": ("candle", None), "C": ("atr", 0.50)}
VERSIONS = {"A": "A", "B": "B", "C": "C", "D": "C"}          # D = C stops + NIFTY filter
RISK, MAX_POS, MAX_TRADES, DAY_STOP, COST_CAP = 500.0, 100000.0, 5, -1500.0, 0.20
N_ALL = 349
DEV, HOLD = ("2022-01-01", "2024-12-31"), ("2025-01-01", "2026-12-31")
EULER = 0.5772156649


# ---------------------------------------------------------------- stage 1: per stock-day facts and trades
def bans():
    out = set()
    for f in glob.glob(os.path.join(config.DATA, "raw", "fo_ban", "*.csv")):
        d = pd.Timestamp(os.path.basename(f)[:8])
        for line in open(f, encoding="utf-8", errors="ignore").read().splitlines()[1:]:
            p = line.split(",")
            if len(p) >= 2 and p[1].strip():
                out.add((d, p[1].strip().upper()))
    return out


def day_facts(con):
    """(date, symbol) -> first candle, rvol (prior 14 sessions, >= 10 present), prev-session ATR %, in universe."""
    return con.execute("""
    WITH fc AS (
        SELECT date, symbol, first(open ORDER BY ts) AS fc_open, max(high) AS fc_high, min(low) AS fc_low,
               last(close ORDER BY ts) AS fc_close, sum(volume) AS v5, count(*) AS fc_bars,
               min(ts)::TIME AS first_t
        FROM minute_bars WHERE ts::TIME >= TIME '09:15' AND ts::TIME < TIME '09:20' GROUP BY date, symbol),
    rv AS (
        SELECT *, avg(v5) OVER w AS v5_avg, count(v5) OVER w AS v5_n FROM fc
        WINDOW w AS (PARTITION BY symbol ORDER BY date ROWS BETWEEN 14 PRECEDING AND 1 PRECEDING)),
    cal AS (SELECT date, lag(date) OVER (ORDER BY date) AS prev_date
            FROM (SELECT date FROM calendar UNION SELECT DISTINCT date FROM minute_bars)),
    tr AS (SELECT sym_id, date, adj_close,
                  greatest(adj_high, coalesce(lag(adj_close) OVER s, adj_high))
                - least(adj_low, coalesce(lag(adj_close) OVER s, adj_low)) AS true_range
           FROM eq_daily WINDOW s AS (PARTITION BY sym_id ORDER BY date)),
    atr AS (SELECT sym_id AS symbol, date,
                   avg(true_range) OVER (PARTITION BY sym_id ORDER BY date ROWS BETWEEN 13 PRECEDING AND CURRENT ROW)
                   / nullif(adj_close, 0) AS atr_pct FROM tr)
    SELECT rv.date, rv.symbol, fc_open, fc_high, fc_low, fc_close, fc_bars, v5, v5_avg, v5_n,
           v5 / nullif(v5_avg, 0) AS rvol, atr.atr_pct, first_t
    FROM rv JOIN cal USING (date)
    JOIN fo_universe fu ON fu.symbol = rv.symbol AND fu.date = cal.prev_date
    LEFT JOIN atr ON atr.symbol = rv.symbol AND atr.date = cal.prev_date
    WHERE rv.date >= DATE '2022-01-01'
    """).df().assign(date=lambda d: pd.to_datetime(d.date))


def simulate(O, H, L, C, trig, side, stop_level=None, stop_dist=None):
    """Vectorised trade per row. O/H/L/C: (n, N_COLS) bars from 09:20 (NaN = no bar). side +1 long / -1 short.
    Stop: a fixed level, or a distance from the fill. -> dict of arrays (entered, e, fill, stop, exit, x, stopped)."""
    n = len(trig)
    cols = np.arange(N_COLS)[None, :]
    with np.errstate(invalid="ignore"):
        hit = (H[:, :ENTRY_COLS] >= trig[:, None]) if side > 0 else (L[:, :ENTRY_COLS] <= trig[:, None])
    entered = hit.any(1)
    e = np.where(entered, hit.argmax(1), 0)
    r = np.arange(n)
    o_e = O[r, e]
    gap = (o_e > trig) if side > 0 else (o_e < trig)
    fill = np.where(gap, o_e, trig)
    stop = stop_level.astype(float) if stop_level is not None else fill - side * stop_dist
    with np.errstate(invalid="ignore"):
        touch = ((L <= stop[:, None]) if side > 0 else (H >= stop[:, None])) & (cols >= e[:, None])
    stopped = entered & touch.any(1)
    xs = np.where(stopped, touch.argmax(1), 0)
    o_x = O[r, xs]
    later = xs > e                                        # same bar as entry -> loss at the stop (rule 8)
    gap_px = np.minimum(o_x, stop) if side > 0 else np.maximum(o_x, stop)
    stop_px = np.where(later, gap_px, stop)
    valid = ~np.isnan(C)
    last = N_COLS - 1 - valid[:, ::-1].argmax(1)
    has_close = valid.any(1) & (last >= LAST_OK)
    close_px = C[r, last]
    exit_px = np.where(stopped, stop_px, close_px)
    x = np.where(stopped, xs, last)
    ok = entered & (stopped | has_close)
    return dict(entered=ok, e=e, fill=fill, stop=stop, exit=exit_px, x=x, stopped=stopped & ok)


def _matrices(con, keys, start, end):
    b = con.execute("""
        SELECT date, symbol, ts, open, high, low, close FROM minute_bars
        WHERE date BETWEEN ? AND ? AND ts::TIME >= TIME '09:20' AND ts::TIME < TIME '15:10'
    """, [start, end]).df()
    b["date"] = pd.to_datetime(b.date)
    t = pd.to_datetime(b.ts)
    b["col"] = (t.dt.hour * 60 + t.dt.minute) - (9 * 60 + 20)
    b = b.merge(keys[["date", "symbol"]].reset_index(), on=["date", "symbol"])
    M = {k: np.full((len(keys), N_COLS), np.nan) for k in "OHLC"}
    for k, c in zip("OHLC", ["open", "high", "low", "close"]):
        M[k][b["index"].values, b.col.values] = b[c].values
    return M


def build_month(con, facts, month):
    f = facts[(facts.date.dt.to_period("M") == month)].reset_index(drop=True)
    if f.empty:
        return None
    s, e = str(month.start_time.date()), str(month.end_time.date())
    M = _matrices(con, f, s, e)
    out = [f]
    for side, sname in ((1, "L"), (-1, "S")):
        trig = (f.fc_high if side > 0 else f.fc_low).values.astype(float)
        for st, (kind, k) in STOPS.items():
            if kind == "atr":
                res = simulate(M["O"], M["H"], M["L"], M["C"], trig, side, stop_dist=k * f.atr_pct.values * trig)
            else:
                lvl = (f.fc_low if side > 0 else f.fc_high).values
                res = simulate(M["O"], M["H"], M["L"], M["C"], trig, side, stop_level=lvl)
            out.append(pd.DataFrame({"%s_%s%s" % (k2, sname, st): v for k2, v in res.items()}))
    n = con.execute("""
        SELECT date, (hour(ts) * 60 + minute(ts)) - 560 AS col, close, open FROM minute_bars
        WHERE symbol = 'NIFTY 50' AND date BETWEEN ? AND ? AND ts::TIME < TIME '11:00'""", [s, e]).df()
    n["date"] = pd.to_datetime(n.date)
    return pd.concat(out, axis=1), n


def build():
    os.makedirs(OUT, exist_ok=True)
    con = db.connect(read_only=True)
    facts = day_facts(con)
    for m in sorted(facts.date.dt.to_period("M").unique()):
        p = os.path.join(OUT, "%s.parquet" % m)
        if os.path.exists(p):
            continue
        r = build_month(con, facts, m)
        if r is None:
            continue
        r[0].to_parquet(p)
        r[1].to_parquet(os.path.join(OUT, "nifty_%s.parquet" % m))
        print(m, len(r[0]), flush=True)


# ---------------------------------------------------------------- stage 2: picks, sizing, limits, metrics
def load(start, end):
    fs = [f for f in sorted(glob.glob(os.path.join(OUT, "20*.parquet")))]
    d = pd.concat([pd.read_parquet(f) for f in fs])
    d = d[(d.date >= start) & (d.date <= end)]
    ban = bans()
    d = d[[(a, b) not in ban for a, b in zip(d.date, d.symbol)]]
    d = d[(d.fc_bars >= 4) & (d.first_t == pd.Timestamp("09:15").time()) & (d.v5_n >= 10) & d.rvol.notna()]
    n = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(os.path.join(OUT, "nifty_*.parquet")))])
    n = n[(n.date >= start) & (n.date <= end)]
    nopen = n[n.col == -5].set_index("date").open
    nret = n.assign(r=n.close / n.date.map(nopen) - 1).pivot_table(index="date", columns="col", values="r")
    return d.reset_index(drop=True), nret


def results_days(con):
    r = con.execute("SELECT symbol, announced_at FROM results_dates WHERE announced_at >= '2021-12-01'").df()
    cal = pd.Series(sorted(pd.to_datetime([x[0] for x in con.execute("SELECT DISTINCT date FROM minute_bars").fetchall()])))
    t = pd.to_datetime(r.announced_at)
    cut = t.dt.normalize() + np.where(t.dt.time <= pd.Timestamp("15:30").time(), pd.Timedelta(0), pd.Timedelta(days=1))
    i = np.searchsorted(cal.values, cut.values.astype("datetime64[ns]"))
    ok = i < len(cal)
    return set(zip(cal.values[i[ok]], r.symbol[ok]))


def trades(d, picks, version, slip, nret, side_override=None):
    """picks: index into d (rows chosen to watch). side from candle unless side_override (+1/-1 array)."""
    p = d.loc[picks].copy()
    side = np.sign(p.fc_close - p.fc_open).values if side_override is None else side_override
    p["side"] = side
    p = p[p.side != 0]
    st = VERSIONS[version]
    cols = ["entered", "e", "fill", "stop", "exit", "x", "stopped"]
    for c in cols:
        p[c] = np.where(p.side > 0, p["%s_L%s" % (c, st)], p["%s_S%s" % (c, st)])
    p = p[p.entered.astype(bool) & p.fill.notna() & p.exit.notna()]
    if version == "D":
        prior = p.e.astype(int) - 1                       # NIFTY close of the minute before entry
        nr = [nret.at[dt, c] if (dt in nret.index and c in nret.columns) else np.nan for dt, c in zip(p.date, prior)]
        p = p[np.sign(np.array(nr, dtype=float)) == p.side.values]
    dist = (p.fill - p.stop).abs()
    p["qty"] = np.floor(np.minimum(RISK / dist, MAX_POS / p.fill)).fillna(0)
    p = p[(p.qty >= 1) & (dist > 0)]
    dist = (p.fill - p.stop).abs()
    p["notional"] = p.qty * p.fill
    p["cost_frac"] = [charges.round_trip(nv, slip) for nv in p.notional]
    p["cost_rs"] = p.cost_frac * p.notional
    skip = p.cost_frac * p.fill > COST_CAP * dist
    n_skip = int(skip.sum())
    p = p[~skip]
    p["gross"] = p.side * (p.exit - p.fill) * p.qty
    p["net"] = p.gross - p.cost_rs
    p = p.sort_values(["date", "e"])
    keep = []
    for _, g in p.groupby("date", sort=False):              # daily limits: 5 trades, stop at -1,500 closed P&L
        taken = []
        for i, row in g.iterrows():
            closed = sum(g.at[j, "net"] for j in taken if g.at[j, "x"] < row.e)
            if len(taken) >= MAX_TRADES or closed <= DAY_STOP:
                continue
            taken.append(i)
        keep += taken
    return p.loc[keep], n_skip


def pick_top(d, k=5):
    g = d[d.rvol >= 2].sort_values(["date", "rvol"], ascending=[True, False])
    return g.groupby("date").head(k).index


def pick_low(d, k=5):
    return d.sort_values(["date", "rvol"]).groupby("date").head(k).index


def pick_random(d, seed, k=5):
    return d.groupby("date", group_keys=False).apply(lambda g: g.sample(min(k, len(g)), random_state=seed)).index


def dsr(s, n):
    s = pd.Series(s).dropna()
    T = len(s)
    if T < 10 or s.std(ddof=1) == 0:
        return float("nan")
    from scipy.stats import norm
    sr = s.mean() / s.std(ddof=1)
    sr0 = math.sqrt(1.0 / (T - 1)) * ((1 - EULER) * norm.ppf(1 - 1.0 / n) + EULER * norm.ppf(1 - 1.0 / (n * math.e)))
    den = math.sqrt(max(1e-12, 1 - s.skew() * sr + (s.kurt() + 2) / 4.0 * sr * sr))
    return float(norm.cdf((sr - sr0) * math.sqrt(T - 1) / den))


def tstat(s):
    s = pd.Series(s).dropna()
    return float(s.mean() / (s.std(ddof=1) / math.sqrt(len(s)))) if len(s) > 2 and s.std(ddof=1) > 0 else float("nan")


def metrics(t, n_skip, sessions):
    daily = t.groupby("date").net.sum()
    w, l = t.net[t.net > 0], t.net[t.net <= 0]
    eq = daily.cumsum()
    return dict(trades=len(t), days=len(daily), skipped_cost=n_skip, win_pct=round(100 * len(w) / max(1, len(t)), 1),
                avg_win=round(w.mean(), 0) if len(w) else 0, avg_loss=round(l.mean(), 0) if len(l) else 0,
                net_pct=round(100 * (t.net / t.notional).mean(), 3) if len(t) else float("nan"),
                total_rs=round(t.net.sum(), 0), per_session_rs=round(t.net.sum() / sessions, 1),
                pf=round(w.sum() / -l.sum(), 2) if len(l) and l.sum() < 0 else float("nan"),
                max_dd=round((eq - eq.cummax()).min(), 0) if len(eq) else 0,
                t=round(tstat(daily), 2), dsr_all=round(dsr(daily, N_ALL), 3), dsr_4=round(dsr(daily, 4), 3))


def model_0930(start, end):
    o = pd.read_parquet(os.path.join(config.DATA, "models", "intraday", "oos-0930.parquet"))
    o = o[(o.date >= start) & (o.date <= end)]
    top = o.sort_values(["date", "pred"], ascending=[True, False]).groupby("date").head(5)
    net = top.ret_long_stop - charges.round_trip()
    return dict(trades=len(top), net_pct=round(100 * net.mean(), 3), t_day=round(tstat(net.groupby(top.date).mean()), 2),
                from_=str(top.date.min().date()) if len(top) else None)


def evaluate(period, versions, slips=(0.0005, 0.001), controls=True, seeds=20):
    d, nret = load(*period)
    sessions = d.date.nunique()
    top = pick_top(d)
    res = {"period": period, "sessions": sessions, "stock_days": len(d), "versions": {}}
    for v in versions:
        for s in slips:
            t, k = trades(d, top, v, s, nret)
            key = "%s@%.2f%%" % (v, s * 100)
            res["versions"][key] = metrics(t, k, sessions)
            if s == slips[0]:
                t.to_parquet(os.path.join(OUT, "trades_%s_%s.parquet" % (v, period[0][:4])))
            print(key, json.dumps(res["versions"][key]), flush=True)
        if controls:
            s = slips[0]
            ctl = {}
            low, k = trades(d, pick_low(d), v, s, nret)
            ctl["lowest_rvol"] = metrics(low, k, sessions)
            rnd, rsd = [], []
            for seed in range(1, seeds + 1):
                rnd.append(metrics(*trades(d, pick_random(d, seed), v, s, nret), sessions))
                sides = np.random.RandomState(seed).choice([-1, 1], size=len(top))
                rsd.append(metrics(*trades(d, top, v, s, nret, side_override=sides), sessions))
            for name, lst in (("random_5", rnd), ("random_side", rsd)):
                ctl[name] = {kk: round(float(np.nanmean([m[kk] for m in lst])), 3) for kk in
                             ("trades", "win_pct", "net_pct", "per_session_rs", "total_rs", "pf", "t")}
            res["versions"]["%s@%.2f%%" % (v, s * 100)]["controls"] = ctl
            print(v, "controls", json.dumps(ctl), flush=True)
    res["model_0930"] = model_0930(*period)
    return res


def choose(dev):
    ok = {k[0]: m for k, m in dev["versions"].items() if k.endswith("@0.05%") and m["trades"] >= 200}
    return max(ok, key=lambda v: ok[v]["t"]) if ok else None


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "build":
        build()
    elif cmd == "dev1":                                  # one version (run the 4 in parallel), then "dev"
        json.dump(evaluate(DEV, [sys.argv[2]]), open(os.path.join(OUT, "dev_%s.json" % sys.argv[2]), "w"),
                  indent=1, default=str)
    elif cmd == "dev":
        parts = [json.load(open(os.path.join(OUT, "dev_%s.json" % v))) for v in VERSIONS]
        r = dict(parts[0], versions={k: m for p in parts for k, m in p["versions"].items()})
        r["chosen"] = choose(r)
        r["hurdle_all"], r["hurdle_4"] = t_hurdle(N_ALL), t_hurdle(4)
        json.dump(r, open(os.path.join(OUT, "dev.json"), "w"), indent=1, default=str)
        print("CHOSEN", r["chosen"])
    elif cmd == "holdout":
        v = sys.argv[2]
        r = evaluate(HOLD, [v])
        json.dump(r, open(os.path.join(OUT, "holdout_%s.json" % v), "w"), indent=1, default=str)
    elif cmd == "holdout_info":                          # other versions on 2025-26, information only, after the choice
        r = evaluate(HOLD, [x for x in VERSIONS if x != sys.argv[2]], controls=False)
        json.dump(r, open(os.path.join(OUT, "holdout_info.json"), "w"), indent=1, default=str)
