"""Phase 1 (loser diagnosis): replay the LIVE pick-of-the-day rule (optionlab/nifty_orb.py as of 22 Dec 2026) on history.

One row per CANDIDATE = instrument-day with a 9:45 breakout, whether or not it was confirmed, skipped, filtered or picked.
Every candidate is simulated AS IF TRADED, so each rule's cost/benefit can be measured.

PRICE TYPE: MODEL PRICE. Option prices are Black-Scholes on REAL 1-minute underlying bars, with that strike's own IV
solved from the PREVIOUS day's bhavcopy close (available_from = the previous session's close). Real option minute prices
for expired contracts are not available (Phase 6). Never mix these rows with REAL PRICE rows (research/pick_real.py).

Rule (live code): range 9:15-9:44 -> first 1-min CLOSE outside it 9:45-12:59 = breakout (side) -> next 3 one-minute bars
= the 3-min candle -> a later bar (before 13:00) crossing its high (CE) / low (PE) confirms, breaking the other end first
kills it -> entry at the open of the minute after the crossing minute -> NIFTY filter: skip if NIFTY moved > 0.2% against
from its 9:15 open to the last close before entry -> stocks: pick_ok = opening rvol >= 1.0x AND flow > 0.083 -> the
PICK = earliest entry among the 8 stocks with pick_ok (indexes are never the pick) -> strike ITM-2 (ATM also kept) ->
exits in live order each minute: T3 (+30%) / 5-min check (close below entry at the first minute >= entry+5) /
option's own 9:15-9:44 low stop / 15:15. Costs: Zerodha charges (nifty_orb.charges) + slippage 0.5% of premium per side
(1x) or 1% per side (2x). Lots: today's lot sizes for every year.
SENSEX is excluded from MODEL rows: no BSE option bhavcopy in the warehouse.

Run:  .venv/Scripts/python -m research.pick_replay            (writes DATA/research/candidates_model.parquet)
      .venv/Scripts/python -m research.pick_replay --test     (self-checks only)
"""
import bisect
import datetime as dt
import math
import os
import sys

import numpy as np
import pandas as pd
from scipy.special import ndtr

from optionlab.nifty_orb import charges, T1, NIFTY_WARN, VOL2_RVOL, PICK_FLOW, VOL2_SET, VOL_LEVELS
from warehouse import config, db

OUT = os.path.join(config.DATA, "research")
STEP = {"NIFTY": 50, "BANKNIFTY": 100, "GODREJPROP": 20, "BSE": 50, "RECLTD": 5, "PNB": 1, "ABB": 100, "LAURUSLABS": 20,
        "ADANIENT": 50, "DIXON": 100}
LOT = {"ABB": 125, "DIXON": 50, "NIFTY": 65, "RECLTD": 1575, "PNB": 8000, "ADANIENT": 309, "BSE": 200, "BANKNIFTY": 30,
       "GODREJPROP": 325, "LAURUSLABS": 425}
MB = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}
RANGE_N, LAST_M, EXIT_M = 30, 225, 360          # minute index from 9:15: 9:45, 13:00, 15:15
SLIP_SIDE = {"1x": 0.005, "2x": 0.010}
YEAR = 365 * 86400.0
# exit configurations (ablation): which exit rules are on
CFGS = {"live": dict(t3=True, early=True, stop="own"), "no_early": dict(t3=True, early=False, stop="own"),
        "no_stop": dict(t3=True, early=True, stop=None), "no_t3": dict(t3=False, early=True, stop="own"),
        "range_stop": dict(t3=True, early=True, stop="range")}


def bs(S, K, T, v, call):
    S = np.asarray(S, float)
    T = np.maximum(np.asarray(T, float), 60 / YEAR)
    d1 = (np.log(S / K) + v * v * T / 2) / (v * np.sqrt(T))
    d2 = d1 - v * np.sqrt(T)
    return S * ndtr(d1) - K * ndtr(d2) if call else K * ndtr(-d2) - S * ndtr(-d1)


def solve_iv(p, S, K, T, call):
    lo, hi = 0.01, 3.0
    if not (bs(S, K, T, lo, call) < p < bs(S, K, T, hi, call)):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bs(S, K, T, mid, call) < p else (lo, mid)
    return (lo + hi) / 2


def signal(m, o, h, l, c):
    """Breakout + 3-min confirmation exactly as nifty_orb.run. Returns dict or None (no breakout by 13:00).
    m = minute index (0 = 9:15) of each bar; arrays sorted by time."""
    pre = m < RANGE_N
    if pre.sum() == 0:
        return None
    hi, lo = h[pre].max(), l[pre].min()
    sig = None
    for i in range(len(m)):
        if m[i] < RANGE_N:
            continue
        if m[i] >= LAST_M or i + 1 >= len(m):
            break
        if c[i] > hi or c[i] < lo:
            sig = (i + 1, "CE" if c[i] > hi else "PE", i)
            break
    if sig is None:
        return None
    j, side, si = sig
    poke = bool(((l[RANGE_N:si] < lo) if side == "CE" else (h[RANGE_N:si] > hi)).any()) if si > RANGE_N else False
    out = dict(range_high=hi, range_low=lo, side=side, sig_i=si, bo_i=j, confirm="not confirmed by 13:00", entry_i=None, poke=poke)
    conf = slice(j, j + 3)
    if j + 3 > len(m):
        return out
    h3, l3 = h[conf].max(), l[conf].min()
    for k in range(j + 3, len(m)):
        if m[k] >= LAST_M:
            break
        if (l[k] <= l3) if side == "CE" else (h[k] >= h3):
            out["confirm"] = "broke the other end first"
            break
        if (h[k] > h3) if side == "CE" else (l[k] < l3):
            if k + 1 < len(m):
                out.update(confirm="confirmed", entry_i=k + 1)
            break
    return out


def flow_of(o, h, l, c, v, side):
    rng = np.where(h > l, (2 * c - h - l) / np.where(h > l, h - l, 1), 0.0)
    tot = v.sum()
    return round((1 if side == "CE" else -1) * float((v * rng).sum()) / tot, 3) if tot else None


def simulate(oo, oh, ol, oc, um_l, um_h, side, e, own_low, rng_lo, rng_hi, mins, cfg):
    """Walk the option bars from the entry bar e (live order: T3, 5-min check, stop, 15:15).
    Returns (exit_px, reason, exit_i)."""
    entry = oo[e]
    t3 = entry * (1 + T1 + 0.20)
    early_at = mins[e] + 5 if cfg["early"] else None
    stop = own_low if (cfg["stop"] == "own" and own_low is not None and own_low < entry) else None
    for i in range(e, len(oo)):
        if cfg["t3"] and oh[i] >= t3 and mins[i] < EXIT_M:
            return max(oo[i], t3), "T3", i
        if early_at is not None and mins[i] >= early_at:
            early_at = None
            if oc[i] < entry and mins[i] < EXIT_M:
                return oc[i], "5-min check", i
        if stop is not None:
            hit = ol[i] <= stop
        elif cfg["stop"] in ("range", "own"):                  # own with no room below entry -> live falls back to range
            hit = (um_l[i] <= rng_lo) if side == "CE" else (um_h[i] >= rng_hi)
        else:
            hit = False
        if hit or mins[i] >= EXIT_M:
            if hit:
                return (min(oo[i], stop) if stop is not None else oc[i]), "stop", i
            return oo[i], "15:15", i
    return oc[-1], "15:15", len(oo) - 1


def _selftest():
    # breakout at bar 31 (CE), 3-min candle 32-34, crossing at 35 -> entry 36
    m = np.arange(60)
    c = np.full(60, 100.0); h = c + 0.2; l = c - 0.2; o = c.copy()
    c[31] = 101; h[31] = 101.2
    h[32:35] = 101.5; l[32:35] = 100.8
    h[35] = 101.6; l[35] = 101.0
    s = signal(m, o, h, l, c)
    assert s["side"] == "CE" and s["bo_i"] == 32 and s["entry_i"] == 36 and s["confirm"] == "confirmed", s
    l2 = l.copy(); l2[35] = 100.7; h2 = h.copy(); h2[35] = 101.4
    assert signal(m, o, h2, l2, c)["confirm"] == "broke the other end first"
    # simulate: T3 first
    oo = np.array([10, 10, 13.5, 9]); z = np.zeros(4)
    assert simulate(oo, oo, oo, oo, z, z, "CE", 0, 8, 0, 0, np.array([40, 41, 42, 43]), CFGS["live"])[1] == "T3"
    # 5-min check: close below entry at entry+5
    oo = np.array([10, 10.5, 10, 10, 10, 9.9, 12]); mins = np.arange(40, 47)
    assert simulate(oo, oo, oo, oo, np.zeros(7), np.zeros(7), "CE", 0, 5, 0, 0, mins, CFGS["live"])[1] == "5-min check"
    assert simulate(oo, oo, oo, oo, np.zeros(7), np.zeros(7), "CE", 0, 5, 0, 0, mins, CFGS["no_early"])[1] == "15:15"
    # stop fills at min(open, stop)
    oo = np.array([10, 9, 7]); assert simulate(oo, oo, oo, oo, z[:3], z[:3], "CE", 0, 8, 0, 0, np.array([40, 41, 42]),
                                                 CFGS["no_early"])[:2] == (7, "stop")
    print("selftest ok")


def load():
    con = db.connect(read_only=True)
    syms = [MB.get(s, s) for s in STEP]
    mb = con.execute("""SELECT symbol, date, (hour(ts)-9)*60+minute(ts)-15 m, open o, high h, low l, close c, volume v
                        FROM minute_bars WHERE source='upstox' AND symbol IN (%s) AND date >= '2022-01-01'
                        ORDER BY symbol, ts""" % ",".join("'%s'" % s for s in syms)).df()
    mb["symbol"] = mb.symbol.replace({v: k for k, v in MB.items()})
    mb = mb[(mb.m >= 0) & (mb.m <= 374)]
    mb["date"] = pd.to_datetime(mb.date).dt.date
    O = con.execute("""SELECT symbol, date, expiry, strike, option_type t, close, underlying FROM fo_options
                       WHERE symbol IN (%s) AND date >= '2021-12-01' AND coalesce(qty, contracts, 0) > 0 AND close > 0"""
                    % ",".join("'%s'" % s for s in STEP)).df()
    O["date"] = pd.to_datetime(O.date).dt.date
    O["expiry"] = pd.to_datetime(O.expiry).dt.date
    vix = con.execute("SELECT date, close FROM idx_daily WHERE index_name ILIKE 'india vix' ORDER BY date").df()
    vix["date"] = pd.to_datetime(vix.date).dt.date
    return mb, O, dict(zip(vix.date, vix.close))


def main():
    mb, O, VIX = load()
    days_all = sorted(mb.date.unique())
    prev_of = dict(zip(days_all[1:], days_all[:-1]))
    vix_days = sorted(VIX)
    D = {k: (g.m.values, g.o.values, g.h.values, g.l.values, g.c.values, g.v.values.astype(float))
         for k, g in mb.groupby(["symbol", "date"], sort=False)}
    lastc = {k: v[4][-1] for k, v in D.items()}
    O["underlying"] = O.underlying.fillna(pd.Series([lastc.get((a, b)) for a, b in zip(O.symbol, O.date)], index=O.index, dtype=float))
    G = {k: g for k, g in O.dropna(subset=["underlying"]).groupby(["symbol", "date"])}
    # opening (9:15-9:44) volume and range width per instrument-day, for rvol and the width percentile (previous days only)
    open_vol = {k: v[5][v[0] < RANGE_N].sum() for k, v in D.items()}
    width = {k: (v[3][v[0] < RANGE_N].min(), v[2][v[0] < RANGE_N].max()) for k, v in D.items() if (v[0] < RANGE_N).any()}
    hist = {}
    for s in STEP:
        ds = [d for d in days_all if (s, d) in D]
        hist[s] = ds
    N = D  # NIFTY bars: D[("NIFTY", day)]
    rows = []
    for s in STEP:
        ds = hist[s]
        for n_, d in enumerate(ds):
            if d < dt.date(2022, 2, 1) or ("NIFTY", d) not in N:
                continue
            m, o, h, l, c, v = D[(s, d)]
            if (m < RANGE_N).sum() < 20 or len(m) < 300:
                continue
            sg = signal(m, o, h, l, c)
            if sg is None:
                continue
            side, call = sg["side"], sg["side"] == "CE"
            prev = ds[n_ - 1] if n_ else None
            pc = lastc.get((s, prev)) if prev else None
            row = dict(price_type="MODEL", date=d, inst=s, side=side, poke_other_side=sg["poke"],
                       range_high=sg["range_high"], range_low=sg["range_low"], confirm=sg["confirm"],
                       sig_min=int(m[sg["sig_i"]]), bo_min=int(m[sg["bo_i"]]))
            row["range_width_pct"] = (sg["range_high"] / sg["range_low"] - 1) * 100
            prevw = [(width[(s, x)][1] / width[(s, x)][0] - 1) * 100 for x in ds[max(0, n_ - 60):n_] if (s, x) in width]
            row["width_vs_60d"] = row["range_width_pct"] / np.median(prevw) if len(prevw) >= 20 else np.nan
            row["gap_pct"] = (o[0] / pc - 1) * 100 * (1 if call else -1) if pc else np.nan      # signed: + = gap in trade's favour
            pv = [open_vol[(s, x)] for x in ds[max(0, n_ - 20):n_] if (s, x) in open_vol]
            med = float(np.median(pv)) if len(pv) >= 15 else None
            row["or_rvol"] = open_vol[(s, d)] / med if med and s in VOL2_SET else np.nan
            iv_ = bisect.bisect_left(vix_days, d)
            row["vix_prev"] = VIX[vix_days[iv_ - 1]] if iv_ else np.nan     # available_from: previous close
            nm, no_, nh, nl, nc, _ = N[("NIFTY", d)]
            nprev = lastc.get(("NIFTY", prev_of.get(d)))
            for kind, ei in (("bo", sg["bo_i"]), ("conf", sg["entry_i"])):
                if ei is None:
                    continue
                emin = int(m[ei])
                before = nm < emin
                if before.sum() == 0:
                    continue
                sgn = 1 if call else -1
                row[kind + "_min"] = emin
                row[kind + "_nifty_move"] = round(sgn * (nc[before][-1] / no_[0] - 1) * 100, 3)    # filter input (9:15 open)
                row[kind + "_nifty_vs_prev"] = round(sgn * (nc[before][-1] / nprev - 1) * 100, 3) if nprev else np.nan
                pre = m < emin
                row[kind + "_flow"] = flow_of(o[pre], h[pre], l[pre], c[pre], v[pre], side) if s in VOL2_SET else np.nan
                # ---- option model
                if prev is None or (s, prev) not in G or (s, d) not in G:
                    continue
                today, yest = G[(s, d)], G[(s, prev)]
                exp = today[today.expiry >= d].expiry.min()
                if pd.isna(exp):
                    continue
                row["dte"] = (exp - d).days
                ty = "CE" if call else "PE"
                ks = sorted(yest[(yest.expiry == exp) & (yest.t == ty)].strike.unique())
                if not ks:
                    continue
                S0 = o[ei]
                grid = round(S0 / STEP[s]) * STEP[s]
                a = ks.index(grid) if grid in ks else min(range(len(ks)), key=lambda i: abs(ks[i] - S0))
                t_exp = pd.Timestamp(exp) + pd.Timedelta(hours=15, minutes=30)
                t_prev = pd.Timestamp(prev) + pd.Timedelta(hours=15, minutes=30)
                Tm = ((t_exp - pd.Timestamp(d)).total_seconds() - (9 * 60 + 15 + m) * 60.0) / YEAR
                for lab, n_itm in (("atm", 0), ("itm2", 2)):
                    i2 = a - n_itm if call else a + n_itm
                    if not 0 <= i2 < len(ks):
                        continue
                    K = ks[i2]
                    b = yest[(yest.expiry == exp) & (yest.t == ty) & (yest.strike == K)]
                    ivv = solve_iv(b.close.iloc[0], b.underlying.iloc[0], K, (t_exp - t_prev).total_seconds() / YEAR, call)
                    if ivv is None:
                        continue
                    oo = bs(o, K, Tm, ivv, call)
                    oc = bs(c, K, Tm, ivv, call)
                    oh = bs(h if call else l, K, Tm, ivv, call)
                    ol = bs(l if call else h, K, Tm, ivv, call)
                    if oo[ei] < 0.5:
                        continue
                    own_low = float(ol[m < RANGE_N].min())
                    p = "%s_%s_" % (kind, lab)
                    row[p + "strike"], row[p + "iv"], row[p + "entry"] = K, ivv, oo[ei]
                    row[p + "stop_dist_pct"] = (1 - own_low / oo[ei]) * 100 if own_low < oo[ei] else np.nan
                    for cname, cfg in CFGS.items():
                        if cname != "live" and not (kind == "conf" and lab == "itm2"):
                            continue
                        px, why, xi = simulate(oo, oh, ol, oc, l, h, side, ei, own_low, sg["range_low"], sg["range_high"], m, cfg)
                        q = p + cname + "_"
                        lot = LOT[s]
                        gross = (px - oo[ei]) * lot
                        ch = charges(oo[ei], px, lot)
                        row[q + "exit_reason"], row[q + "exit_min"], row[q + "held_min"] = why, int(m[xi]), int(m[xi] - m[ei])
                        for sl, f in SLIP_SIDE.items():
                            row[q + "net_" + sl] = gross - ch - f * (oo[ei] + px) * lot
                        if cname == "live":
                            row[q + "mfe_rs"] = (oh[ei:xi + 1].max() - oo[ei]) * lot
                            row[q + "mae_rs"] = (ol[ei:xi + 1].min() - oo[ei]) * lot
                            row[q + "mfe_min"] = int(m[ei + int(oh[ei:xi + 1].argmax())])
                            row[q + "hit_t1"] = bool(oh[ei:xi + 1].max() >= oo[ei] * (1 + T1))
            rows.append(row)
    R = pd.DataFrame(rows)
    # live decisions on the confirmed entry
    R["nifty_skip"] = R.conf_nifty_move < NIFTY_WARN
    R["pick_ok"] = np.where(R.inst.isin(VOL2_SET), (R.or_rvol >= VOL2_RVOL) & (R.conf_flow > PICK_FLOW), np.nan)
    R["vol_level"] = pd.cut(R.or_rvol, [-np.inf] + list(VOL_LEVELS) + [np.inf], right=False,
                            labels=["<1x", "1x", "1.5x", "2x+"]).astype(str)
    elig = R[(R.confirm == "confirmed") & ~R.nifty_skip & (R.pick_ok == 1)].sort_values(["date", "conf_min"])
    first = elig.drop_duplicates("date", keep="first")
    R["picked"] = R.index.isin(first.index)
    R["pick_rank"] = elig.groupby("date").cumcount().reindex(R.index) + 1
    # confluence score of the same breakout (plain-breakout research table, same signal definition)
    pb = os.path.join(OUT, "plainbo_trades.parquet")
    if os.path.exists(pb):
        P = pd.read_parquet(pb)
        P["date"] = P.date.dt.date
        R = R.merge(P[["sym", "date", "score"]].rename(columns={"sym": "inst"}), on=["inst", "date"], how="left")
    os.makedirs(OUT, exist_ok=True)
    R.to_parquet(os.path.join(OUT, "candidates_model.parquet"))
    print("candidates %d (%s .. %s), confirmed %d, picked %d" % (len(R), R.date.min(), R.date.max(),
                                                               (R.confirm == "confirmed").sum(), R.picked.sum()))


if __name__ == "__main__":
    _selftest()
    if "--test" not in sys.argv:
        main()
