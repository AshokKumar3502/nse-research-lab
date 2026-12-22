"""Tables for Phase 2 candidate C from DATA/research/realcandles.parquet -> DATA/research/realcandles_tables.md.
REAL and MODEL columns are reported side by side on the SAME trades, never pooled."""
import math
import os

import numpy as np
import pandas as pd

from research.pick_replay import OUT

R = pd.read_parquet(os.path.join(OUT, "realcandles.parquet"))
T = R[R.entry.notna()]
CF = ["live", "no_early", "no_t3", "hold"]
NAME = {"live": "live (5-min check + T3)", "no_early": "no 5-min check", "no_t3": "no T3 target", "hold": "neither (stop / 15:15 only)"}
L = []


def st(x):
    x = x.dropna()
    w, lo = x[x > 0], x[x <= 0]
    t = x.mean() / (x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 2 and x.std() > 0 else np.nan
    eq = x.cumsum()
    return len(x), 100 * len(w) / max(len(x), 1), x.mean(), (w.sum() / -lo.sum()) if lo.sum() < 0 else np.inf, (eq - eq.cummax()).min(), t


for pop, g in (("All confirmed entries, 8 stocks", T), ("Near-month contract only (25 Nov on)", T[T.series == "near"]),
               ("Pick of the day", T[T.picked])):
    L += ["## %s" % pop, "",
          "| exits | price | trades | win % | net/trade 1x | net/trade 2x | PF 1x | max DD 1x | t 1x | coin-flip control 1x |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for c in CF:
        for k in ("real", "model"):
            a = st(g["%s_%s_net_1x" % (k, c)])
            b = g["%s_%s_net_2x" % (k, c)].mean()
            ctl = g.get("ctl_%s_%s_net_1x" % (k, c))
            L.append("| %s | %s | %d | %.0f%% | **%+.0f** | %+.0f | %.2f | %+.0f | %.2f | %s |" % (
                NAME[c], k.upper(), a[0], a[1], a[2], b, a[3], a[4], a[5],
                "%+.0f (n %d)" % (ctl.mean(), ctl.notna().sum()) if ctl is not None and ctl.notna().any() else "-"))
    L += ["", "Paired: live rule minus the variant, same trades (negative = the rule COSTS money)", "",
          "| variant | REAL mean | REAL t | MODEL mean | MODEL t |", "|---|---|---|---|---|"]
    for c in CF[1:]:
        out = []
        for k in ("real", "model"):
            d = (g["%s_live_net_1x" % k] - g["%s_%s_net_1x" % (k, c)]).dropna()
            out += [d.mean(), d.mean() / (d.std() / math.sqrt(len(d))) if len(d) > 2 and d.std() > 0 else np.nan]
        L.append("| %s | %+.0f | %.2f | %+.0f | %.2f |" % (NAME[c], *out))
    L.append("")
L += ["Exit mix, live rule: REAL %s; MODEL %s" % (T.real_live_exit_reason.value_counts().to_dict(), T.model_live_exit_reason.value_counts().to_dict()),
      "Model entry vs real entry: median %+.1f%%" % (100 * (T.model_entry / T.entry - 1).median())]
open(os.path.join(OUT, "realcandles_tables.md"), "w", encoding="utf-8").write("\n".join(L))
print("\n".join(L))
