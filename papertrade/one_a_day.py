"""Paper test: one stock a day for a 5-session swing (added 6 Dec 2026 at the user's request).

The rule: each evening the swing ranker's 5-day model (data/models/swing/model-h5.txt) scores the top-500 stocks;
the single highest-scored stock priced up to Rs 1,000 that is not on the avoid list (a 3% fall, a bearish marubozu,
a shooting star, a hype rise) is bought at 9:30 the next session and sold at the 5th session's close, with a
stop-loss 7% below the buy price. Rs 50,000 a trade; the paper book (papertrade/book.py) tracks it.

Backtest 2019-2026 (walk-forward predictions, scratch run, not in the lab registry): 1,951 trades, +Rs 2.25 lakh,
+Rs 115 a trade, win 44%, worst fall -Rs 1.5 lakh, 2023/2025/2026 negative. A random stock a day lost ~Rs 4.3 lakh.
UNPROVEN: the ranker beats random but is barely profitable on its own.

-> data/picks/oneaday-YYYY-MM-DD.json
"""
import json
import os

import pandas as pd

from warehouse import config

HOLD, STOP, PRICE_MAX = 5, 0.07, 1000
HEAD = "🎯 ONE STOCK A DAY · 5-day swing (paper, unproven)"
PICKS = os.path.join(config.DATA, "picks")
MODEL = os.path.join(config.DATA, "models", "swing", "model-h5.txt")


def choose(day):
    """The one pick from a scored day (needs columns pred, close, sym_id and the avoid inputs), or None."""
    from swing.model import avoid
    c = day[(day.close <= PRICE_MAX) & ~avoid(day)]
    return None if c.empty else c.nlargest(1, "pred").iloc[0]


def run(con, log=print):
    import lightgbm
    from swing import features
    if not os.path.exists(MODEL):
        log("one a day: no 5-day model (%s)" % MODEL)
        return None
    last = con.execute("SELECT max(date) FROM calendar").fetchone()[0]
    f = features.build(con, start=last - pd.Timedelta(days=10), end=last)
    day = f[pd.to_datetime(f.date) == pd.Timestamp(last)].copy()
    if day.empty:
        log("one a day: no features for %s" % last)
        return None
    day["pred"] = lightgbm.Booster(model_file=MODEL).predict(day[features.FEATURES])
    raw = dict(con.execute("SELECT sym_id, close FROM eq_daily WHERE date = ?", [last]).fetchall())
    day["close"] = day.sym_id.map(raw)
    r = choose(day.dropna(subset=["close"]))
    picks = [] if r is None else [{"symbol": r.sym_id, "industry": r.industry, "ref_close": round(float(r.close), 2), "stop": None,
                                   "sl_frac": STOP, "hold_sessions": HOLD, "score_pct": round(float(r.pred) * 100, 2)}]
    doc = {"session": str(last), "rule": "One stock a day: top 5-day ranker score, up to Rs 1,000, 7% stop, 5 sessions", "picks": picks}
    os.makedirs(PICKS, exist_ok=True)
    p = os.path.join(PICKS, "oneaday-%s.json" % last)
    if picks and not os.path.exists(p):         # first write of this session: send the new pick once
        _send(pick_text(picks[0], last))
    with open(p + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(p + ".tmp", p)
    log("one a day: %s after %s" % (picks[0]["symbol"] if picks else "no pick", last))
    return doc


def _send(text):
    from optionlab.telegram_alerts import send
    return send(text)


def pick_text(x, session):
    return ("%s\nPicked after the close of %s. Buy at 9:30 next session, stop-loss 7%% below your buy price, sell after 5 sessions, ₹50,000:"
            "\n• %s (%s, close ₹%s)\nPaper trade. Not investment advice.") % (HEAD, session, x["symbol"], x.get("industry") or "-", format(x["ref_close"], ",.2f"))


def alerts(book, log=print):
    """Evening BOUGHT / SOLD note for the one-a-day trades (same format as the results-jump 5-day alerts)."""
    from papertrade import results_jump
    return results_jump.alerts(book, log, kind="oneaday", head=HEAD.replace(", unproven", ""))


def _self_check():
    day = pd.DataFrame({"sym_id": ["A", "B", "C", "D"], "pred": [0.9, 0.8, 0.7, 0.1], "close": [1500, 400, 300, 50],
                        "ret_1": [0, -0.05, 0, 0], "body_1": [0, 0, 0, 0], "upper_wick_1": [0, 0, 0, 0], "ret_5": [0, 0, 0, 0]})
    assert choose(day).sym_id == "C"          # A too dear, B fell 5% (avoid), C next best
    assert choose(day[day.sym_id == "A"]) is None
    assert "SSWL" in pick_text({"symbol": "SSWL", "industry": "Services", "ref_close": 548.4}, "2026-11-19")


if __name__ == "__main__":
    _self_check()
    print("self-check ok")
