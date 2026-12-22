"""Trial T-2026-12-21-05 (G): swing model walk-forward with all-expiry futures OI vs the current features.
Same lab dataset, same model, same walk-forward; only the two OI columns differ. Writes DATA/research/step4_swing_oi.parquet
(per-period cohort returns of both runs). Live swing model files are NOT touched.

Run (slow, about 10-20 min): .venv/Scripts/python -m research.step4_swing_oi
"""
import os

import pandas as pd

from lab import backtest
from research.oi_allexp import with_allexp
from swing import model
from warehouse import config, db

OUT = os.path.join(config.DATA, "research")


def main():
    df = backtest.load()
    x = with_allexp(df, db.connect(read_only=True))
    runs = {"control": df,
            "allexp": x.drop(columns=["oi_chg_5d", "fut_buildup_5d"]).rename(
                columns={"oi_chg_5d_all": "oi_chg_5d", "fut_buildup_5d_all": "fut_buildup_5d"})}
    res = []
    for name, d in runs.items():
        oos = model.walk_forward(d, "excess_10", log=lambda m: print(name, m.strip(), flush=True))
        pf = model.cohorts(oos, hold=10, k=10, use_stop=True)
        res.append(pf[["model_top", "model_top_n", "all"]].assign(run=name))
        # per-trade picks of the top cohort, for the gate (random / best-5% / years)
        oos[["date", "sym_id", "pred", "fwd_stop_10", "excess_10", "avoid"]].to_parquet(os.path.join(OUT, "step4_oos_%s.parquet" % name))
    pd.concat(res).reset_index().to_parquet(os.path.join(OUT, "step4_swing_oi.parquet"))
    print("done")


if __name__ == "__main__":
    main()
