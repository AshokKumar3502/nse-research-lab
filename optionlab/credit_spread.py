"""Research only (never used by the live engine): defined-risk credit spreads sold 1 trading day before expiry, on real
NSE bhavcopy closes, held to expiry (settled at the index's intrinsic value).

  python -m optionlab.credit_spread [out.csv]

Structures (each with hedge wings WINGS strikes beyond the short strikes, on both sides):
  iron fly      sell the ATM CE + PE
  iron condor   sell the CE + PE about 1% out of the money
Costs per leg at entry: SLIP points (spread/slippage) + PCT of the premium (brokerage, STT, exchange, GST, stamp);
at expiry 0.125% STT on a bought leg that ends in the money. Every leg must have traded on the entry day (open > 0).
Max loss = (wing width - credit) x lot, which is roughly the margin a hedged spread needs: returns are on that.
Settings below; the deflated Sharpe uses quantdesk if QUANTDESK points to it (the plugin's folder).
"""
import os
import sys

import numpy as np
import pandas as pd

from warehouse import db

IX = {"NIFTY": ("Nifty 50", 50, "2019-03-01", 65), "BANKNIFTY": ("Nifty Bank", 100, "2017-01-01", 30),
      "FINNIFTY": ("Nifty Financial Services", 50, "2021-01-01", 60), "MIDCPNIFTY": ("Nifty Midcap Select", 25, "2022-01-01", 120)}
WINGS = (2, 3)                   # hedge this many strikes beyond each short strike
OTM = 0.01                       # iron condor short strikes ~1% from the index
SLIP = float(os.environ.get("SLIP", "1.0"))     # points per leg
PCT = 0.001
EXERCISE_STT = 0.00125
PREVIOUS_TRIALS = 40             # option-selling variants already tried this month (fo-20 tests): counted in the deflation


def payoff(legs, settle):
    """legs: [(type, strike, +1 bought / -1 sold, price)] -> points at expiry, before costs."""
    pts = 0.0
    for t, k, q, px in legs:
        val = max(settle - k, 0.0) if t == "CE" else max(k - settle, 0.0)
        pts += q * (val - px)
    return pts


# a 100-wide iron fly sold for 60 at 1000: index unchanged keeps the 60 credit; at 1200 the loss stops at 100 - 60 = 40
_fly = [("CE", 1000, -1, 40), ("PE", 1000, -1, 40), ("CE", 1100, 1, 10), ("PE", 900, 1, 10)]
assert payoff(_fly, 1000) == 60 and payoff(_fly, 1200) == -40 and payoff(_fly, 800) == -40


def costs(legs, settle):
    c = sum(SLIP + PCT * px for _, _, _, px in legs)
    c += sum(EXERCISE_STT * (max(settle - k, 0) if t == "CE" else max(k - settle, 0)) for t, k, q, _ in legs if q > 0)
    return c


def trades():
    c = db.connect(read_only=True)
    rows = []
    for sym, (iname, step, start, lot) in IX.items():
        o = c.execute("select date, expiry, strike, option_type t, close from fo_options where symbol=? and date>=? and open>0 and close>0",
                      [sym, start]).df()
        o["date"], o["expiry"] = pd.to_datetime(o["date"]), pd.to_datetime(o["expiry"])
        sp = c.execute("select date, close from idx_daily where index_name=?", [iname]).df()
        sp = sp.assign(date=pd.to_datetime(sp.date)).set_index("date")["close"].sort_index()
        px = {(r.date, r.expiry, r.strike, r.t): r.close for r in o.itertuples()}
        days = sorted(set(o["date"]) & set(sp.index)); pos = {d: i for i, d in enumerate(days)}
        for E in sorted(e for e in o["expiry"].unique() if e in pos):
            if pos[E] < 1:
                continue
            D = days[pos[E] - 1]; S, ST = sp[D], sp[E]
            atm = round(S / step) * step
            for name, kc, kp in (("iron fly", atm, atm),
                                 ("iron condor", round(S * (1 + OTM) / step) * step, round(S * (1 - OTM) / step) * step)):
                for w in WINGS:
                    legs = [("CE", kc, -1), ("PE", kp, -1), ("CE", kc + w * step, 1), ("PE", kp - w * step, 1)]
                    prices = [px.get((D, E, k, t)) for t, k, _ in legs]
                    if None in prices:
                        continue
                    lp = [(t, k, q, p) for (t, k, q), p in zip(legs, prices)]
                    credit = -sum(q * p for _, _, q, p in lp)
                    if credit <= 0:
                        continue
                    net = payoff(lp, ST) - costs(lp, ST)
                    risk = (w * step - credit) * lot
                    rows.append({"index": sym, "strategy": "%s, wings %d strikes" % (name, w), "entry": D, "expiry": E, "spot": S,
                                 "credit": round(credit, 2), "move_pct": round((ST / S - 1) * 100, 2), "rupees": round(net * lot, 2),
                                 "max_loss": round(risk, 2), "ret_on_risk": net * lot / risk if risk > 0 else np.nan})
    return pd.DataFrame(rows)


def report(df):
    qd = os.environ.get("QUANTDESK")
    if qd:
        sys.path.insert(0, qd)
    try:
        from quantdesk import risk as qrisk
    except ImportError:
        qrisk = None
    groups = list(df.groupby(["index", "strategy"]))
    srs = [g.ret_on_risk.mean() / g.ret_on_risk.std(ddof=1) for _, g in groups if len(g) > 20]
    out = []
    for (sym, name), g in groups:
        r, eq = g.ret_on_risk.dropna(), g.rupees.cumsum()
        row = {"index": sym, "strategy": name, "trades": len(g), "win%": round(100 * (g.rupees > 0).mean(), 1),
               "avg Rs": round(g.rupees.mean()), "total L": round(g.rupees.sum() / 1e5, 2), "worst Rs": round(g.rupees.min()),
               "max DD L": round((eq - eq.cummax()).min() / 1e5, 2), "avg max-loss Rs": round(g.max_loss.mean()),
               "ret/risk %": round(100 * r.mean(), 2), "t": round(r.mean() / (r.std(ddof=1) / np.sqrt(len(r))), 2) if len(r) > 2 else np.nan}
        if qrisk is not None and len(r) > 20:
            row["DSR"] = round(float(qrisk.deflated_sharpe(r.values, n_trials=len(groups) + PREVIOUS_TRIALS, sr_variance=float(np.var(srs, ddof=1)))), 2)
        row["by year L"] = " ".join("%s:%+.2f" % (y, v / 1e5) for y, v in g.groupby(g.expiry.dt.year).rupees.sum().items())
        out.append(row)
    return pd.DataFrame(out).sort_values("t", ascending=False)


if __name__ == "__main__":
    t = trades()
    if len(sys.argv) > 1:
        t.to_csv(sys.argv[1], index=False)
    pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 120)
    print("slippage %.1f pt/leg; %d trades %s .. %s" % (SLIP, len(t), t.entry.min().date(), t.expiry.max().date()))
    print(report(t).to_string(index=False))
