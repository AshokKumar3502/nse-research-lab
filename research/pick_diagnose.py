"""Phase 1 tables from DATA/research/candidates_model.parquet (MODEL PRICE) and candidates_real.parquet (REAL PRICE).
Writes DATA/research/phase1_tables.md (pasted into research/loser_diagnosis.md). Never mixes MODEL and REAL rows."""
import math
import os

import numpy as np
import pandas as pd

from research.pick_replay import OUT

M = pd.read_parquet(os.path.join(OUT, "candidates_model.parquet"))
REAL = pd.read_parquet(os.path.join(OUT, "candidates_real.parquet"))
LIVE = "conf_itm2_live_"          # current live rule: confirmed entry, ITM-2, live exits
lines = []


def out(s=""):
    lines.append(s)


def stats(x, dates=None):
    x = pd.Series(x).dropna()
    if len(x) == 0:
        return dict(n=0)
    w, l_ = x[x > 0], x[x <= 0]
    eq = (x.groupby(dates.loc[x.index]).sum() if dates is not None else x).cumsum()
    return dict(n=len(x), win=100 * len(w) / len(x), avg_win=w.mean() if len(w) else 0, avg_loss=l_.mean() if len(l_) else 0,
                exp=x.mean(), pf=(w.sum() / -l_.sum()) if l_.sum() < 0 else np.inf, mdd=(eq - eq.cummax()).min(),
                t=x.mean() / (x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 2 and x.std() > 0 else np.nan, total=x.sum())


def row(label, x1, x2=None, dates=None):
    a = stats(x1, dates)
    if a["n"] == 0:
        return "| %s | 0 | | | | | | | | |" % label
    b = stats(x2, dates) if x2 is not None else {}
    return "| %s | %d | %.0f%% | %+.0f | %+.0f | **%+.0f** | %s | %.2f | %+.0f | %.2f |" % (
        label, a["n"], a["win"], a["avg_win"], a["avg_loss"], a["exp"], ("%+.0f" % b["exp"]) if b.get("n") else "",
        a["pf"], a["mdd"], a["t"])


HDR = "| group | trades | win % | avg win | avg loss | **net exp 1x** | net exp 2x | profit factor | max DD | t |\n|---|---|---|---|---|---|---|---|---|---|"

# ------------------------------------------------------------------ populations (MODEL)
P = M[M.picked & M[LIVE + "net_1x"].notna()].copy()                       # the pick of the day, as the live rule picks it
C = M[(M.confirm == "confirmed") & M[LIVE + "net_1x"].notna()].copy()     # every confirmed entry on every instrument, as if traded
out("## MODEL PRICE — populations")
out("Picks (live rule, one a day, ITM-2): %d trades, %s .. %s. All confirmed entries (every instrument, as if traded): %d."
    % (len(P), P.date.min(), P.date.max(), len(C)))
out()
out(HDR)
out(row("PICK · ITM-2 (current rule)", P[LIVE + "net_1x"], P[LIVE + "net_2x"], P.date))
out(row("PICK · ATM (rule before 22 Dec)", P["conf_atm_live_net_1x"], P["conf_atm_live_net_2x"], P.date))
out(row("All confirmed entries · ITM-2", C[LIVE + "net_1x"], C[LIVE + "net_2x"], C.date))
out()
# by year
out("### Picks by year (ITM-2)")
out(HDR)
for y, g in P.groupby(pd.to_datetime(P.date).dt.year):
    out(row(str(y), g[LIVE + "net_1x"], g[LIVE + "net_2x"], g.date))
out()

# ------------------------------------------------------------------ T2 splits
def bucket(df):
    d = df.copy()
    d["entry_time"] = pd.cut(d.conf_min, [0, 45, 75, 105, 135, 225], labels=["9:45-10:00", "10:00-10:30", "10:30-11:00", "11:00-11:30", "11:30-13:00"], right=False)
    d["dte_b"] = pd.cut(d.dte, [-1, 0, 2, 6, 40], labels=["expiry day", "1-2 days", "3-6 days", "7+ days"])
    d["vix_b"] = pd.qcut(d.vix_prev, 3, labels=["VIX low", "VIX mid", "VIX high"])
    d["width_b"] = pd.cut(d.width_vs_60d, [0, 0.8, 1.25, 99], labels=["narrow (<0.8x)", "normal", "wide (>1.25x)"])
    d["gap_b"] = pd.cut(d.gap_pct, [-99, -0.5, 0.5, 99], labels=["gap against >0.5%", "small gap", "gap with >0.5%"])
    d["nifty_b"] = pd.cut(d.conf_nifty_vs_prev, [-99, -0.3, 0.3, 99], labels=["NIFTY against prev close >0.3%", "flat", "NIFTY with >0.3%"])
    d["score_b"] = pd.cut(d.score, [-1, 2, 4, 6, 8], labels=["0-2", "3-4", "5-6", "7-8"])
    d["stop_b"] = pd.cut(d.conf_itm2_stop_dist_pct, [0, 15, 25, 40, 100], labels=["stop <15%", "15-25%", "25-40%", ">40%"])
    d["exit_b"] = d[LIVE + "exit_reason"]
    return d


SPLITS = [("instrument", "inst"), ("entry time", "entry_time"), ("CE / PE", "side"), ("days to expiry", "dte_b"),
          ("India VIX (prev close, terciles)", "vix_b"), ("range width vs 60-day median", "width_b"), ("opening gap (signed)", "gap_b"),
          ("NIFTY vs prev close at entry (signed)", "nifty_b"), ("opening volume level", "vol_level"), ("confluence score", "score_b"),
          ("own-low stop distance", "stop_b"), ("exit reason", "exit_b"), ("failed poke past the other edge first", "poke_other_side")]
for name, pop in (("PICKS", P), ("ALL CONFIRMED ENTRIES", C)):
    d = bucket(pop)
    out("## T2 · splits · %s · MODEL PRICE · ITM-2" % name)
    for title, col in SPLITS:
        out("**%s**" % title)
        out()
        out(HDR)
        for k, g in d.groupby(col, observed=True):
            out(row(str(k), g[LIVE + "net_1x"], g[LIVE + "net_2x"], g.date))
        out()

# ------------------------------------------------------------------ T3 rule ablation (on the pick)
out("## T3 · each rule alone · MODEL PRICE · ITM-2 · on the pick")
out("Removed = candidates the rule takes away from the pick (each simulated as if traded). The 'without the rule' column "
    "re-runs the pick with only that rule switched off.")
out()
out("| rule | trades blocked | losers avoided ₹ | winners missed ₹ | net effect of rule ₹ (total with − without) | pick exp WITH rule | pick exp WITHOUT rule | trades without |")
out("|---|---|---|---|---|---|---|---|")


def pick_from(df, entry="conf", nifty=True, vol=True, flow=True):
    e = df[(df.confirm == "confirmed") if entry == "conf" else df.bo_min.notna()].copy()
    e = e[e[entry + "_itm2_live_net_1x"].notna()]
    stock = e.inst.isin(["BSE", "LAURUSLABS", "PNB", "ADANIENT", "GODREJPROP", "ABB", "RECLTD", "DIXON"])
    e = e[stock]
    if nifty:
        e = e[~(e[entry + "_nifty_move"] < -0.2)]
    if vol:
        e = e[e.or_rvol >= 1.0]
    if flow:
        e = e[e[entry + "_flow"] > 0.083]
    return e.sort_values(["date", entry + "_min"]).drop_duplicates("date")


base = pick_from(M)
bx = base[LIVE + "net_1x"]


def abl(label, alt, col_alt):
    # rule's effect = pick total WITH the rule minus pick total WITHOUT it; split the extra trades the rule blocks by sign
    ids = set(zip(base.date, base.inst))
    x = alt[[(a, b) not in ids for a, b in zip(alt.date, alt.inst)]][col_alt]
    out("| %s | %d | %+.0f | %+.0f | **%+.0f** | %+.0f | %+.0f | %d |" % (
        label, len(x), -x[x < 0].sum(), x[x > 0].sum(), bx.sum() - alt[col_alt].sum(), bx.mean(), alt[col_alt].mean(), len(alt)))


abl("3-min confirmation (vs enter at the breakout)", pick_from(M, entry="bo"), "bo_itm2_live_net_1x")
abl("NIFTY 0.2% filter", pick_from(M, nifty=False), LIVE + "net_1x")
abl("volume level (rvol >= 1x)", pick_from(M, vol=False), LIVE + "net_1x")
abl("order-flow check (> 0.083)", pick_from(M, flow=False), LIVE + "net_1x")
for label, cfg in (("5-minute check", "no_early"), ("own-low stop", "no_stop"), ("T3 +30% target", "no_t3")):
    alt = base[LIVE.replace("live_", cfg + "_") + "net_1x"]
    dlt = bx - alt
    out("| %s | exits changed %d | %+.0f | %+.0f | **%+.0f** | %+.0f | %+.0f | %d |" % (
        label, int((base[LIVE + "exit_reason"] != base[LIVE.replace("live_", cfg + "_") + "exit_reason"]).sum()),
        dlt[dlt > 0].sum(), -dlt[dlt < 0].sum(), dlt.sum(), bx.mean(), alt.mean(), len(alt)))
a = base["conf_atm_live_net_1x"]
dlt = bx - a
out("| ITM-2 (vs ATM) | same trades | %+.0f | %+.0f | **%+.0f** | %+.0f | %+.0f | %d |" % (dlt[dlt > 0].sum(), -dlt[dlt < 0].sum(), dlt.sum(), bx.mean(), a.mean(), a.notna().sum()))
out()
out("For filters: 'losers avoided' = sum of losses of the trades the rule removed; 'winners missed' = their profits; "
    "net effect = avoided − missed. For exits: per-trade difference live minus without-the-rule, summed by sign.")
out()

# ------------------------------------------------------------------ T4 payoff
out("## T4 · payoff · MODEL PRICE · picks · ITM-2")
sd = P.conf_itm2_stop_dist_pct
out("Own-low stop distance below entry: median %.0f%%, 25th %.0f%%, 75th %.0f%%, >40%% on %.0f%% of picks; no room (range stop used) on %.0f%%."
    % (sd.median(), sd.quantile(.25), sd.quantile(.75), (sd > 40).mean() * 100, sd.isna().mean() * 100))
s1 = stats(P[LIVE + "net_1x"]); s2 = stats(P[LIVE + "net_2x"])
for lab, s in (("1x", s1), ("2x", s2)):
    be = -s["avg_loss"] / (s["avg_win"] - s["avg_loss"]) * 100
    out("- %s slippage: avg win %+.0f, avg loss %+.0f → break-even win rate %.1f%% vs actual %.1f%%." % (lab, s["avg_win"], s["avg_loss"], be, s["win"]))
out("- Theoretical at the median stop (%.0f%%) vs the +30%% target: reward:risk = %.2f; with ~2%% round-trip costs+slippage "
    "break-even win rate ≈ (stop+cost)/(target+stop) = %.0f%%." % (sd.median(), 30 / sd.median(), (sd.median() + 2) / (30 + sd.median()) * 100))
ex = P[LIVE + "exit_reason"].value_counts(normalize=True) * 100
out("- Exit mix: " + ", ".join("%s %.0f%%" % (k, v) for k, v in ex.items()))
out("- MFE/MAE of picks: median best %+.0f ₹, median worst %+.0f ₹; losers that were ≥ +10%% (T1) up first: %d of %d."
    % (P[LIVE + "mfe_rs"].median(), P[LIVE + "mae_rs"].median(), int((P[LIVE + "hit_t1"] & (P[LIVE + "net_1x"] < 0)).sum()),
       int((P[LIVE + "net_1x"] < 0).sum())))
out()

# ------------------------------------------------------------------ loss attribution (for the top-5 causes)
out("## Loss attribution · MODEL PRICE · picks · ITM-2")
L = bucket(P)
L = L[L[LIVE + "net_1x"] < 0]
tot = L[LIVE + "net_1x"].sum()
out("Losing picks: %d, total %+.0f ₹." % (len(L), tot))
out()
out("| slice of losing picks | trades | ₹ lost | share of all losses |")
out("|---|---|---|---|")
sl = {"exit: 5-min check": L.exit_b == "5-min check", "exit: stop": L.exit_b == "stop", "exit: 15:15 drift": L.exit_b == "15:15",
      "T1 reached first, then lost": L[LIVE + "hit_t1"] == True, "stop distance > 40%": L.conf_itm2_stop_dist_pct > 40,
      "NIFTY against prev close >0.3%": L.conf_nifty_vs_prev < -0.3, "entry after 11:00": L.conf_min >= 105,
      "expiry day / 1-2 days to expiry": L.dte <= 2, "narrow range (<0.8x)": L.width_vs_60d < 0.8,
      "failed poke past other edge": L.poke_other_side == True, "gap against >0.5%": L.gap_pct < -0.5}
for k, msk in sl.items():
    x = L.loc[msk.fillna(False), LIVE + "net_1x"]
    out("| %s | %d | %+.0f | %.0f%% |" % (k, len(x), x.sum(), 100 * x.sum() / tot))
out()

# ------------------------------------------------------------------ REAL PRICE (descriptive only)
out("## REAL PRICE · live paper records 20 Nov – 21 Dec 2026 (descriptive, too few to test)")
E = REAL[REAL.entry.notna() & REAL.net_1x.notna()].copy()
out(HDR)
out(row("all instrument trades (all rule versions)", E.net_1x, E.net_2x, E.date))
for v, g in E.groupby("rule_version"):
    out(row("rule " + v, g.net_1x, g.net_2x, g.date))
out(row("marked pick", E[E.picked].net_1x, E[E.picked].net_2x, E[E.picked].date))
out()
out("| exit reason (REAL) | trades | net exp 1x | total |")
out("|---|---|---|---|")
for k, g in E.groupby(E.exit_reason.fillna("open/none").str.extract(r"^(15:15|[^:]+)")[0]):
    out("| %s | %d | %+.0f | %+.0f |" % (k, len(g), g.net_1x.mean(), g.net_1x.sum()))
out()
open(os.path.join(OUT, "phase1_tables.md"), "w", encoding="utf-8").write("\n".join(lines))
print("\n".join(lines))
