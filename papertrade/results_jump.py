"""Paper test of the lab idea `results_jump_10` (PROMISING, not proven: t 2.09 below the 2.89 hurdle).

The rule: on a quarterly-results day, a stock that rises 4%+ on 2x its usual turnover and closes in the top quarter
of the day's range, while NIFTY is above its 200-day average -> buy at 9:30 the next session, hold 10 sessions,
no stop-loss (the lab tested it without one). Each evening this writes that session's matches; the paper book
(papertrade/book.py) tracks them at Rs 50,000 each.

-> data/picks/rjump-YYYY-MM-DD.json

5-day variant (added 5 Dec 2026, lab scratch test 2017-2026: 806 trades, +0.62% a trade after charges, t 2.11 below
the 3.10 hurdle, 8 of 10 years positive, beat random picks): the SAME picks held 5 sessions, in their own file
-> data/picks/rjump5-YYYY-MM-DD.json, with Telegram alerts for new picks, entries and exits.
"""
import json
import os

from lab import backtest, paper as lab_paper, spec as lab_spec
from warehouse import config

SPEC_ID = "results_jump_10"
HOLD5 = 5
FOOT = "\nPaper trade. Not investment advice."
PICKS = os.path.join(config.DATA, "picks")


def _send(text):
    from optionlab.telegram_alerts import send
    return send(text)


def pick_text(picks, head="📈 RESULTS JUMP · 5-day swing (paper, unproven)"):
    return (head + "\nBuy at 9:30 next session, hold 5 sessions, no stop-loss, ₹50,000 each:\n" + "\n".join(
        "• %s (results day %+.1f%%, close %s)" % (x["symbol"], x["result_ret"] * 100, format(x["ref_close"], ",.2f")) for x in picks) + FOOT)


def sample(log=print):
    """Three SAMPLE messages (new picks, bought, sold) with made-up stocks, through the real alert code."""
    picks = [{"symbol": "SAMPLE1", "ref_close": 512.3, "result_ret": 0.061}, {"symbol": "SAMPLE2", "ref_close": 88.1, "result_ret": 0.045}]
    ok = _send(pick_text(picks, "🧪 SAMPLE · 📈 RESULTS JUMP · 5-day swing (paper, unproven)"))
    t = lambda sym, **k: dict({"symbol": sym, "kind": "results5", "status": "open", "qty": 0, "net": 0.0}, **k)
    alerts({"last_session": "SAMPLE (next session)", "trades": [
        t("SAMPLE1", entry_date="SAMPLE (next session)", entry=518.4, qty=96), t("SAMPLE2", entry_date="SAMPLE (next session)", entry=89.05, qty=561)]}, log)
    alerts({"last_session": "SAMPLE (5 sessions later)", "trades": [
        t("SAMPLE1", status="closed", exit_date="SAMPLE (5 sessions later)", exit=541.2, net=2047.5),
        t("SAMPLE2", status="closed", exit_date="SAMPLE (5 sessions later)", exit=86.4, net=-1612.3)]}, log)
    log("sample results-jump alerts %s" % ("sent" if ok else "NOT sent (no Telegram secrets here)"))


def alerts(book, log=print):
    """Evening Telegram note for the 5-day trades that were entered or closed in the book's last session."""
    day = book.get("last_session")
    ts = [t for t in book.get("trades", []) if t["kind"] == "results5"]
    ins = [t for t in ts if t.get("entry_date") == day]
    outs = [t for t in ts if t["status"] == "closed" and t.get("exit_date") == day]
    if not (ins or outs):
        return 0
    lines = ["📈 RESULTS JUMP · 5-day swing (paper) · %s" % day]
    lines += ["BOUGHT %s at %s (9:30), %d sh, sell after 5 sessions" % (t["symbol"], format(t["entry"], ",.2f"), t["qty"]) for t in ins]
    lines += ["SOLD %s at %s · P&L %s₹%s after charges" % (t["symbol"], format(t["exit"], ",.2f"), "+" if t["net"] >= 0 else "−",
                                                          format(abs(round(t["net"])), ",")) for t in outs]
    ok = _send("\n".join(lines) + FOOT)
    log("results jump 5-day alerts: %d in, %d out%s" % (len(ins), len(outs), "" if ok else " (not sent)"))
    return len(ins) + len(outs)


def run(con, log=print):
    sp = next((s for s in lab_spec.load_ideas()[0] if s["id"] == SPEC_ID), None)
    if sp is None:
        log("results jump: idea %s not found" % SPEC_ID)
        return None
    last, day = lab_paper.today_rows(con)
    hits = backtest.select(day, sp)
    picks = [{"symbol": r.sym_id, "ref_close": round(float(r.adj_close), 2), "stop": None,
              "hold_sessions": int(sp["hold"]), "result_ret": round(float(r.result_ret), 4)}
             for r in hits.sort_values("result_ret", ascending=False).itertuples()]
    doc = {"session": str(last), "rule": sp["name"], "spec": SPEC_ID, "picks": picks}
    os.makedirs(PICKS, exist_ok=True)
    p = os.path.join(PICKS, "rjump-%s.json" % last)
    with open(p + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(p + ".tmp", p)
    doc5 = dict(doc, rule=sp["name"] + ", 5-session hold", spec="results_jump_5", picks=[dict(x, hold_sessions=HOLD5) for x in picks])
    p5 = os.path.join(PICKS, "rjump5-%s.json" % last)
    if picks and not os.path.exists(p5):        # first write of this session: alert the new picks once
        _send(pick_text(picks))
    with open(p5 + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(doc5, fh, indent=1)
    os.replace(p5 + ".tmp", p5)
    log("results jump: %d pick(s) after %s%s" % (len(picks), last,
                                                 (": " + ", ".join(x["symbol"] for x in picks)) if picks else ""))
    return doc


BT_OUT = os.path.join(config.ROOT, "docs", "data", "backtest-rjump5.json")
STAKE = 50000.0


def backtest5(log=print):
    """Every 5-session results-jump trade in the lab dataset (point-in-time top-500, 2017 on), Rs 50,000 each, after
    delivery charges + 0.1% slippage a side -> docs/data/backtest-rjump5.json for the app's Backtest page.
    Prices are split/bonus-adjusted; entry = next session's open, exit = the 5th session's close."""
    from swing import charges
    from warehouse import db
    sp = next(s for s in lab_spec.load_ideas()[0] if s["id"] == SPEC_ID)
    sp = dict(sp, hold=HOLD5)
    df = backtest.load()
    _, tr = backtest.evaluate(df, sp, cost=charges.cnc_round_trip(STAKE))
    ref = df.set_index(["date", "sym_id"])[["entry", "result_ret"]]
    cal = [d for (d,) in db.connect(read_only=True).execute("SELECT date FROM calendar ORDER BY date").fetchall()]
    nxt = {str(a): (str(cal[i + 1]), str(cal[i + HOLD5]) if i + HOLD5 < len(cal) else None) for i, a in enumerate(cal[:-1])}
    rows = []
    for t in tr.sort_values(["date", "sym_id"]).itertuples():
        e, rr = ref.loc[(t.date, t.sym_id)]
        d = str(t.date.date())
        ed, xd = nxt.get(d, (None, None))
        rows.append({"date": d, "symbol": t.sym_id, "industry": t.industry, "result_ret": round(float(rr) * 100, 2),
                     "entry_date": ed, "exit_date": xd, "entry": round(float(e), 2), "exit": round(float(e) * (1 + t.gross), 2),
                     "ret": round(float(t.net) * 100, 3), "pnl": round(float(t.net) * STAKE)})
    pnl = [r["pnl"] for r in rows]
    cum, peak, dd = 0, 0, 0
    for p in pnl:
        cum += p
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    years, stocks = {}, {}
    for r in rows:
        y = years.setdefault(r["date"][:4], {"trades": 0, "won": 0, "net": 0})
        s = stocks.setdefault(r["symbol"], {"symbol": r["symbol"], "trades": 0, "won": 0, "net": 0})
        for a in (y, s):
            a["trades"] += 1
            a["won"] += r["pnl"] > 0
            a["net"] += r["pnl"]
    wins, losses = [p for p in pnl if p > 0], [p for p in pnl if p <= 0]
    doc = {"built": str(config.today_ist()), "rule": "Results jump, 5-session hold", "stake": STAKE,
           "method": "Results day: stock up 4%+ on 2x its usual turnover, closing in the top quarter of the day's range, NIFTY above its "
                     "200-day average. Buy the next session's open, sell the 5th session's close, no stop-loss. 500 most liquid NSE stocks "
                     "of each date (no hindsight), split/bonus-adjusted prices, Rs 50,000 a trade after delivery charges and 0.1% slippage a side.",
           "from": rows[0]["date"], "to": rows[-1]["date"],
           "summary": {"trades": len(rows), "won": len(wins), "win_pct": round(len(wins) / len(rows) * 100, 1), "net": sum(pnl),
                       "avg": round(sum(pnl) / len(rows)), "avg_ret": round(sum(r["ret"] for r in rows) / len(rows), 3),
                       "avg_win": round(sum(wins) / len(wins)) if wins else 0, "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
                       "best": max(pnl), "worst": min(pnl), "max_drawdown": dd, "stocks": len(stocks),
                       "t": 2.11, "hurdle": 3.10, "verdict": "PROMISING (not proven)"},
           "years": [dict(v, year=k) for k, v in sorted(years.items())],
           "stocks": sorted(stocks.values(), key=lambda s: -s["net"]), "trades": rows}
    with open(BT_OUT, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    log("results jump 5-day backtest: %d trades, %d stocks, net Rs %s -> %s" % (len(rows), len(stocks), format(sum(pnl), ","), BT_OUT))
    return doc


if __name__ == "__main__":
    import sys
    if "--sample" in sys.argv:
        sample()
    if "--backtest" in sys.argv:
        backtest5()
