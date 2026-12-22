"""Trial G gate: the model_top/stop cohort of both walk-forward runs (from research.step4_swing_oi) through the Step 7 gate.
Run after step4_swing_oi: .venv/Scripts/python -m research.step4_g
"""
import json
import math
import os

import numpy as np
import pandas as pd

from research.step4_tests import N_TRIALS, OUT, dsr
from lab.skeptic import t_hurdle
from swing import charges, model

COST = charges.cnc_round_trip()


def tstat(s):
    s = pd.Series(s).dropna()
    return float(s.mean() / (s.std(ddof=1) / math.sqrt(len(s)))) if len(s) > 2 else float("nan")


def cohort(oos, k=10, hold=10, cost=COST, rng=None):
    """Per-period net mean of the top-k picks (and of k random names that day), plus the per-trade rows."""
    rows, trades = [], []
    for d in sorted(oos.date.unique())[::hold]:
        day = oos[(oos.date == d) & oos.fwd_stop_10.notna()]
        if day.empty:
            continue
        p = model.picks(day, "model_top", k)
        r = {"date": d, "net": p.fwd_stop_10.mean() - cost, "excess": p.excess_10.mean()}
        if rng is not None:
            r["rand"] = day.sample(min(k, len(day)), random_state=rng).fwd_stop_10.mean() - cost
        rows.append(r)
        trades.append(p.assign(net=p.fwd_stop_10 - cost))
    return pd.DataFrame(rows).set_index("date"), pd.concat(trades)


def gate(oos):
    rng = np.random.RandomState(0)
    s, tr = cohort(oos, rng=rng)
    rand = pd.concat([cohort(oos, rng=np.random.RandomState(i))[0].rand for i in range(1, 20)], axis=1).mean(axis=1)
    yrs = s.net.groupby(s.index.year).mean()
    near = {k: cohort(oos, k=k)[0].net.mean() for k in (8, 12)}
    top = tr.net.sort_values(ascending=False)
    wo5 = top.iloc[max(1, len(top) // 20):].mean()
    t, h, d = tstat(s.net), t_hurdle(N_TRIALS), dsr(s.net, N_TRIALS)
    x2 = (s.net - COST).mean()
    diff = s.net - rand.reindex(s.index)
    checks = {"profitable": s.net.mean() > 0, "cost_x2": x2 > 0, "significance": t >= h, "dsr": d >= 0.95,
              "beats_nifty": s.excess.mean() > 0, "random": tstat(diff) >= 1.65,
              "years": (yrs > 0).mean() >= 2 / 3, "without_best_5pct": wo5 > 0,
              "robust": all(v > 0 for v in near.values()), "trades_200": len(tr) >= 200}
    label = ("TOO LITTLE DATA" if len(tr) < 200 else "PAPER CANDIDATE" if all(checks.values()) else
             "SHADOW" if s.net.mean() > 0 and t >= 2 else "REJECTED")
    return dict(label=label, periods=len(s), trades=len(tr), mean_pct=round(s.net.mean() * 100, 3), t=round(t, 2),
                hurdle=round(h, 2), dsr=round(d, 3), cost_x2_pct=round(x2 * 100, 3),
                excess_pct=round(s.excess.mean() * 100, 3), excess_t=round(tstat(s.excess), 2),
                vs_random_pct=round(diff.mean() * 100, 3), vs_random_t=round(tstat(diff), 2),
                without_best5_pct=round(wo5 * 100, 3), near_k={k: round(v * 100, 3) for k, v in near.items()},
                by_year_pct={int(y): round(v * 100, 2) for y, v in yrs.items()},
                checks={k: "PASS" if v else "FAIL" for k, v in checks.items()})


def main():
    out = {}
    for run in ("control", "allexp"):
        out[run] = gate(pd.read_parquet(os.path.join(OUT, "step4_oos_%s.parquet" % run)))
        print(run, json.dumps(out[run]), flush=True)
    json.dump(out, open(os.path.join(OUT, "step4_g.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
