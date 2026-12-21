"""Step 4 trials A, B, E (research/preregistration.md T-02..T-04) through the full Step 7 gate on REAL share prices.

Each idea runs through the lab Skeptic (profitable, t vs hurdle, halves, years, cost x2, random, robust, concentration)
with the HONEST trial count, plus: deflated Sharpe, beats NIFTY (excess_h), positive without its best 5% of trades,
and at least 200 trades. Writes DATA/research/step4_results.json.

Run: .venv/Scripts/python -m research.step4_tests
"""
import glob
import json
import math
import os

import numpy as np
import pandas as pd
from scipy.stats import norm

from lab import backtest, skeptic
from lab import spec as specmod
from warehouse import config

N_TRIALS = 345
OUT = os.path.join(config.DATA, "research")
EULER = 0.5772156649


def dsr(series, n_trials):
    """Deflated Sharpe ratio (Bailey & Lopez de Prado 2014) of a per-period return series against n_trials tries."""
    s = pd.Series(series).dropna()
    T = len(s)
    if T < 10 or s.std(ddof=1) == 0 or n_trials < 2:
        return float("nan")
    sr = s.mean() / s.std(ddof=1)
    g3, g4 = float(s.skew()), float(s.kurt()) + 3.0
    sr0 = math.sqrt(1.0 / (T - 1)) * ((1 - EULER) * norm.ppf(1 - 1.0 / n_trials) + EULER * norm.ppf(1 - 1.0 / (n_trials * math.e)))
    den = math.sqrt(max(1e-12, 1 - g3 * sr + (g4 - 1) / 4.0 * sr * sr))
    return float(norm.cdf((sr - sr0) * math.sqrt(T - 1) / den))


def pit_events(df):
    """Promoter / promoter-group open-market equity BUYS, summed per symbol per broadcast day -> (date D, sym_id, Rs crore).
    D = the last session on or before the broadcast date (entry is D+1's open, after the broadcast)."""
    rows = []
    for f in sorted(glob.glob(os.path.join(config.DATA, "raw", "pit", "*.json"))):
        for r in json.load(open(f, encoding="utf-8")):
            if (r.get("personCategory") in ("Promoters", "Promoter Group") and r.get("acqMode") == "Market Purchase"
                    and r.get("tdpTransactionType") == "Buy" and r.get("secType") == "Equity Shares"):
                try:
                    rows.append((pd.to_datetime(r["date"], format="%d-%b-%Y %H:%M").normalize(), r["symbol"], float(r["secVal"] or 0)))
                except (KeyError, ValueError, TypeError):
                    continue
    ev = pd.DataFrame(rows, columns=["bdate", "sym_id", "val"]).groupby(["bdate", "sym_id"], as_index=False).val.sum()
    days = np.array(sorted(df.date.unique()))
    i = np.searchsorted(days, ev.bdate.values, side="right") - 1
    ev = ev[i >= 0].assign(date=days[i[i >= 0]])
    ev = ev.groupby(["date", "sym_id"], as_index=False).val.sum()
    ev["pit_buy_cr"] = ev.val / 1e7
    return ev[["date", "sym_id", "pit_buy_cr"]]


def gate(df, spec, n_trials=N_TRIALS):
    r = skeptic.review(df, spec, n_trials)
    series, trades = backtest.evaluate(df, spec)
    h = int(spec["hold"])
    hits = backtest.select(df[df["fwd_%d" % h].notna()], spec)
    ex = hits.groupby("date")["excess_%d" % h].mean()
    ex_t = float(ex.mean() / (ex.std(ddof=1) / math.sqrt(len(ex)))) if len(ex) > 2 else float("nan")
    top = trades.net.sort_values(ascending=False)
    wo5 = float(top.iloc[max(1, len(top) // 20):].mean()) if len(top) else float("nan")
    d = dsr(series, n_trials)
    c = {x["check"]: x for x in r["checks"]}
    extra = {"dsr": (d >= 0.95, "DSR %.2f (N = %d trials)" % (d, n_trials)),
             "beats_nifty": (ex.mean() > 0, "excess vs NIFTY %+.2f%% a period, t %.2f" % (ex.mean() * 100, ex_t)),
             "without_best_5pct": (wo5 > 0, "mean net without the best 5%% of trades %+.2f%%" % (wo5 * 100)),
             "trades_200": (r["trades"] >= 200, "%d trades" % r["trades"])}
    crit = ["profitable", "cost_x2", "significance", "random", "years", "robust", "halves"]
    all_ok = all(c[k]["pass"] for k in crit if k in c) and all(v[0] for v in extra.values())
    label = ("TOO LITTLE DATA" if r["trades"] < 200 else "PAPER CANDIDATE" if all_ok else
             "SHADOW" if r["mean_pct"] > 0 and r["t"] >= 2 else "REJECTED")
    return dict(label=label, trades=r["trades"], periods=r["periods"], mean_pct=r["mean_pct"], t=r["t"], hurdle=r["hurdle"],
                win_pct=r["win_pct"], dsr=round(d, 3), by_year_pct=r["by_year_pct"],
                checks={**{k: ("PASS " if v["pass"] else "FAIL ") + v["detail"] for k, v in c.items()},
                        **{k: ("PASS " if v[0] else "FAIL ") + v[1] for k, v in extra.items()}})


def main():
    df = backtest.load()
    A = json.load(open(os.path.join(specmod.IDEAS_DIR, "results_jump.json"), encoding="utf-8"))
    B = dict(A, id="results_jump_delivery", filter=A["filter"] + " and deliv_z > {dz}", params=dict(A["params"], dz=1.0))
    ev = pit_events(df)
    x = df.merge(ev, on=["date", "sym_id"], how="left")
    assert len(x) == len(df)
    specmod.ALLOWED_NAMES.add("pit_buy_cr")          # research-only column, this process only
    E = {"id": "promoter_buying", "name": "Promoter open-market buying", "mode": "event", "hold": 20, "stop_atr": None,
         "filter": "pit_buy_cr >= {min_cr}", "params": {"min_cr": 1.0}, "hypothesis": "see preregistration T-04"}
    out = {"n_trials": N_TRIALS, "dataset": "%s .. %s" % (df.date.min().date(), df.date.max().date()),
           "pit": "%d promoter-buy events >= Rs 1 cr in the lab universe, %s .. %s (NSE PIT feed empty from May 2026)" % (
               (x.pit_buy_cr >= 1).sum(), ev.date.min().date(), ev.date.max().date())}
    for name, spec, d in (("A results_jump", A, df), ("B results_jump + delivery", B, df), ("E promoter buying", E, x)):
        out[name] = gate(d, spec)
        print(name, json.dumps({k: out[name][k] for k in ("label", "trades", "mean_pct", "t", "hurdle", "dsr")}), flush=True)
    json.dump(out, open(os.path.join(OUT, "step4_results.json"), "w", encoding="utf-8"), indent=1, default=str)


def _selftest():
    rng = np.random.default_rng(0)
    assert dsr(rng.normal(0.01, 0.01, 500), 345) > 0.99
    assert dsr(rng.normal(0.0, 0.01, 500), 345) < 0.5
    assert math.isnan(dsr([0.1] * 5, 10))


if __name__ == "__main__":
    _selftest()
    main()
