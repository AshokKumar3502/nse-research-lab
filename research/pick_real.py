"""Phase 1: REAL PRICE rows from the live paper records (state/picks/option-*.json, 20 Nov 2026 onward) and a parity check
of research/pick_replay.signal() etc. against the live decisions on the days the current rule ran (14 Dec onward).

PRICE TYPE: REAL PRICE (Upstox option candles / live feed fills). Never mixed with MODEL rows.
The live rule changed during this window, so each row carries rule_version:
  v1 <14 Dec: breakout entry, old pick set;  v2 14-17 Dec: 3-min confirm + volume pick + 5-min check;
  v3 18-21 Dec: + NIFTY skip;  v4 22 Dec+: + ITM-2 strike.
Run: .venv/Scripts/python -m research.pick_real   (fetches Nov-Dec minute bars once into DATA/research/parity_bars.parquet)
"""
import datetime as dt
import glob
import json
import os

import numpy as np
import pandas as pd

from optionlab import nifty_orb as no
from research.pick_replay import OUT, RANGE_N, SLIP_SIDE, flow_of, signal
from warehouse import config
from warehouse.loaders import minute

STATE = os.path.join(config.ROOT, "state", "picks")


def version(d):
    return "v1" if d < "2026-12-14" else "v2" if d < "2026-12-18" else "v3" if d < "2026-12-22" else "v4"


def real_rows():
    rows = []
    for f in sorted(glob.glob(os.path.join(STATE, "option-*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        if not d.get("day"):
            continue
        r = dict(price_type="REAL", date=d["day"], inst=d.get("index"), rule_version=version(d["day"]), status=d.get("status"),
                 note=d.get("note") or d.get("why"), side=d.get("side"), signal_at=(d.get("signal_at") or "")[11:16],
                 entry_at=(d.get("entry_at") or "")[11:16], exit_at=(d.get("exit_at") or "")[11:16], strike=d.get("strike"),
                 entry=d.get("entry"), exit=d.get("exit"), lot=d.get("lot"), net_1x=d.get("net"), exit_reason=d.get("why"),
                 mfe_pct=d.get("mfe_pct"), mae_pct=d.get("mae_pct"), stop=d.get("sl_option"), picked=bool(d.get("pick")),
                 pick_ok=d.get("pick_ok"), or_rvol=d.get("or_rvol"), flow=d.get("flow"), nifty_move=d.get("nifty_move"),
                 skipped=d.get("skipped"), early=d.get("early"), range_width=d.get("range_width"), wide_ratio=d.get("wide_ratio"),
                 confirm_high=d.get("confirm_high"), confirm_low=d.get("confirm_low"))
        if r["entry"] and r["exit"] and r["lot"] and r["net_1x"] is not None:
            # live net has charges but no slippage: 1x adds 0.5%/side, 2x 1%/side (live fills are minute opens / feed ticks)
            for k, f_ in SLIP_SIDE.items():
                r["net_" + k] = d["net"] - f_ * (r["entry"] + r["exit"]) * r["lot"]
        rows.append(r)
    R = pd.DataFrame(rows)
    R.to_parquet(os.path.join(OUT, "candidates_real.parquet"))
    return R


def bars():
    p = os.path.join(OUT, "parity_bars.parquet")
    if os.path.exists(p):
        return pd.read_parquet(p)
    out = []
    for ix in list(no.FINAL_SET):
        for a, b in ((dt.date(2026, 11, 1), dt.date(2026, 11, 30)), (dt.date(2026, 12, 1), dt.date(2026, 12, 21))):
            for r in minute.fetch_upstox(no.INDEXES[ix]["key"], a, b):
                out.append((ix, r[0], r[1], *[float(x or 0) for x in r[2:7]]))
    B = pd.DataFrame(out, columns=["inst", "date", "ts", "o", "h", "l", "c", "v"])
    B.to_parquet(p)
    return B


def parity(R):
    """Re-derive each live decision on 14-21 Dec from raw bars with the replay's functions; list every mismatch."""
    B = bars()
    B["m"] = (B.ts.dt.hour - 9) * 60 + B.ts.dt.minute - 15
    B = B[(B.m >= 0) & (B.m <= 374)].sort_values(["inst", "ts"])
    D = {k: g for k, g in B.groupby(["inst", "date"])}
    out = []
    for r in R[(R.date >= "2026-12-14")].itertuples():
        d = dt.date.fromisoformat(r.date)
        if (r.inst, d) not in D or ("NIFTY", d) not in D:
            continue
        g = D[(r.inst, d)]
        m, o, h, l, c, v = (g[x].values for x in ("m", "o", "h", "l", "c", "v"))
        s = signal(m, o, h, l, c)
        rep = dict(date=r.date, inst=r.inst, live_status=r.status, live_side=r.side, live_signal=r.signal_at, live_entry=r.entry_at)
        if s is None:
            rep.update(rep_side=None, rep_signal="", rep_entry="", rep_confirm="no breakout")
        else:
            hm = lambda i: "%02d:%02d" % divmod(9 * 60 + 15 + int(m[i]), 60)
            rep.update(rep_side=s["side"], rep_signal=hm(s["sig_i"]), rep_confirm=s["confirm"],
                       rep_entry=hm(s["entry_i"]) if s["entry_i"] is not None else "")
            if s["entry_i"] is not None:
                n = D[("NIFTY", d)]
                pre = n[n.m < m[s["entry_i"]]]
                sgn = 1 if s["side"] == "CE" else -1
                rep["rep_nifty_move"] = round(sgn * (pre.c.values[-1] / n.o.values[0] - 1) * 100, 3)
                rep["live_nifty_move"] = r.nifty_move
                if r.inst not in no.NO_VOLUME:
                    pm = m < m[s["entry_i"]]
                    rep["rep_flow"] = flow_of(o[pm], h[pm], l[pm], c[pm], v[pm], s["side"])
                    rep["live_flow"] = r.flow
        live_side = r.side if isinstance(r.side, str) and r.side else None
        nifty_skip = r.skipped == "nifty"                      # live found the entry, then skipped it: no entry_at
        rep["match"] = rep["rep_side"] == live_side and (rep["rep_entry"] == rep["live_entry"] or nifty_skip)
        out.append(rep)
    P = pd.DataFrame(out)
    P.to_csv(os.path.join(OUT, "parity.csv"), index=False)
    return P


if __name__ == "__main__":
    R = real_rows()
    print("real rows %d, entered %d, picks %d" % (len(R), R.entry.notna().sum(), R.picked.sum()))
    P = parity(R)
    print("parity rows %d, side+entry match %d" % (len(P), P.match.sum()))
    print(P[~P.match].to_string())
    for col in ("nifty_move", "flow"):
        if "rep_" + col in P:
            x = P.dropna(subset=["rep_" + col, "live_" + col])
            print(col, "max abs diff %.3f over %d" % ((x["rep_" + col] - x["live_" + col]).abs().max(), len(x)))
    x = P.dropna(subset=["rep_flow", "live_flow"])
    flips = x[(x.rep_flow > 0.083) != (x.live_flow > 0.083)]
    print("flow-filter decisions that flip:", len(flips), flips[["date", "inst", "rep_flow", "live_flow"]].to_dict("records"))
