"""Telegram feed for the PICK OF THE DAY (the instruments of optionlab/nifty_orb.pick_set: 11 from 14 Dec 2026). Paper trade, places no order.
The only thing Telegram carries (telegram_alerts.PICK_ONLY). Messages never explain the rule (user's choice, 10 Dec 2026).

  9:16     system check: the GitHub job is running, Upstox prices arrive, Telegram works; the day's watchlist
  9:45+    every minute: the pick's ENTRY card once it triggers, "5-min check passed" once it is still held after the
           5-minute check (from 14 Dec 2026), and its result card when it closes
  9:45+    every 10 minutes: "no pick triggered yet", or the pick's P&L while it is open
  13:00    "no pick today" once, if nothing triggered
What was sent is kept in state/picks/telegram-pick-YYYY-MM-DD.json so a restarted job does not repeat it.
"""
import datetime as dt
import json
import os

from warehouse import config

from . import nifty_orb as orb
from . import telegram_alerts as tg

FOOT = "Paper trade, 1 lot. Not investment advice."
HIDE = ("vol_ratio", "vol_ok", "wide_ratio", "slots_used", "take", "priority", "poke", "pick_ok", "or_rvol", "flow")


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


def _send(text):
    return tg.send(text, pick=True)


def _card(event, doc, caption, text):
    """The colour card (without the rule's checks) with a caption; plain text if it cannot be drawn or sent."""
    try:
        from .telegram_cards import card
        if tg.send_photo(card(event, {k: v for k, v in doc.items() if k not in HIDE}), caption + "\n" + FOOT, pick=True):
            return True
    except Exception:     # noqa: BLE001  (no Pillow, bad data)
        pass
    return _send(text)


def morning_check(log=print):
    """9:16: one message saying the automation works, with the watchlist's opening prices."""
    now = dt.datetime.now(config.IST)
    day = now.date()
    p, st = _state(day)
    if "check" in st["sent"] or not _on():
        return False
    rows, got = [], 0
    for ix in orb.pick_set(day):
        try:
            b = orb.candles(orb.INDEXES[ix]["key"], day)
        except Exception:     # noqa: BLE001
            b = []
        got += bool(b)
        rows.append("• %s: %s" % (tg.NAMES.get(ix, ix), ("open %s" % format(b[0][1], ",.2f")) if b else "no price yet"))
    if got:
        head = "✅ %s system check: GitHub job running, prices arriving (%d of %d), Telegram OK." % (now.strftime("%H:%M"), got, len(rows))
    else:
        head = "⚠️ %s system check: GitHub job running and Telegram OK, but NO prices yet (holiday or feed problem)." % now.strftime("%H:%M")
    ok = _send("%s\n\n🎯 Today's watchlist:\n%s\n\nUpdates every 10 minutes from 9:45.\n%s" % (head, "\n".join(rows), FOOT))
    if ok:
        st["sent"].append("check")
        _save(p, st)
    log("telegram: 9:16 check %s" % ("sent" if ok else "NOT sent"))
    return ok


def _pick(docs):
    day = next((d["day"] for d in docs if d.get("day")), None)
    best = orb.pick_of_day(day) if day else None
    return next((d for d in docs if d.get("index") == best and d.get("status") in ("open", "closed")), None)


def _ticks(pk):
    m = pk.get("nifty_move")
    return "NIFTY %s · before 10:00 %s" % ("✓" if m is not None and m > orb.PICK_MKT else "✗", "✓" if pk.get("early") else "✗")


def check5_due(pk):
    """True once the 5-minute check's candle has closed (entry minute + 5, closed one minute later) and the trade is held."""
    if str(pk.get("day")) < str(orb.EARLY_FROM) or not pk.get("entry_at") or not pk.get("last_at"):
        return False
    t = dt.datetime.fromisoformat(pk["entry_at"]) + dt.timedelta(minutes=orb.EARLY_MIN + 1)
    return pk["status"] == "open" and pk["last_at"] >= t.strftime("%Y-%m-%d %H:%M")


def update(docs, log=print, ten_min=False):
    """Call every minute (the pick's entry and result) and every 10 minutes (ten_min=True: no-pick / P&L)."""
    if not _on() or not docs:
        return 0
    now = dt.datetime.now(config.IST)
    if now.time() < dt.time(9, 45):
        return 0
    day = next((d["day"] for d in docs if d.get("day")), now.date().isoformat())
    p, st = _state(day)
    n = 0
    pk = _pick(docs)
    if pk is not None and "entry" not in st["sent"]:
        sl = ("Rs %s" % pk["sl_option"]) if pk.get("sl_option") else "range"
        text = "🎯 PICK OF THE DAY: BUY %s (expiry %s)\nEntry Rs %s at %s · 1 lot (%d qty) · capital about Rs %s\nStop-loss %s\nTargets %s\n%s\n%s" % (
            pk["symbol"], pk["expiry"], pk["entry"], pk["entry_at"][11:], pk.get("lot") or 0,
            format(round(pk["entry"] * (pk.get("lot") or 0)), ","), sl, tg._tline(pk), _ticks(pk), FOOT)
        if _card("entry", pk, "🎯 PICK OF THE DAY: BUY %s at Rs %s (%s) · %s" % (pk["symbol"], pk["entry"], pk["entry_at"][11:], _ticks(pk)), text):
            st["sent"].append("entry")
            n += 1
    if pk is not None and pk["status"] == "open" and "entry" in st["sent"] and "check5" not in st["sent"] and check5_due(pk):
        text = "✅ %s · 5-min check passed: %s holding\nEntry Rs %s at %s → now Rs %s\n%s" % (
            pk["last_at"][11:], pk["symbol"], pk["entry"], pk["entry_at"][11:], pk["last"], FOOT)
        if _send(text):
            st["sent"].append("check5")
            n += 1
    if pk is not None and pk["status"] == "closed" and "result" not in st["sent"]:
        text = "🎯 PICK CLOSED: %s %s\nEntry Rs %s at %s, exit Rs %s at %s (%s)\nNet P&L %s for 1 lot after Rs %s charges\n%s" % (
            "PROFIT" if pk["net"] > 0 else "LOSS", pk["symbol"], pk["entry"], pk["entry_at"][11:], pk["exit"], pk["exit_at"][11:],
            orb.neutral_why(pk.get("why")), tg._rs(pk["net"]), format(pk["charges"], ",.0f"), FOOT)
        if _card("exit", pk, "🎯 PICK CLOSED: %s %s · net %s" % ("PROFIT" if pk["net"] > 0 else "LOSS", pk["symbol"], tg._rs(pk["net"])), text):
            st["sent"].append("result")
            n += 1
    if ten_min and (not st.get("last") or (now - dt.datetime.fromisoformat(st["last"])).total_seconds() >= 9.5 * 60):
        text = None
        if pk is not None and pk["status"] == "open":
            text = "🎯 PICK P&L %s · %s\nEntry Rs %s at %s → now Rs %s\nP&L %s (1 lot, before charges)\nStop-loss %s · targets %s\n%s" % (
                pk["last_at"][11:], pk["symbol"], pk["entry"], pk["entry_at"][11:], pk["last"], tg._rs(pk["gross"]),
                ("Rs %s" % pk["sl_option"]) if pk.get("sl_option") else "range", tg._tline(pk), FOOT)
        elif pk is None and now.time() < dt.time(13, 1):
            text = "⏳ %s · No pick triggered yet.\n%s" % (now.strftime("%H:%M"), FOOT)
        elif pk is None and "nopick" not in st["sent"]:
            text = "No pick today: nothing triggered by 13:00.\n" + FOOT
            st["sent"].append("nopick")
        if text and _send(text):
            st["last"] = now.isoformat(timespec="seconds")
            n += 1
    _save(p, st)
    if n:
        log("telegram pick feed: %d message(s)" % n)
    return n


if __name__ == "__main__":     # python -m optionlab.pick_alerts --sample : the feed with made-up numbers, marked SAMPLE
    import sys
    if "--sample" in sys.argv:
        _send("SAMPLE (made-up numbers): the PICK OF THE DAY feed, in order. 1) 9:16 check  2) 'no pick triggered yet' "
              "every 10 min  3) the pick  4) 5-min check passed  5) its P&L every 10 min  6) the result.")
        ok = _send("✅ 09:16 system check: GitHub job running, prices arriving (11 of 11), Telegram OK.\n\n🎯 Today's watchlist:\n"
                   "• NIFTY 50: open 25,700.00\n• SENSEX: open 83,800.00\n• BANKNIFTY: open 63,900.00\n• BSE Ltd: open 4,030.00\n"
                   "• Laurus Labs: open 2,715.00\n• PNB: open 100.85\n• Adani Ent: open 2,470.00\n• Godrej Prop: open 1,840.00\n"
                   "• ABB: open 7,410.00\n• REC Ltd: open 291.50\n• Dixon: open 12,650.00\n\nUpdates every 10 minutes from 9:45.\n" + FOOT)
        ok &= _send("⏳ 09:55 · No pick triggered yet.\n" + FOOT)
        d = {"day": "SAMPLE", "index": "PNB", "range_high": 101.0, "range_low": 99.6, "symbol": "PNB 101 CE", "side": "CE",
             "strike": 101, "expiry": "2026-12-29", "lot": 8000, "entry": 3.2, "entry_at": "2026-12-11 10:04",
             "sl_option": 2.55, "sl_index": 99.6, "status": "open", "take": True, "pick": True, "vol_ratio": 3.3,
             "nifty_move": 0.21, "early": False, "targets": [3.52, 3.84, 4.16], "target_hits": [], "last": 3.2,
             "last_at": "2026-12-11 10:04", "gross": 0.0}
        ok &= _card("entry", d, "🎯 PICK OF THE DAY: BUY PNB 101 CE at Rs 3.2 (10:04) · " + _ticks(d), "")
        ok &= _send("✅ 10:10 · 5-min check passed: PNB 101 CE holding\nEntry Rs 3.2 at 10:04 → now Rs 3.31\n" + FOOT)
        ok &= _send("🎯 PICK P&L 10:15 · PNB 101 CE\nEntry Rs 3.2 at 10:04 → now Rs 3.45\nP&L +Rs 2,000 (1 lot, before charges)\n"
                    "Stop-loss Rs 2.55 · targets T1 Rs 3.52 · T2 Rs 3.84 · T3 Rs 4.16\n" + FOOT)
        c = dict(d, status="closed", exit=4.16, exit_at="2026-12-11 11:38", why="Target T3", gross=7680.0, charges=120.0, net=7560.0,
                 last=4.16, last_at="2026-12-11 11:38", target_hits=[{"t": 1, "at": "10:31", "price": 3.52},
                                                                      {"t": 2, "at": "11:02", "price": 3.84}, {"t": 3, "at": "11:38", "price": 4.16}])
        ok &= _card("exit", c, "🎯 PICK CLOSED: PROFIT PNB 101 CE · net +Rs 7,560", "")
        print("sent" if ok else "NOT sent")
        sys.exit(0 if ok else 1)
