"""Evening swing scan (after the warehouse sync, ~18:30 IST): ranks the liquid universe with the saved
model and writes data/picks/swing-YYYY-MM-DD.json with a full plan per name: entry at tomorrow's
open (reference: today's close), the 2-ATR stop, shares for the given capital under the portfolio
rules, the industry, the regime exposure, and the walk-forward verdict.

Promotion gate: unless the validation report gave the model an EDGE verdict, the file says PAPER
ONLY. The proven rules (sector leaders, results jump) are listed beside the model so they can be
compared live. Nothing here places an order.
"""
import datetime
import json
import os

import pandas as pd

from warehouse import config

from . import features, model, portfolio


TESTED = "model_top/close"
PER_CAPITAL = 100000.0          # sizes are per Rs 1 lakh of capital (your own capital never goes on the site)


def run(con, hold=10, k=10, capital=portfolio.CAPITAL, log=print):
    mdir = os.path.join(config.DATA, model.MODEL_DIR_NAME)
    mpath = os.path.join(mdir, "model-h%d.txt" % hold)
    if not os.path.exists(mpath):
        raise SystemExit("no swing model: run python -m swing validate first")
    with open(os.path.join(mdir, "report-h%d.json" % hold), encoding="utf-8") as fh:
        rep = json.load(fh)
    last = con.execute("SELECT max(date) FROM calendar").fetchone()[0]
    start = last - datetime.timedelta(days=10)
    f = features.build(con, start=start, end=last)
    day = f[f.date == pd.Timestamp(last).date()].copy() if not f.empty else f
    if day.empty:
        day = f[pd.to_datetime(f.date) == pd.Timestamp(last)].copy()
    import lightgbm
    day["pred"] = lightgbm.Booster(model_file=mpath).predict(day[features.FEATURES])
    expo = portfolio.exposure(day.iloc[0])
    slots = int(round(k * expo))
    held = {}
    plan = []
    per = PER_CAPITAL / max(k, 1)            # equal weight: the tested set-up holds k names
    for r in day[day.pred > 0].sort_values("pred", ascending=False).itertuples():
        if len(plan) >= max(slots, 0):
            break
        if held.get(r.industry, 0) >= portfolio.MAX_PER_INDUSTRY and r.industry != "UNKNOWN":
            continue
        held[r.industry] = held.get(r.industry, 0) + 1
        stop = r.adj_close * (1 - portfolio.STOP_ATR * r.atr_pct)
        qty = int(per // r.adj_close)
        plan.append({"symbol": r.sym_id, "industry": r.industry, "score_pct": round(float(r.pred) * 100, 2),
                     "ref_close": round(float(r.adj_close), 2), "stop": round(float(stop), 2),
                     "stop_pct": round(-portfolio.STOP_ATR * float(r.atr_pct) * 100, 2), "use_stop": False,
                     "shares_per_lakh": qty, "value_per_lakh": round(qty * float(r.adj_close)),
                     "hold_sessions": hold, "ret_20_pct": round(float(r.ret_20) * 100, 1),
                     "rs_industry_20_pct": round(float(r.rs_industry_20) * 100, 1) if pd.notna(r.rs_industry_20) else None})
    from . import star
    marks = star.mark(con, plan, last)       # the top-3 stars (a paper test): distribution days + own past picks
    for p_ in plan:
        p_.update(marks.get(p_["symbol"], {}))
    rules = {"sector_leaders": [x for x in model.picks(day.assign(pred=day.pred), "rule_sector_leaders", 5).sym_id],
             "results_jump": list(day[(day.days_since_result == 0) & (day.result_ret >= 0.04)
                                      & (day.result_turn_mult >= 2) & (day.result_close_loc >= 0.75)
                                      & (day.nifty_above_ma200 == 1)].sym_id)}
    # the tested rule that passed: top k, buy at the next open, sell at the close of the hold-th session
    strat = rep["strategies"].get(TESTED, {})
    rv_path = os.path.join(mdir, "review-h%d.json" % hold)
    review = {}
    if os.path.exists(rv_path):
        with open(rv_path, encoding="utf-8") as fh:
            review = json.load(fh)
    # validated only when the walk-forward found an edge AND the skeptic review kept it
    validated = strat.get("verdict") == "EDGE" and review.get("verdict") == "KEEP"
    doc = {"session": str(last), "made_at": datetime.datetime.now(config.IST).strftime("%Y-%m-%d %H:%M IST"),
           "status": "VALIDATED" if validated else (
               "PAPER ONLY: skeptic review %s (%s)" % (review.get("verdict", "not run"), ", ".join(review.get("problems", [])))
               if strat.get("verdict") == "EDGE" else "PAPER ONLY: the walk-forward test has not shown an edge"),
           "review": {k: review.get(k) for k in ("verdict", "problems", "mean_pct", "t_offset0")},
           "regime": {"nifty_above_ma200": bool(day.nifty_above_ma200.iloc[0] == 1),
                      "breadth_ma50_pct": round(float(day.breadth_ma50.iloc[0]) * 100, 1), "exposure": expo},
           "model_backtest": {k_: strat.get(k_) for k_ in ("mean_pct", "t", "win_days_pct", "verdict", "years")},
           "tested_rule": "Buy at the next open, sell at the close of the %dth session. The 2-ATR stop is "
                          "shown for reference only: in the test it lowered results (%+.2f%% vs %+.2f%% a period)." % (
                              hold, (rep["strategies"].get("model_top/stop") or {}).get("mean_pct") or 0,
                              strat.get("mean_pct") or 0),
           "per_capital": PER_CAPITAL, "picks": plan, "rules_today": rules, "universe": int(len(day))}
    from monitor import killswitch
    why = killswitch.blocked("swing_model")
    if why:
        doc["blocked"] = why
        doc["picks"] = []
        doc["status"] = why
        log("scan: swing_model is %s - no picks published" % why)
    out = os.path.join(config.DATA, "picks")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "swing-%s.json" % last)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, default=str)
    doc["path"] = path
    return doc


# ONE SWING ALERT A DAY (user's choice, 17 Dec 2026): after the evening scan, one Telegram message with the day's best
# stock = the #1 star (distribution days + own past picks, swing/star.py), else the model's top pick. Paper only.
def best(picks):
    return next((p for p in picks if p.get("top3") == 1), picks[0] if picks else None)


def alert_text(p, session, low20):
    stop = ("exit early if a day closes below the 20-day low ₹%s (sold at the next open)" % format(low20, ",.2f")) if low20 else "no stop level known"
    return ("📈 SWING STOCK OF THE DAY · %s\n%s · close ₹%s on %s\nBuy at 9:30 next session (paper, ₹50,000). Hold %d sessions, "
            "sell at the %dth close; %s.\nPicked as the best of today's %s list. Paper trade. Not investment advice."
            % (p["symbol"], p.get("industry") or "-", format(p["ref_close"], ",.2f"), session, p.get("hold_sessions", 10),
               p.get("hold_sessions", 10), stop, "★ star" if p.get("top3") == 1 else "model"))


assert best([{"symbol": "A"}, {"symbol": "B", "top3": 1}])["symbol"] == "B" and best([{"symbol": "A"}])["symbol"] == "A" and best([]) is None
assert "below the 20-day low ₹1,234.50" in alert_text({"symbol": "X", "ref_close": 1300.0, "hold_sessions": 10}, "2026-12-18", 1234.5)


def halt_note():
    """A line for the card while the risk limits stop new paper trades (research/risk_desk.py), else ""."""
    try:
        from papertrade.book import _previous
        from research import risk_desk
        mult, dd = risk_desk.book_state(list(_previous().values()), "9999", risk_desk.limits())
        return "\n⛔ NOT bought in the paper book: the account is %.1f%% below its peak (limit 10%%)." % (100 * dd) if mult == 0 else ""
    except Exception:          # noqa: BLE001 - the card must still go out
        return ""


def send_alert(p, session, low20, test=False):
    """The teal swing card with the text as its caption; plain text if Pillow or the photo upload fails."""
    from optionlab.telegram_alerts import send, send_photo
    text = ("🧪 TEST (sample numbers)\n" if test else "") + alert_text(p, session, low20) + halt_note()
    try:
        from optionlab import pick_cards
        if send_photo(pick_cards.swing(p, session, low20, test), text, pick=True):
            return True
    except Exception:          # noqa: BLE001 - the text alert must still go out
        pass
    return send(text, pick=True)


def alert(con, doc, log=print):
    """Send the day's one swing alert once (a marker file per session stops repeats). False if nothing was sent."""
    p = best(doc.get("picks") or [])
    if p is None:
        log("swing alert: no picks today")
        return False
    mark = os.path.join(config.DATA, "picks", "swing-alert-%s.sent" % doc["session"])
    if os.path.exists(mark):
        return False
    from papertrade.book import _break_level
    session = datetime.date.fromisoformat(doc["session"])
    if not send_alert(p, doc["session"], _break_level(con, p, "swing", session)):
        log("swing alert: Telegram not sent")
        return False
    os.makedirs(os.path.dirname(mark), exist_ok=True)
    open(mark, "w").close()
    log("swing alert: %s sent" % p["symbol"])
    return True


def morning_alert(con, log=print):
    """9:16: the pick card for the newest swing list (made last evening), before the 9:30 paper buy (user's choice, 17 Dec)."""
    import glob
    files = sorted(glob.glob(os.path.join(config.DATA, "picks", "swing-2*.json")))
    if not files:
        log("swing alert: no swing list yet")
        return False
    with open(files[-1], encoding="utf-8") as fh:
        return alert(con, json.load(fh), log=log)


def _best_trades(trades):
    """The stock-of-the-day trade of each swing list (same rule as best())."""
    by = {}
    for t in sorted((t for t in trades if t.get("kind") == "swing"), key=lambda t: (t["signal_date"], t.get("rank") or 0)):
        by.setdefault(t["signal_date"], []).append(t)
    return [best(ts) for _, ts in sorted(by.items())]


def status_rows(trades, day):
    """Rows for the EOD card: every stock-of-the-day pick still open, plus those sold on `day`. Open P&L is before the
    sell charges, sold P&L after all charges (as in the paper book)."""
    rows = []
    for t in _best_trades(trades):
        sold = t["status"] == "closed" and t.get("exit_date") == day
        if not (t["status"] == "open" or sold) or not t.get("entry"):
            continue
        n, pnl, last = len(t.get("marks") or []), (t["net"] if sold else t["gross"]), t.get("last") or t["entry"]
        pick = datetime.date.fromisoformat(t["signal_date"]).strftime("%d %b")
        sub = ("SOLD today · day %d · %s" % (n, t.get("exit_reason") or "") if sold
               else "Day %d of %d · picked %s" % (n, t.get("hold", 10), pick))
        rows.append({"symbol": t["symbol"], "sub": sub, "sold": sold, "pnl": pnl, "entry": t["entry"], "last": last,
                     "pct": pnl / (t["entry"] * t["qty"]) * 100 if t.get("qty") else 0.0, "day": n})
    return sorted(rows, key=lambda r: r["day"])     # newest pick (day 1) first


_T = [{"kind": "swing", "signal_date": "2026-12-10", "rank": 1, "symbol": "A", "status": "open", "entry": 100.0, "qty": 500,
       "gross": 1000.0, "net": 900.0, "last": 102.0, "marks": [{}, {}], "hold": 10},
      {"kind": "swing", "signal_date": "2026-12-10", "rank": 2, "symbol": "B", "top3": 1, "status": "closed", "exit_date": "2026-12-12",
       "exit_reason": "SL hit", "entry": 50.0, "qty": 1000, "gross": -2000.0, "net": -2100.0, "last": 48.0, "marks": [{}, {}, {}]},
      {"kind": "swing", "signal_date": "2026-12-11", "rank": 1, "symbol": "C", "status": "open", "entry": 10.0, "qty": 5000,
       "gross": 500.0, "net": 450.0, "last": 10.1, "marks": [{}], "hold": 10}]
assert [(r["symbol"], r["pnl"], r["sold"]) for r in status_rows(_T, "2026-12-12")] == [("C", 500.0, False), ("B", -2100.0, True)]
assert [r["symbol"] for r in status_rows(_T, "2026-12-13")] == ["C"]


def status_alert(book, day, log=print):
    """EOD: one teal card with the day-wise P&L of every stock-of-the-day pick, once per session."""
    rows = status_rows(book.get("trades") or [], day)
    if not rows:
        log("swing status: nothing held")
        return False
    mark = os.path.join(config.DATA, "picks", "swing-status-%s.sent" % day)
    if os.path.exists(mark):
        return False
    held = [t for t in book["trades"] if t.get("kind") == "swing" and t["status"] == "open"]
    others = (len(held), sum(t["gross"] for t in held))
    from optionlab.telegram_alerts import send, send_photo
    text = "📊 SWING EOD STATUS · %s\n" % day + "\n".join(
        "%s · %s · %s%s (%+.1f%%)" % (r["symbol"], r["sub"], "+" if r["pnl"] >= 0 else "−", format(abs(round(r["pnl"])), ","), r["pct"])
        for r in rows) + "\nTotal %+d. Paper trade. Not investment advice." % round(sum(r["pnl"] for r in rows))
    ok = False
    try:
        from optionlab import pick_cards
        ok = send_photo(pick_cards.swing_status(rows, day, others), text, pick=True)
    except Exception:          # noqa: BLE001 - the text must still go out
        pass
    if not (ok or send(text, pick=True)):
        log("swing status: Telegram not sent")
        return False
    os.makedirs(os.path.dirname(mark), exist_ok=True)
    open(mark, "w").close()
    log("swing status: %d stocks sent" % len(rows))
    return True
