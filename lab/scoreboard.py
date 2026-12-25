"""Scoreboard verdict for a paper swing rule: nothing is judged before 50 finished trades; after that the live average
is held against the range its backtest expects (state/lab/expected_range.json, written by research/swing_rerun.py).
Trades picked on the same day count as one bet, so the range is wide until there are many signal days."""
import json
import math
import os

from warehouse import config

MIN_TRADES = 50
PATH = os.path.join(config.ROOT, "state", "lab", "expected_range.json")
RULE = {"swing": "model_top_10d", "results": "results_jump_10", "results5": "rjump5_to_1000 (as published)",
        "oneaday": "one_a_day_5d", "momentum": "momentum_12_1", "bulksell": "bulk_sell_5d"}      # paper book kind -> backtest


def expected(kind):
    if kind not in RULE or not os.path.exists(PATH):
        return None
    with open(PATH, encoding="utf-8") as fh:
        return json.load(fh).get(RULE[kind])


def judge(done, exp, open_days=()):
    """done: [(signal date, net % of the money put in)] of finished trades. A signal day in `open_days` still has open trades
    and is left out of the average: its losers are stopped out first, so its finished trades alone look too bad."""
    if len(done) < MIN_TRADES:
        return {"verdict": "TOO EARLY TO JUDGE", "why": "%d of %d finished trades" % (len(done), MIN_TRADES)}
    if not exp:
        return {"verdict": "NO BACKTEST", "why": "no expected range on file"}
    days = {}
    for d, r in done:
        if d not in open_days:
            days.setdefault(d, []).append(r)
    if not days:
        return {"verdict": "TOO EARLY TO JUDGE", "why": "no signal day has finished all its trades"}
    live = sum(sum(v) / len(v) for v in days.values()) / len(days)
    half = 1.96 * exp["day_sd_pct"] / math.sqrt(len(days))
    lo, hi = exp["day_net_pct"] - half, exp["day_net_pct"] + half
    v = "BELOW EXPECTED" if live < lo else "ABOVE EXPECTED" if live > hi else "AS EXPECTED"
    return {"verdict": v, "why": "live %+.2f%% a trade; the backtest expects %+.2f%% to %+.2f%% over %d finished signal days" % (live, lo, hi, len(days))}
