"""Does trading WITH institutions improve the 9:45 breakout? Real share prices, all F&O stocks, no option model.

  python -m research.institution                    # 2022 -> today, writes data/research/institution.md + .csv
  python -m research.institution --start 2025-01-01 # a shorter run

Event   the first 1-minute close outside the 9:15-9:44 range, 9:45-12:59, in every stock that had futures the
        session before. Buy/short the share at the NEXT minute's open.
Exit    the other side of the range (at the open if a bar gaps through), else the last close before 15:15.
Cost    0.10% a round trip on the share (--cost). Option spread and time decay come on top, so a filter that fails
        here cannot work on options; one that passes here still has to be proven on real option prices.

Six inputs, each +1 with the trade, -1 against it, 0 neutral / unknown:
  oi        previous day: price up + OI up = +1 (fresh longs), price down + OI up = -1 (fresh shorts), OI down = 0.
            OI is summed over ALL expiries, so the monthly rollover does not look like unwinding.
  delivery  previous day: delivery % more than 1 sd above its own 20-day mean, signed by that day's return
  fii_idx   previous day's change in FII net index futures (market-wide)
  fii_stk   previous day's change in FII net stock futures (market-wide, NOT about this one stock)
  nifty     NIFTY since its 9:15 open, up to the signal minute; within 0.1% = 0
  crowd     stocks that broke out in EARLIER minutes today (5 or more): 75%+ on this side = +1, 25% or less = -1
score = the plain sum. No weights are fitted. Thresholds were fixed before this was ever run on the warehouse.

These are footprints, not proof of who traded. Paper research, not investment advice."""
import argparse
import datetime as dt
import math
import os

import numpy as np
import pandas as pd

from warehouse import config

INPUTS = ["oi", "delivery", "fii_idx", "fii_stk", "nifty", "crowd"]
TRAIN_END = pd.Timestamp("2025-01-01")
HURDLE = 2.69            # two-sided 5% shared by 7 tests (6 inputs + the score)
MIN_CROWD = 5

EVENTS = """
WITH b AS (SELECT date, symbol, ts, open, high, low, close, volume, ts::TIME AS tm FROM {bars}
           WHERE date >= DATE '{a}' AND date < DATE '{z}' AND ts::TIME >= TIME '09:15' AND ts::TIME < TIME '15:15'),
r AS (SELECT date, symbol, max(high) AS hi, min(low) AS lo, count(*) AS n FROM b WHERE tm < TIME '09:45' GROUP BY ALL),
s AS (SELECT b.date, b.symbol, min(b.ts) AS sig, any_value(r.hi) AS hi, any_value(r.lo) AS lo,
             arg_min(CASE WHEN b.close > r.hi THEN 1 ELSE -1 END, b.ts) AS side
      FROM b JOIN r USING (date, symbol)
      WHERE r.n >= 25 AND r.hi > r.lo AND b.tm >= TIME '09:45' AND b.tm < TIME '13:00' AND (b.close > r.hi OR b.close < r.lo)
      GROUP BY ALL),
p AS (SELECT s.*, b.ts, b.open, b.high, b.low, b.close,
             (s.side = 1 AND b.low <= s.lo) OR (s.side = -1 AND b.high >= s.hi) AS hit
      FROM s JOIN b ON b.date = s.date AND b.symbol = s.symbol AND b.ts > s.sig)
SELECT date, symbol, any_value(sig) AS sig, any_value(side) AS side, any_value(hi) AS hi, any_value(lo) AS lo,
       arg_min(open, ts) AS entry, min(ts) AS entry_ts, arg_max(close, ts) AS last_close,
       min(ts) FILTER (WHERE hit) AS stop_ts, arg_min(open, ts) FILTER (WHERE hit) AS stop_open
FROM p GROUP BY date, symbol
"""

DAILY = """
WITH e AS (SELECT date, sym_id, symbol, adj_close / lag(adj_close) OVER (PARTITION BY sym_id ORDER BY date) - 1 AS ret,
                  adj_factor / lag(adj_factor) OVER (PARTITION BY sym_id ORDER BY date) AS split FROM eq_daily),
o0 AS (SELECT u.date, u.symbol, sum(f.oi) AS oi FROM fo_universe u
       JOIN fo_futures f ON f.date = u.date AND f.symbol = u.fo_symbol AND f.instrument = 'FUTSTK' GROUP BY ALL),
o AS (SELECT date, symbol, oi / nullif(lag(oi) OVER (PARTITION BY symbol ORDER BY date), 0) - 1 AS oi_chg FROM o0),
d AS (SELECT date, symbol, (deliv_pct - avg(deliv_pct) OVER w) / nullif(stddev_samp(deliv_pct) OVER w, 0) AS dz
      FROM delivery WHERE series = 'EQ'
      WINDOW w AS (PARTITION BY symbol ORDER BY date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING))
SELECT e.date AS prev_date, e.sym_id AS symbol, e.ret, d.dz,
       CASE WHEN abs(coalesce(e.split, 1) - 1) > 0.001 THEN NULL ELSE o.oi_chg END AS oi_chg
FROM o JOIN e ON e.date = o.date AND e.sym_id = o.symbol
LEFT JOIN d ON d.date = e.date AND d.symbol = e.symbol
"""

FII = """
SELECT date AS prev_date,
       (fut_idx_long - fut_idx_short) - lag(fut_idx_long - fut_idx_short) OVER (ORDER BY date) AS fii_idx_chg,
       (fut_stk_long - fut_stk_short) - lag(fut_stk_long - fut_stk_short) OVER (ORDER BY date) AS fii_stk_chg
FROM participant_oi WHERE participant = 'FII'
"""


def months(start, end):
    a = dt.date(start.year, start.month, 1)
    while a <= end:
        z = (a + dt.timedelta(days=32)).replace(day=1)
        yield max(a, start), min(z, end + dt.timedelta(days=1))
        a = z


def crowd(ev):
    """Share of the day's strictly EARLIER breakouts on the same side -> +1 / -1 / 0 (a same-minute breakout is not known yet)."""
    out = np.zeros(len(ev))
    for _, g in ev.groupby("date"):
        g = g.sort_values("sig")
        t, up = g["sig"].to_numpy(), np.concatenate([[0], np.cumsum(g["side"].to_numpy() == 1)])
        n = np.searchsorted(t, t, side="left")
        same = np.where(g["side"].to_numpy() == 1, up[n], n - up[n]) / np.maximum(n, 1)
        out[ev.index.get_indexer(g.index)] = np.where(n < MIN_CROWD, 0, np.where(same >= .75, 1, np.where(same <= .25, -1, 0)))
    return out


def load(con, start, end, bars="minute_bars", log=print):
    parts = []
    for a, z in months(start, end):
        x = con.execute(EVENTS.format(bars=bars, a=a, z=z)).df()
        n = con.execute("""SELECT ts AS sig, close / first_value(open) OVER (PARTITION BY date ORDER BY ts) - 1 AS nifty_move
                           FROM %s WHERE symbol = 'NIFTY 50' AND date >= DATE '%s' AND date < DATE '%s'
                           AND ts::TIME >= TIME '09:15'""" % (bars, a, z)).df()
        parts.append(x.merge(n, on="sig", how="left"))
        log("  %s: %d breakouts" % (str(a)[:7], len(x)))
    ev = pd.concat(parts, ignore_index=True)
    ev["date"] = pd.to_datetime(ev["date"])
    cal = con.execute("SELECT date, lag(date) OVER (ORDER BY date) AS prev_date FROM calendar").df()
    uni = con.execute("SELECT DISTINCT date AS prev_date, symbol FROM fo_universe").df()
    day, fii = con.execute(DAILY).df(), con.execute(FII).df()
    for d in (cal, uni, day, fii):
        for c in ("date", "prev_date"):
            if c in d:
                d[c] = pd.to_datetime(d[c])
    ev = ev.merge(cal, on="date").merge(uni, on=["prev_date", "symbol"])          # futures existed the session before
    ev = ev.merge(day, on=["prev_date", "symbol"], how="left").merge(fii, on="prev_date", how="left")
    return ev.sort_values(["date", "sig", "symbol"]).reset_index(drop=True)


def score(ev, cost):
    s = ev["side"].to_numpy(float)
    sg = lambda c: np.sign(ev[c].fillna(0).to_numpy(float))      # noqa: E731
    ev["oi"] = s * np.where(ev["oi_chg"].fillna(0) > 0, sg("ret"), 0)
    ev["delivery"] = s * np.where(ev["dz"].fillna(0) > 1, sg("ret"), 0)
    ev["fii_idx"], ev["fii_stk"] = s * sg("fii_idx_chg"), s * sg("fii_stk_chg")
    ev["nifty"] = s * np.where(ev["nifty_move"].abs().fillna(0) > .001, sg("nifty_move"), 0)
    ev["crowd"] = crowd(ev)
    ev["score"] = ev[INPUTS].sum(axis=1)
    edge = np.where(s > 0, ev["lo"], ev["hi"])
    stop = np.where(s > 0, np.minimum(edge, ev["stop_open"]), np.maximum(edge, ev["stop_open"]))
    out = np.where(ev["stop_ts"].notna(), stop, ev["last_close"])
    ev["gross"] = 100 * s * (out / ev["entry"] - 1)
    ev["net"] = ev["gross"] - 100 * cost
    return ev


def mean_t(x, d):
    """Mean and its standard error with trades of one day treated as one bet (they move together)."""
    if len(x) < 30:
        return math.nan, math.nan
    m = x.mean()
    return m, math.sqrt(((x - m).groupby(d).sum() ** 2).sum()) / len(x)


def compare(ev, col, hi=1, lo=-1):
    """Trades WITH (col >= hi) against trades AGAINST (col <= lo): dict of means, counts and the t of the gap."""
    w, a = ev[ev[col] >= hi], ev[ev[col] <= lo]
    # one regression on both groups keeps the same-day correlation between them
    both = pd.concat([w.assign(g=1.0), a.assign(g=0.0)])
    if len(w) < 30 or len(a) < 30:
        return dict(n_with=len(w), n_against=len(a), with_=math.nan, against=math.nan, gap=math.nan, t=math.nan)
    mw, ma = w["net"].mean(), a["net"].mean()
    infl = np.where(both["g"] == 1, (both["net"] - mw) / len(w), -(both["net"] - ma) / len(a))
    se = math.sqrt((pd.Series(infl).groupby(both["date"].to_numpy()).sum() ** 2).sum())
    return dict(n_with=len(w), n_against=len(a), with_=mw, against=ma, gap=mw - ma, t=(mw - ma) / se if se else math.nan)


def verdict(tr, te, te_mean, te_t):
    if not (tr["t"] > HURDLE and te["gap"] > 0 and te["t"] > 1.65):
        return "NO EDGE SHOWN"
    return "PASS: try on real option prices" if te_mean > 0 and te_t > 1.65 else "FILTER ONLY: cuts losers, not profitable alone"


def report(ev, cost):
    tr, te = ev[ev["date"] < TRAIN_END], ev[ev["date"] >= TRAIN_END]
    L = ["# Does trading WITH institutions improve the 9:45 breakout?", "",
         "%s to %s, %s breakouts in %d F&O stocks. Real 1-minute share prices, %.2f%% round-trip cost. Net % a trade; t counts each day once."
         .replace("Net %", "Net %%") % (ev["date"].min().date(), ev["date"].max().date(), format(len(ev), ","), ev["symbol"].nunique(), 100 * cost), "",
         "| period | trades | win % | net % | t |", "|---|---|---|---|---|"]
    for nm, x in (("2022-24", tr), ("2025 on", te)):
        m, se = mean_t(x["net"], x["date"])
        L.append("| all, %s | %d | %.1f | %+.3f | %.2f |" % (nm, len(x), 100 * (x["net"] > 0).mean() if len(x) else 0, m, m / se if se else math.nan))
    L += ["", "With minus against (hurdle: t above %.2f in 2022-24, then above 1.65 in 2025 on)" % HURDLE, "",
          "| input | 22-24 with | against | gap | t | 25 on with | against | gap | t | verdict |", "|---|---|---|---|---|---|---|---|---|---|"]
    rows = []
    for c in INPUTS + ["score"]:
        k = (2, -2) if c == "score" else (1, -1)
        a, b = compare(tr, c, *k), compare(te, c, *k)
        w = te[te[c] >= k[0]]
        m, se = mean_t(w["net"], w["date"])
        v = verdict(a, b, m, m / se if se else math.nan)
        rows.append(dict(input=c, verdict=v, **{"train_" + q: z for q, z in a.items()}, **{"test_" + q: z for q, z in b.items()}))
        L.append("| %s | %+.3f (%d) | %+.3f (%d) | %+.3f | %.2f | %+.3f (%d) | %+.3f (%d) | %+.3f | %.2f | %s |" % (
            c + (" 2+ / -2-" if c == "score" else ""), a["with_"], a["n_with"], a["against"], a["n_against"], a["gap"], a["t"],
            b["with_"], b["n_with"], b["against"], b["n_against"], b["gap"], b["t"], v))
    L += ["", "Score by year, net % a trade (trades)", "", "| year | with (2+) | middle | against (-2-) |", "|---|---|---|---|"]
    for y, g in ev.groupby(ev["date"].dt.year):
        f = lambda q: "%+.3f (%d)" % (q["net"].mean(), len(q)) if len(q) else "-"      # noqa: E731
        L.append("| %d | %s | %s | %s |" % (y, f(g[g.score >= 2]), f(g[(g.score > -2) & (g.score < 2)]), f(g[g.score <= -2])))
    L += ["", "The 2025-on period has been looked at by earlier studies in this lab, so a PASS still needs forward paper trades."]
    return "\n".join(L), pd.DataFrame(rows)


def main():
    from warehouse import db
    p = argparse.ArgumentParser()
    p.add_argument("--start", default="2022-01-03")
    p.add_argument("--end", default=str(config.today_ist()))
    p.add_argument("--cost", type=float, default=0.001)
    a = p.parse_args()
    con = db.connect(read_only=True)
    ev = score(load(con, dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end)), a.cost)
    text, rows = report(ev, a.cost)
    out = os.path.join(config.DATA, "research")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "institution.md"), "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    rows.to_csv(os.path.join(out, "institution.csv"), index=False)
    ev.to_parquet(os.path.join(out, "institution-trades.parquet"), index=False)
    print(text)


if __name__ == "__main__":
    main()
