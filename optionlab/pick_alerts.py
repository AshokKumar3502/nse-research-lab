"""Telegram feed for the PICK OF THE DAY (the instruments of optionlab/nifty_orb.pick_set: from 14 Dec 2026 the 8 stocks, opening volume >= 2x normal). Paper trade, places no order.
The only thing Telegram carries (telegram_alerts.PICK_ONLY). Messages never explain the rule (user's choice, 10 Dec 2026).
Picture cards (optionlab/pick_cards.py, user's choice 12 Dec 2026); only BUY and the result ring, the rest arrive silently.

  9:16           READY: system check and the 8 pick stocks' opening prices
  every minute   BUY card once the pick triggers; HOLDING once it passes the 5-minute check; the result when it closes
  every 30 min   OPEN TRADE card while the pick is open
  10:30, 12:00   NO PICK YET (only if nothing triggered)
  13:00          NO TRADE TODAY once, if nothing triggered
  15:16+         DAY SUMMARY: today's pick and the month so far
What was sent is kept in state/picks/telegram-pick-YYYY-MM-DD.json so a restarted job does not repeat it.
"""
import datetime as dt
import glob
import json
import os

from warehouse import config

from . import nifty_orb as orb
from . import telegram_alerts as tg

FOOT = "Paper trade, 1 lot. Not investment advice."
UPDATE_MIN = 30
WAIT_AT = ("10:30", "12:00")


def _state(day):
    p = os.path.join(tg.STATE, "telegram-pick-%s.json" % day)
    try:
        with open(p, encoding="utf-8") as fh:
            return p, json.load(fh)
    except (OSError, ValueError):
        return p, {"sent": [], "last": None}


def _save(p, st):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(st, fh)


def _on():
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def _send(text, silent=False):
    return tg.send(text, pick=True, silent=silent)


def _post(make, caption, text, silent):
    """A picture card with a one-line caption; plain text if it cannot be drawn or sent."""
    try:
        if tg.send_photo(make(), caption, pick=True, silent=silent):
            return True
    except Exception:     # noqa: BLE001  (no Pillow, bad data)
        pass
    return _send(text, silent)


def _rs(x):
    return ("+" if x > 0 else "−" if x < 0 else "") + "₹" + format(abs(round(x)), ",")


def morning_check(log=print):
    """9:16: the READY card, with the watchlist's opening prices."""
    from . import pick_cards as pc
    now = dt.datetime.now(config.IST)
    day = now.date()
    p, st = _state(day)
    if "check" in st["sent"] or not _on():
        return False
    rows = []
    for ix in orb.pick_set(day):
        try:
            b = orb.candles(orb.INDEXES[ix]["key"], day)
        except Exception:     # noqa: BLE001
            b = []
        rows.append((tg.NAMES.get(ix, ix), b[0][1] if b else None))
    got = sum(v is not None for _, v in rows)
    stamp = now.strftime("%H:%M")
    if got:
        ok = _post(lambda: pc.ready(rows, stamp), "READY · %s · %d stocks watched" % (stamp, len(rows)),
                   "READY %s: system OK, prices arriving (%d of %d). Pick alert from 09:45.\n%s" % (stamp, got, len(rows), FOOT), True)
    else:
        ok = _send("⚠️ %s system check: job running and Telegram OK, but NO prices yet (holiday or feed problem).\n%s" % (stamp, FOOT))
    if ok:
        st["sent"].append("check")
        _save(p, st)
    log("telegram: 9:16 check %s" % ("sent" if ok else "NOT sent"))
    return ok


def _pick(docs):
    day = next((d["day"] for d in docs if d.get("day")), None)
    best = orb.pick_of_day(day) if day else None
    return next((d for d in docs if d.get("index") == best and d.get("status") in ("open", "closed")), None)


def check5_due(pk):
    """True once the 5-minute check's candle has closed (entry minute + 5, closed one minute later) and the trade is held."""
    if str(pk.get("day")) < str(orb.EARLY_FROM) or not pk.get("entry_at") or not pk.get("last_at"):
        return False
    t = dt.datetime.fromisoformat(pk["entry_at"]) + dt.timedelta(minutes=orb.EARLY_MIN + 1)
    return pk["status"] == "open" and pk["last_at"] >= t.strftime("%Y-%m-%d %H:%M")


def month_so_far(day):
    """(trades, wins, net) of the pick of the day from the 1st of day's month to day."""
    n = w = 0
    net = 0.0
    seen = set()
    for f in sorted(glob.glob(os.path.join(orb.PICKS, "option-*-%s-*.json" % str(day)[:7]))):
        d0 = os.path.basename(f)[-15:-5]
        if d0 > str(day) or d0 in seen:
            continue
        seen.add(d0)
        best = orb.pick_of_day(d0)
        if not best:
            continue
        try:
            with open(orb._path(d0, best), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if d.get("status") == "closed" and d.get("net") is not None:
            n, w, net = n + 1, w + (d["net"] > 0), net + d["net"]
    return n, w, net


def update(docs, log=print, ten_min=False):
    """Call every minute (BUY, HOLDING, result, waiting / no trade, summary) and every 10 minutes (ten_min: OPEN TRADE)."""
    from . import pick_cards as pc
    if not _on() or not docs:
        return 0
    now = dt.datetime.now(config.IST)
    if now.time() < dt.time(9, 45):
        return 0
    day = next((d["day"] for d in docs if d.get("day")), now.date().isoformat())
    p, st = _state(day)
    hm = now.strftime("%H:%M")
    n = 0
    pk = _pick(docs)
    if pk is not None and "entry" not in st["sent"]:
        sl = ("₹%s" % pk["sl_option"]) if pk.get("sl_option") else "range"
        text = "🎯 BUY %s (expiry %s)\nBuy ₹%s at %s · stop-loss %s · 1 lot (%d qty)\n%s" % (
            pk["symbol"], pk["expiry"], pk["entry"], pk["entry_at"][11:], sl, pk.get("lot") or 0, FOOT)
        if _post(lambda: pc.buy(pk), "🎯 BUY %s at ₹%s · %s" % (pk["symbol"], pk["entry"], pk["entry_at"][11:16]), text, False):
            st["sent"].append("entry")
            st["last"] = now.isoformat(timespec="seconds")      # the first OPEN TRADE card comes 30 minutes later
            n += 1
    if pk is not None and "entry" in st["sent"] and "check5" not in st["sent"] and check5_due(pk):
        text = "✅ %s · 5-MIN CHECK PASSED · %s holding · ₹%s → ₹%s\n%s" % (pk["last_at"][11:], pk["symbol"], pk["entry"], pk["last"], FOOT)
        if _post(lambda: pc.holding(pk), "✅ 5-MIN CHECK PASSED · %s stays open" % pk["symbol"], text, True):
            st["sent"].append("check5")
            n += 1
    if pk is not None and pk["status"] == "closed" and "result" not in st["sent"]:
        c = dict(pk, reason=orb.neutral_why(pk.get("why")))
        res = "PROFIT" if pk["net"] > 0 else "LOSS"
        text = "🏁 CLOSED · %s %s\nBought ₹%s at %s → sold ₹%s at %s (%s)\nNet %s after ₹%s charges\n%s" % (
            res, pk["symbol"], pk["entry"], pk["entry_at"][11:], pk["exit"], pk["exit_at"][11:], c["reason"], _rs(pk["net"]),
            format(pk["charges"], ",.0f"), FOOT)
        failed = str(pk.get("why") or "").startswith("5-min")
        if failed:
            text = "❌ 5-MIN CHECK FAILED · %s closed at %s\nReason: option below the buy price 5 minutes after entry\nBought ₹%s → sold ₹%s · net %s\n%s" % (
                pk["symbol"], pk["exit_at"][11:], pk["entry"], pk["exit"], _rs(pk["net"]), FOOT)
        if _post((lambda: pc.check_failed(c)) if failed else (lambda: pc.result(c)),
                 ("❌ 5-MIN CHECK FAILED · %s closed · net %s" if failed else "🏁 " + res + " %s · net %s") % (pk["symbol"], _rs(pk["net"])), text, False):
            st["sent"].append("result")
            n += 1
    if ten_min and pk is not None and pk["status"] == "open" and "entry" in st["sent"] and \
            (not st.get("last") or (now - dt.datetime.fromisoformat(st["last"])).total_seconds() >= (UPDATE_MIN - 0.5) * 60):
        text = "📊 OPEN %s · %s · ₹%s → ₹%s · P&L %s (before charges)\n%s" % (
            pk["last_at"][11:], pk["symbol"], pk["entry"], pk["last"], _rs(pk["gross"]), FOOT)
        if _post(lambda: pc.update(pk), "OPEN TRADE · %s · %s" % (pk["symbol"], _rs(pk["gross"])), text, True):
            st["last"] = now.isoformat(timespec="seconds")
            n += 1
    if pk is None:
        due = [t for t in WAIT_AT if hm >= t and "wait" + t not in st["sent"]]
        if due and now.time() < dt.time(13, 0):
            for t in due:                         # a restarted job sends only one card for both
                st["sent"].append("wait" + t)
            if _post(lambda: pc.waiting(hm), "NO PICK YET · %s" % hm, "⏳ %s · No pick yet. Last possible entry 13:00.\n%s" % (hm, FOOT), True):
                n += 1
        elif now.time() >= dt.time(13, 1) and "nopick" not in st["sent"]:
            if _post(lambda: pc.no_trade(hm), "NO TRADE TODAY", "⚪ No trade today: nothing confirmed by 13:00.\n" + FOOT, True):
                st["sent"].append("nopick")
                n += 1
    if now.time() >= dt.time(15, 16) and "summary" not in st["sent"] and (pk is None or pk["status"] == "closed"):
        m = month_so_far(day)
        pick = (pk["symbol"], pk["net"], orb.neutral_why(pk.get("why"))) if pk is not None else None
        label = dt.date.fromisoformat(str(day)).strftime("%a %d %b")
        text = "📋 DAY SUMMARY %s\n%s\nMonth so far: %d trades · %d wins · %s\n%s" % (
            label, ("Pick %s · %s" % (pick[0], _rs(pick[1]))) if pick else "No trade today", m[0], m[1], _rs(m[2]), FOOT)
        if _post(lambda: pc.summary(label, pick, m), "DAY SUMMARY · %s" % label, text, True):
            st["sent"].append("summary")
            n += 1
    _save(p, st)
    if n:
        log("telegram pick feed: %d message(s)" % n)
    return n


if __name__ == "__main__":     # python -m optionlab.pick_alerts --sample : the cards with made-up numbers, marked SAMPLE
    import sys
    if "--sample" in sys.argv:
        from . import pick_cards as pc
        _send("SAMPLE (made-up numbers): the PICK OF THE DAY cards, in the order they arrive. Only BUY and CLOSED ring.", True)
        rows = [("NIFTY 50", 25700), ("SENSEX", 83800), ("BANKNIFTY", 63900), ("BSE Ltd", 4030), ("Laurus Labs", 2715), ("PNB", 100.85),
                ("Adani Ent", 2470), ("Godrej Prop", 1840), ("ABB", 7410), ("REC Ltd", 291.5), ("Dixon", 12650)]
        d = {"day": "2026-12-14", "index": "PNB", "symbol": "PNB 101 CE", "side": "CE", "strike": 101, "expiry": "2026-12-29", "lot": 8000,
             "entry": 3.2, "entry_at": "2026-12-14 10:04", "sl_option": 2.55, "status": "open", "targets": [3.52, 3.84, 4.16],
             "last": 3.31, "last_at": "2026-12-14 10:10", "gross": 880.0}
        steps = [(lambda: pc.ready(rows, "09:16"), "SAMPLE · READY · 09:16 · 8 stocks watched", True),
                 (lambda: pc.waiting("10:30"), "SAMPLE · NO PICK YET · 10:30", True),
                 (lambda: pc.buy(d), "SAMPLE · 🎯 BUY PNB 101 CE at ₹3.2 · 10:04", False),
                 (lambda: pc.holding(d), "SAMPLE · ✅ 5-MIN CHECK PASSED · PNB 101 CE stays open", True),
                 (lambda: pc.update(dict(d, last=3.62, last_at="2026-12-14 10:40")), "SAMPLE · OPEN TRADE · PNB 101 CE · +₹3,360", True),
                 (lambda: pc.result(dict(d, status="closed", exit=4.16, exit_at="2026-12-14 11:38", net=7560, charges=120, reason="Target hit")),
                  "SAMPLE · 🏁 PROFIT PNB 101 CE · net +₹7,560", False),
                 (lambda: pc.check_failed(dict(d, status="closed", exit=3.05, exit_at="2026-12-14 10:10", net=-1310, charges=110)),
                  "SAMPLE (another day) · ❌ 5-MIN CHECK FAILED · PNB 101 CE closed · net −₹1,310", True),
                 (lambda: pc.no_trade("13:00"), "SAMPLE · NO TRADE TODAY (a day with no pick)", True),
                 (lambda: pc.summary("Mon 14 Dec", ("PNB 101 CE", 7560, "Target hit"), (8, 5, 12400)), "SAMPLE · DAY SUMMARY · Mon 14 Dec", True)]
        ok = all([tg.send_photo(make(), cap, pick=True, silent=silent) for make, cap, silent in steps])
        print("sent" if ok else "NOT sent")
        sys.exit(0 if ok else 1)
