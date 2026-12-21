"""Trial T-2026-12-21-01 (research/preregistration.md): fo_long_buildup with futures OI summed over ALL expiries.

Separate test version: swing/features.py, the lab dataset and data/lab/registry.json are NOT changed. The lab dataset
is read, its two futures columns are replaced by an all-expiry version computed here, and the unchanged
fo_long_buildup spec is run through the unchanged lab Skeptic. The original (nearest-expiry) columns are re-run on the
same dataset as the control.

Run: .venv/Scripts/python -m research.oi_allexp
"""
import json
import os

import pandas as pd

from lab import backtest, skeptic
from lab import spec as specmod
from warehouse import config, db

SQL = """
WITH f AS (SELECT date, symbol, sum(oi) AS oi_all, arg_min(settle, expiry) AS settle
           FROM fo_futures WHERE instrument = 'FUTSTK' AND expiry >= date GROUP BY date, symbol)
SELECT date, symbol,
       oi_all / nullif(lag(oi_all, 5) OVER s, 0) - 1 AS oi_chg_5d_all,
       sign(settle / nullif(lag(settle, 5) OVER s, 0) - 1) * sign(oi_all / nullif(lag(oi_all, 5) OVER s, 0) - 1) AS fut_buildup_5d_all
FROM f WINDOW s AS (PARTITION BY symbol ORDER BY date)
"""


def with_allexp(df, con):
    """The lab dataset with oi_chg_5d_all / fut_buildup_5d_all added (same rows)."""
    a = con.execute(SQL).df()
    a["date"] = pd.to_datetime(a.date)
    m = con.execute("SELECT DISTINCT date, symbol, fo_symbol FROM fo_universe").df()
    m["date"] = pd.to_datetime(m.date)
    a = a.merge(m.rename(columns={"symbol": "sym_id", "fo_symbol": "symbol"}), on=["date", "symbol"], how="inner")
    x = df.merge(a[["date", "sym_id", "oi_chg_5d_all", "fut_buildup_5d_all"]], on=["date", "sym_id"], how="left")
    assert len(x) == len(df), "merge changed row count"
    return x


def main():
    df = backtest.load()
    con = db.connect(read_only=True)
    a = con.execute(SQL).df()
    a["date"] = pd.to_datetime(a.date)
    # the lab dataset keys F&O futures by today's ticker (sym_id); fo_futures uses the F&O symbol of that date
    m = con.execute("SELECT DISTINCT date, symbol, fo_symbol FROM fo_universe").df()
    m["date"] = pd.to_datetime(m.date)
    a = a.merge(m.rename(columns={"symbol": "sym_id", "fo_symbol": "symbol"}), on=["date", "symbol"], how="inner")
    x = df.merge(a[["date", "sym_id", "oi_chg_5d_all", "fut_buildup_5d_all"]], on=["date", "sym_id"], how="left")
    assert len(x) == len(df), "merge changed row count"
    both = x.oi_chg_5d.notna() & x.oi_chg_5d_all.notna()
    same_sign = (x.loc[both, "fut_buildup_5d"] == x.loc[both, "fut_buildup_5d_all"]).mean()
    big = ((x.oi_chg_5d > 0.1) != (x.oi_chg_5d_all > 0.1))[both].mean()
    spec = specmod.load("fo_long_buildup") if hasattr(specmod, "load") else json.load(
        open(os.path.join(specmod.IDEAS_DIR, "fo_long_buildup.json"), encoding="utf-8"))
    n_trials = int(json.load(open(os.path.join(config.DATA, "lab", "registry.json"), encoding="utf-8"))["trials"]) + 1
    out = {"dataset": "%s .. %s, %d rows" % (df.date.min().date(), df.date.max().date(), len(df)),
           "coverage": "%d rows with both OI versions; buildup sign agrees on %.1f%%; the 10%% OI test flips on %.1f%%"
                       % (both.sum(), 100 * same_sign, 100 * big), "n_trials": n_trials}
    ctl = skeptic.review(df, spec, n_trials)
    y = x.drop(columns=["oi_chg_5d", "fut_buildup_5d"]).rename(columns={"oi_chg_5d_all": "oi_chg_5d", "fut_buildup_5d_all": "fut_buildup_5d"})
    new = skeptic.review(y, spec, n_trials)
    for name, r in (("CONTROL nearest-expiry OI (as rejected)", ctl), ("TRIAL all-expiry OI", new)):
        out[name] = {k: r[k] for k in ("verdict", "periods", "trades", "mean_pct", "t", "hurdle", "win_pct", "bt_max_dd", "by_year_pct", "failed")}
        out[name]["checks"] = {c["check"]: ("PASS " if c["pass"] else "FAIL ") + c["detail"] for c in r["checks"]}
    p = os.path.join(config.DATA, "research", "oi_allexp.json")
    json.dump(out, open(p, "w", encoding="utf-8"), indent=1, default=str)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
