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
STOP5 = 0.07          # stop-loss 7% below the buy price (added 6 Dec 2026 at the user's request; costs return, see backtest5)
PRICE_MAX = 1000      # only stocks priced up to Rs 1,000 on the results day (user request 6 Dec 2026)
FOOT = "\nPaper trade. Not investment advice."
PICKS = os.path.join(config.DATA, "picks")


def _send(text):
    from optionlab.telegram_alerts import send
    return send(text)


def pick_text(picks, head="📈 RESULTS JUMP · 5-day swing (paper, unproven)"):
    return (head + "\nStocks up to ₹1,000. Buy at 9:30 next session, hold 5 sessions, stop-loss 7% below your buy price, ₹50,000 each:\n" + "\n".join(
        "• %s (results day %+.1f%%, close %s)" % (x["symbol"], x["result_ret"] * 100, format(x["ref_close"], ",.2f")) for x in picks) + FOOT)


def sample(log=print):
    """Three SAMPLE messages (new picks, bought, sold) with made-up stocks, through the real alert code."""
    picks = [{"symbol": "SAMPLE1", "ref_close": 512.3, "result_ret": 0.061}, {"symbol": "SAMPLE2", "ref_close": 88.1, "result_ret": 0.045}]
    ok = _send(pick_text(picks, "🧪 SAMPLE · 📈 RESULTS JUMP · 5-day swing (paper, unproven)"))
    t = lambda sym, **k: dict({"symbol": sym, "kind": "results5", "status": "open", "qty": 0, "net": 0.0}, **k)
    alerts({"last_session": "SAMPLE (next session)", "trades": [
        t("SAMPLE1", entry_date="SAMPLE (next session)", entry=518.4, qty=96, sl=482.11),
        t("SAMPLE2", entry_date="SAMPLE (next session)", entry=89.05, qty=561, sl=82.82)]}, log)
    alerts({"last_session": "SAMPLE (5 sessions later)", "trades": [
        t("SAMPLE1", status="closed", exit_date="SAMPLE (5 sessions later)", exit=541.2, net=2047.5, exit_reason="5 sessions done"),
        t("SAMPLE2", status="closed", exit_date="SAMPLE (5 sessions later)", exit=82.82, net=-3592.3, exit_reason="SL hit")]}, log)
    log("sample results-jump alerts %s" % ("sent" if ok else "NOT sent (no Telegram secrets here)"))


def alerts(book, log=print, kind="results5", head="📈 RESULTS JUMP · 5-day swing (paper)"):
    """Evening Telegram note for the 5-day trades of `kind` that were entered or closed in the book's last session."""
    day = book.get("last_session")
    ts = [t for t in book.get("trades", []) if t["kind"] == kind]
    ins = [t for t in ts if t.get("entry_date") == day]
    outs = [t for t in ts if t["status"] == "closed" and t.get("exit_date") == day]
    if not (ins or outs):
        return 0
    lines = ["%s · %s" % (head, day)]
    lines += ["BOUGHT %s at %s (9:30), %d sh, SL %s, sell after 5 sessions" % (
        t["symbol"], format(t["entry"], ",.2f"), t["qty"], format(t["sl"], ",.2f") if t.get("sl") else "none") for t in ins]
    lines += ["SOLD %s at %s%s · P&L %s₹%s after charges" % (
        t["symbol"], format(t["exit"], ",.2f"), " (stop-loss hit)" if str(t.get("exit_reason", "")).startswith(("SL", "entered below")) else "",
        "+" if t["net"] >= 0 else "−", format(abs(round(t["net"])), ",")) for t in outs]
    ok = _send("\n".join(lines) + FOOT)
    log("%s alerts: %d in, %d out%s" % (kind, len(ins), len(outs), "" if ok else " (not sent)"))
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
    doc5 = dict(doc, rule=sp["name"] + ", 5-session hold", spec="results_jump_5", picks=[dict(x, hold_sessions=HOLD5, sl_frac=STOP5) for x in picks if x["ref_close"] <= PRICE_MAX])
    p5 = os.path.join(PICKS, "rjump5-%s.json" % last)
    if doc5["picks"] and not os.path.exists(p5):        # first write of this session: alert the new picks once
        _send(pick_text(doc5["picks"]))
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
    cost = charges.cnc_round_trip(STAKE)
    _, tr = backtest.evaluate(df, sp, cost=cost)
    ref = df.set_index(["date", "sym_id"])[["result_ret", "atr_pct", "adj_low"]]
    # the stock's full daily history (the dataset only has days it was in the top 500)
    con = db.connect(read_only=True)
    bars = {}
    for s, d, o, h, l, c, rc in con.execute("SELECT sym_id, date, adj_open, adj_high, adj_low, adj_close, close FROM eq_daily WHERE sym_id IN (%s) "
                                            "ORDER BY sym_id, date" % ",".join("?" * tr.sym_id.nunique()), sorted(set(tr.sym_id))).fetchall():
        bars.setdefault(s, []).append((str(d), o, l, c, rc))
    trades = []
    for t in tr.sort_values(["date", "sym_id"]).itertuples():
        d = str(t.date.date())
        b = bars[t.sym_id]
        i = next(k for k, x in enumerate(b) if x[0] == d)
        p = [x[:4] for x in b[i + 1:i + 1 + HOLD5]]
        assert len(p) == HOLD5 and abs(p[-1][3] / p[0][1] - 1 - t.gross) < 1e-6, (t.sym_id, d)   # same trade as the lab's
        rr, atr, rlow = ref.loc[(t.date, t.sym_id)]
        trades.append((d, t, p, float(rr), float(atr), float(rlow), float(b[i][4])))

    def walk(p, sl):
        """(exit date, exit price, reason): a session whose low touches the stop exits there, at the open if it gapped below."""
        for k, (dd, o, l, c) in enumerate(p, 1):
            if sl is not None and l <= sl:
                return dd, min(o, sl), "SL hit"
        return p[-1][0], p[-1][3], "%d sessions done" % HOLD5

    def band(name, ts):
        r = [walk(p, p[0][1] * (1 - STOP5))[1] / p[0][1] - 1 - cost for _, _, p, *_ in ts]
        return {"name": name, "trades": len(r), "net": round(sum(r) * STAKE), "win_pct": round(sum(v > 0 for v in r) / len(r) * 100, 1),
                "avg": round(sum(r) / len(r) * STAKE)}
    # price limit: the real (unadjusted) close on the results day, the price the evening pick sees
    prices = [band("All prices", trades), band("Up to ₹%d (used)" % PRICE_MAX, [x for x in trades if x[6] <= PRICE_MAX]),
              band("Above ₹%d" % PRICE_MAX, [x for x in trades if x[6] > PRICE_MAX])]
    trades = [x for x in trades if x[6] <= PRICE_MAX]

    stops = [("No stop-loss", lambda e, a, rl: None), ("3% below buy", lambda e, a, rl: e * 0.97), ("5% below buy", lambda e, a, rl: e * 0.95),
             ("7% below buy (used)", lambda e, a, rl: e * (1 - STOP5)), ("10% below buy", lambda e, a, rl: e * 0.90),
             ("2 ATR below buy", lambda e, a, rl: e * (1 - 2 * a) if a == a else None), ("Results-day low", lambda e, a, rl: rl)]
    compare = []
    for name, f in stops:
        r = [walk(p, f(p[0][1], a, rl))[1] / p[0][1] - 1 - cost for _, _, p, _, a, rl, _ in trades]
        hit = sum(walk(p, f(p[0][1], a, rl))[2] == "SL hit" for _, _, p, _, a, rl, _ in trades)
        yr = {}
        for (d, *_), v in zip(trades, r):
            yr[d[:4]] = yr.get(d[:4], 0) + v * STAKE
        compare.append({"name": name, "net": round(sum(r) * STAKE), "win_pct": round(sum(v > 0 for v in r) / len(r) * 100, 1),
                        "stopped_pct": round(hit / len(r) * 100), "worst": round(min(r) * STAKE), "y2025": round(yr.get("2025", 0)),
                        "years_up": sum(v > 0 for v in yr.values())})
    rows = []
    for d, t, p, rr, _, _, px in trades:
        e = p[0][1]
        xd, x, why = walk(p, e * (1 - STOP5))
        net = x / e - 1 - cost
        rows.append({"date": d, "symbol": t.sym_id, "industry": t.industry, "result_ret": round(rr * 100, 2),
                     "entry_date": p[0][0], "exit_date": xd, "entry": round(e, 2), "price": round(px, 2), "sl": round(e * (1 - STOP5), 2), "exit": round(x, 2),
                     "why": why, "ret": round(net * 100, 3), "pnl": round(net * STAKE)})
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
    sd = sum(((p - sum(pnl) / len(pnl)) ** 2 for p in pnl)) / (len(pnl) - 1)
    doc = {"built": str(config.today_ist()), "rule": "Results jump, 5-session hold, 7% stop-loss", "stake": STAKE, "stop_pct": STOP5,
           "compare": compare, "prices": prices, "price_max": PRICE_MAX,
           "method": "Results day: stock up 4%+ on 2x its usual turnover, closing in the top quarter of the day's range, NIFTY above its "
                     "200-day average. Buy the next session's open, stop-loss 7% below the buy price (a day whose low touches it sells there, "
                     "at the open if it opened below), else sell the 5th session's close. 500 most liquid NSE stocks "
                     "of each date (no hindsight), only stocks that closed at Rs 1,000 or less on the results day, split/bonus-adjusted prices, Rs 50,000 a trade after delivery charges and 0.1% slippage a side.",
           "from": rows[0]["date"], "to": rows[-1]["date"],
           "summary": {"trades": len(rows), "won": len(wins), "win_pct": round(len(wins) / len(rows) * 100, 1), "net": sum(pnl),
                       "avg": round(sum(pnl) / len(rows)), "avg_ret": round(sum(r["ret"] for r in rows) / len(rows), 3),
                       "avg_win": round(sum(wins) / len(wins)) if wins else 0, "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
                       "best": max(pnl), "worst": min(pnl), "max_drawdown": dd, "stocks": len(stocks),
                       "stopped": sum(r["why"] == "SL hit" for r in rows),
                       "t": round(sum(pnl) / len(pnl) / sd ** 0.5 * len(pnl) ** 0.5, 2), "hurdle": 3.10, "verdict": "UNPROVEN"},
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
