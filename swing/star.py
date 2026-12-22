"""Top-3 stars among a day's swing picks (user's choice, 10 Dec 2026; a paper test, unproven).

Score = the average of two within-day percentile ranks, higher better:
  distribution days  last 20 sessions that closed down > 0.2% on more volume than the day before
  own past picks     the stock's average net P&L (per Rs 50,000) on its earlier model picks that closed before the
                     signal: backtest picks (own_hist.json) + closed paper trades after it; under 2 picks -> the middle
Ties: the model's order. Backtest 2019-26 (scratch swing_agents_eval.py): +Rs 223 / +233 a trade over the day's 10 in
2019-22 / 2023-26 (t 3.1 / 3.6, every year positive), but the pair was chosen after seeing both periods (~40 choosers).
"""
import json
import os

import pandas as pd

from warehouse import config

HIST = os.path.join(os.path.dirname(__file__), "own_hist.json")
_H = {}


def _hist():
    if not _H:
        with open(HIST, encoding="utf-8") as fh:
            _H.update(json.load(fh))
    return _H


def dist_days(con, sym, session):
    rows = con.execute("""SELECT adj_close, adj_volume FROM eq_daily WHERE sym_id = ? AND date <= ?
                          ORDER BY date DESC LIMIT 21""", [sym, str(session)]).fetchall()[::-1]
    if len(rows) < 21 or any(r[0] is None or r[1] is None for r in rows):
        return None
    return sum(1 for k in range(1, 21) if rows[k][0] < rows[k - 1][0] * 0.998 and rows[k][1] > rows[k - 1][1])


def _closed_paper(session):
    """{symbol: [net, ...]} of closed paper swing trades signalled after the backtest file and sold before session."""
    h = _hist()
    try:
        with open(os.path.join(config.ROOT, "docs", "paper.json"), encoding="utf-8") as fh:
            trades = json.load(fh).get("trades", [])
    except (OSError, ValueError):
        trades = []
    out = {}
    for t in trades:
        t = dict(t, **(t.get("paper") or {}))      # the Rs 50,000 result, also when the risk limits resized or skipped it
        if t.get("kind") == "swing" and t.get("status") == "closed" and str(t.get("signal_date")) > h["to"] \
                and t.get("exit_date") and str(t["exit_date"]) < str(session):
            out.setdefault(t["symbol"], []).append(float(t["net"]))
    return out


def mark(con, picks, session):
    """[pick dicts in model order] -> {symbol: {"star", "top3", "dist_days", "own_hist", "own_n"}}."""
    if not picks:
        return {}
    h, live = _hist()["picks"], _closed_paper(session)
    rows = []
    for i, p in enumerate(picks):
        s = p["symbol"]
        n, tot = h.get(s, [0, 0.0])
        extra = live.get(s, [])
        n, tot = n + len(extra), tot + sum(extra)
        rows.append({"symbol": s, "order": i, "dist_days": dist_days(con, s, session),
                     "own_hist": round(tot / n, 0) if n >= 2 else None, "own_n": n})
    d = pd.DataFrame(rows)
    d["score"] = (d.dist_days.astype(float).rank(pct=True).fillna(0.5)
                  + d.own_hist.astype(float).rank(pct=True).fillna(0.5)) / 2
    d = d.sort_values(["score", "order"], ascending=[False, True]).reset_index(drop=True)
    return {r.symbol: {"star": r.Index < 3, "top3": r.Index + 1 if r.Index < 3 else None,
                       "dist_days": None if pd.isna(r.dist_days) else int(r.dist_days),
                       "own_hist": None if pd.isna(r.own_hist) else r.own_hist, "own_n": int(r.own_n)}
            for r in d.itertuples()}


def _self_check():
    class C:       # 21 closes falling 1% a day on rising volume -> 20 distribution days
        def execute(self, q, a):
            class R:
                def fetchall(self_):
                    return [(100 * 0.99 ** k, 1000 + k) for k in range(21)][::-1]
            return R()
    assert dist_days(C(), "X", "2026-01-01") == 20


_self_check()
