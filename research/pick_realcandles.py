"""Phase 2 candidate C: does the 5-min check / T3 +30% help or hurt on REAL option prices?

PRICE TYPE: REAL PRICE (Upstox 1-minute candles of the actual listed option) for every trade; the same trades are also
re-priced with the MODEL (Black-Scholes, IV from the same contract's previous-day last real close) in separate model_*
columns, only to measure how much the model distorts each exit rule. Never pool the two.

Coverage limit: Upstox serves listed contracts only. The Dec-2026 stock series (expiry 29 Dec) is the only one usable;
it trades thinly before the Nov expiry, so the window is 16 Nov - 21 Dec 2026. Rows before 25 Nov use the NEXT-month
contract (labelled series='next'); from 25 Nov it is the near-month contract the live rule uses (series='near').
Instruments: the 8 pick stocks (indexes are never the pick).

Signal, filters, pick and exits reuse research/pick_replay.py (verified 55/55 against live decisions).
Control: the opposite option (ITM-2 of the other side) entered at the same minute under the same rules (coin flip).

Run: .venv/Scripts/python -m research.pick_realcandles     (writes DATA/research/realcandles.parquet)
"""
import datetime as dt
import glob
import json
import os

import numpy as np
import pandas as pd

from optionlab.nifty_orb import charges, NIFTY_WARN, VOL2_RVOL, PICK_FLOW, VOL2_SET
from research.pick_replay import OUT, RANGE_N, SLIP_SIDE, YEAR, signal, flow_of, simulate, bs, solve_iv
from warehouse import db
from warehouse.loaders import minute

START, END, NEAR_FROM, EXPIRY = dt.date(2026, 11, 16), dt.date(2026, 12, 21), dt.date(2026, 11, 25), "2026-12-29"
CFGS = {"live": dict(t3=True, early=True, stop="own"), "no_early": dict(t3=True, early=False, stop="own"),
        "no_t3": dict(t3=False, early=True, stop="own"), "hold": dict(t3=False, early=False, stop="own")}
STOCKS = sorted(VOL2_SET)
CACHE = os.path.join(OUT, "rc_opt.parquet")


def contracts(s):
    f = sorted(glob.glob(os.path.join("data", "options", "%s-contracts-*.json" % s.lower())))[-1]
    return [x for x in json.load(open(f, encoding="utf-8")) if x["expiry"] == EXPIRY]


def underlying():
    """Warehouse bars (to 18 Nov) + the Upstox parity bars (Nov-Dec); the later source wins on overlap."""
    con = db.connect(read_only=True)
    w = con.execute("""SELECT symbol inst, date, ts, open o, high h, low l, close c, volume v FROM minute_bars
                       WHERE source='upstox' AND symbol IN (%s) AND date >= '2026-07-01'"""
                    % ",".join("'%s'" % s for s in STOCKS + ["NIFTY 50"])).df()
    w["inst"] = w.inst.replace({"NIFTY 50": "NIFTY"})
    p = pd.read_parquet(os.path.join(OUT, "parity_bars.parquet"))
    p = p[p.inst.isin(STOCKS + ["NIFTY"])]
    w["date"] = pd.to_datetime(w.date).dt.date
    p["date"] = pd.to_datetime(p.date).dt.date
    w = w[~w.set_index(["inst", "date"]).index.isin(p.set_index(["inst", "date"]).index)]
    B = pd.concat([w, p], ignore_index=True)
    B["ts"] = pd.to_datetime(B.ts)
    B["m"] = (B.ts.dt.hour - 9) * 60 + B.ts.dt.minute - 15
    B = B[(B.m >= 0) & (B.m <= 374)].sort_values(["inst", "ts"]).drop_duplicates(["inst", "ts"])
    return {k: (g.m.values, g.o.values, g.h.values, g.l.values, g.c.values, g.v.values.astype(float))
            for k, g in B.groupby(["inst", "date"])}


_cache = pd.read_parquet(CACHE) if os.path.exists(CACHE) else pd.DataFrame(columns=["key", "date", "ts", "o", "h", "l", "c", "v"])
_new = []


def opt_bars(key, a, b):
    """Real 1-min candles of one contract for dates a..b (cached)."""
    got = _cache[(_cache.key == key) & (_cache.date >= a) & (_cache.date <= b)]
    if (got.date == b).any():
        return got
    r = minute.fetch_upstox(key, a, b)
    df = pd.DataFrame([(key, x[0], x[1], *[float(y or 0) for y in x[2:7]]) for x in r],
                      columns=["key", "date", "ts", "o", "h", "l", "c", "v"])
    _new.append(df)
    return df


def on_grid(ob, m):
    """Option bars of one day on the underlying's minute grid; untraded minutes carry the last close (flagged)."""
    ob = ob.assign(m=(pd.to_datetime(ob.ts).dt.hour - 9) * 60 + pd.to_datetime(ob.ts).dt.minute - 15)
    ob = ob[(ob.m >= 0) & (ob.m <= 374)].drop_duplicates("m").set_index("m").sort_index()
    g = ob.reindex(m)
    traded = g.c.notna().values
    g["c"] = g.c.ffill()
    for col in ("o", "h", "l"):
        g[col] = g[col].fillna(g.c)
    return g.o.values, g.h.values, g.l.values, g.c.values, traded


def trade(s, d, prev, m, h, l, sg, ei, side, ks, S_prev, ctl=False):
    """Simulate the ITM-2 option of `side` from entry bar ei; REAL and MODEL nets for each exit config."""
    call = side == "CE"
    lst = sorted(x["strike"] for x in ks if x["type"] == side)
    S0 = sg["S0"]
    a = min(range(len(lst)), key=lambda i: abs(lst[i] - S0))
    i2 = a - 2 if call else a + 2
    if not 0 <= i2 < len(lst):
        return None
    K = lst[i2]
    c = next(x for x in ks if x["type"] == side and x["strike"] == K)
    ob = opt_bars(c["key"], prev, d)
    today = ob[ob.date == d]
    if len(today) < 30:
        return None
    oo, oh, ol, oc, traded = on_grid(today, m)
    # entry: open of the first TRADED option minute within 2 minutes of the signal entry minute
    e = next((k for k in range(ei, min(ei + 3, len(m))) if traded[k]), None)
    if e is None:
        return None
    pre = (m < RANGE_N) & traded
    own_low = float(ol[pre].min()) if pre.any() else None
    if ctl and (own_low is None or own_low >= oo[e]):
        # shortcut: the opposite option's own low sits above entry after the breakout and its range fallback is already
        # crossed; give the control a 30% stop (about the median own-low distance) instead
        own_low = oo[e] * 0.7
    lot = int(c["lot"])
    r = dict(strike=K, key=c["key"], lot=lot, entry=oo[e], entry_min=int(m[e]), traded_share=round(traded[m >= m[e]].mean(), 2),
             stop_dist_pct=(1 - own_low / oo[e]) * 100 if own_low and own_low < oo[e] else np.nan)
    paths = {"real": (oo, oh, ol, oc, own_low)}
    # MODEL on the same trade: IV from this contract's previous-day last real close
    y = ob[ob.date == prev].sort_values("ts")
    if len(y) and S_prev:
        t_exp = pd.Timestamp(EXPIRY) + pd.Timedelta(hours=15, minutes=30)
        t_prev = pd.Timestamp(prev) + pd.Timedelta(hours=15, minutes=30)
        iv = solve_iv(float(y.c.iloc[-1]), S_prev, K, (t_exp - t_prev).total_seconds() / YEAR, call)
        if iv:
            Tm = ((t_exp - pd.Timestamp(d)).total_seconds() - (9 * 60 + 15 + m) * 60.0) / YEAR
            o_, c_ = sg["o"], sg["c"]
            mo, mc = bs(o_, K, Tm, iv, call), bs(c_, K, Tm, iv, call)
            mh, ml = bs(h if call else l, K, Tm, iv, call), bs(l if call else h, K, Tm, iv, call)
            mlow = float(ml[m < RANGE_N].min())
            paths["model"] = (mo, mh, ml, mc, mo[e] * 0.7 if ctl and mlow >= mo[e] else mlow)
            r["model_iv"] = iv
    for kind, (po, ph, pl, pc, own) in paths.items():
        if kind == "model":
            r["model_entry"] = po[e]
        for cn, cfg in CFGS.items():
            px, why, xi = simulate(po, ph, pl, pc, l, h, side, e, own, sg["range_low"], sg["range_high"], m, cfg)
            q = "%s_%s_" % (kind, cn)
            gross = (px - po[e]) * lot
            r[q + "exit_reason"], r[q + "exit_min"] = why, int(m[xi])
            for sl, f in SLIP_SIDE.items():
                r[q + "net_" + sl] = gross - charges(po[e], px, lot) - f * (po[e] + px) * lot
    return r


def main():
    D = underlying()
    rows = []
    for s in STOCKS:
        ks = contracts(s)
        ds = sorted(d for (x, d) in D if x == s)
        for n_, d in enumerate(ds):
            if not START <= d <= END or ("NIFTY", d) not in D or n_ < 20:
                continue
            m, o, h, l, c, v = D[(s, d)]
            if (m < RANGE_N).sum() < 20 or len(m) < 300:
                continue
            sg = signal(m, o, h, l, c)
            if sg is None or sg["confirm"] != "confirmed":
                continue
            side, ei, prev = sg["side"], sg["entry_i"], ds[n_ - 1]
            sg.update(S0=o[ei], o=o, c=c)
            emin = int(m[ei])
            nm, no_, nh, nl, nc, _ = D[("NIFTY", d)]
            before = nm < emin
            pv = [D[(s, x)][5][D[(s, x)][0] < RANGE_N].sum() for x in ds[max(0, n_ - 20):n_]]
            med = float(np.median(pv)) if len(pv) >= 15 else None
            pre = m < emin
            row = dict(price_type="REAL", date=d, inst=s, side=side, series="near" if d >= NEAR_FROM else "next",
                       conf_min=emin, nifty_move=round((1 if side == "CE" else -1) * (nc[before][-1] / no_[0] - 1) * 100, 3),
                       or_rvol=v[m < RANGE_N].sum() / med if med else np.nan, flow=flow_of(o[pre], h[pre], l[pre], c[pre], v[pre], side))
            S_prev = float(D[(s, prev)][4][-1])
            t = trade(s, d, prev, m, h, l, sg, ei, side, ks, S_prev)
            if t is None:
                row["skip"] = "option not traded at entry"
                rows.append(row)
                continue
            row.update(t)
            ctl = trade(s, d, prev, m, h, l, sg, ei, "PE" if side == "CE" else "CE", ks, S_prev, ctl=True)   # coin-flip control
            if ctl:
                row.update({"ctl_" + k: v_ for k, v_ in ctl.items() if "_net_" in k or k.endswith("exit_reason")})
            rows.append(row)
        print(s, "done", sum(r_["inst"] == s for r_ in rows))
    if _new:
        pd.concat([_cache] + _new, ignore_index=True).drop_duplicates(["key", "ts"]).to_parquet(CACHE)
    R = pd.DataFrame(rows)
    R["nifty_skip"] = R.nifty_move < NIFTY_WARN
    R["pick_ok"] = (R.or_rvol >= VOL2_RVOL) & (R.flow > PICK_FLOW)
    elig = R[R.entry.notna() & ~R.nifty_skip & R.pick_ok].sort_values(["date", "conf_min"])
    R["picked"] = R.index.isin(elig.drop_duplicates("date").index)
    R.to_parquet(os.path.join(OUT, "realcandles.parquet"))
    print("confirmed %d, traded %d, picks %d, days %s..%s" % (len(R), R.entry.notna().sum(), R.picked.sum(), R.date.min(), R.date.max()))


if __name__ == "__main__":
    main()
