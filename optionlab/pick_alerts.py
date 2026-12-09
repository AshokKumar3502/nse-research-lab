"""Telegram feed for the PICK OF THE DAY (the 6 stocks of optionlab/nifty_orb.PICK_SET). Paper trade, places no order.

  9:16     system check: the GitHub job is running, Upstox prices arrive, Telegram works; the 6-stock watchlist
  9:45+    every minute: a GET READY card when a stock with opening volume above normal (a possible pick) is within
           READY of its 9:15-9:45 range edge (once per stock and side); the pick's result card when it closes
  9:45+    every 10 minutes: "no pick yet" with the watch list, or the pick's P&L while it is open
  13:00    "no pick today" once, if nothing qualified
The pick's ENTRY card itself comes from telegram_alerts.notify (tagged PICK OF THE DAY), so it is not repeated here.
What was sent is kept in state/picks/telegram-pick-YYYY-MM-DD.json so a restarted job does not repeat it.
"""
import datetime as dt
import json
import os

from warehouse import config

from . import nifty_orb as orb
from . import telegram_alerts as tg

READY = 0.003         # shortcut: 0.3% from the edge for stocks (the index cards use 0.1%); tune once live days show the lead time
FOOT = "Paper trade, 1 lot. Not investment advice."


def _state(day):
    p = os.path.join(tg.STATE, "telegram-pick-%s.json" % day)
    try:
        with open(p, encoding="utf-8") as fh:
            return p, json.load(fh)
    except (OSError, ValueError):
        return p, {"sent": [], "last": None, "rvol": {}}


def _save(p, st):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(st, fh)


def _on():
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def morning_check(log=print):
    """9:16: one message saying the automation works, with the 6 stocks' opening prices."""
    now = dt.datetime.now(config.IST)
    day = now.date()
    p, st = _state(day)
    if "check" in st["sent"] or not _on():
        return False
    rows, got = [], 0
    for ix in orb.PICK_SET:
        try:
            b = orb.candles(orb.INDEXES[ix]["key"], day)
        except Exception:     # noqa: BLE001
            b = []
        got += bool(b)
        rows.append("• %s: %s" % (tg.NAMES.get(ix, ix), ("open %s" % format(b[0][1], ",.2f")) if b else "no price yet"))
    if got:
        head = "✅ %s system check: GitHub job running, Upstox prices arriving (%d of 6), Telegram OK." % (now.strftime("%H:%M"), got)
    else:
        head = "⚠️ %s system check: GitHub job running and Telegram OK, but NO prices from Upstox yet (holiday or feed problem)." % now.strftime("%H:%M")
    text = ("%s\n\n🎯 Today's pick watchlist (9:45 breakout, one pick a day):\n%s\n\nThe pick = the first of these to break its "
            "9:15-9:45 range with opening volume above normal and order flow its way. From 9:45 you get a message every "
            "10 minutes, a GET READY card when one gets close, and the pick card when it triggers.\n%s") % (head, "\n".join(rows), FOOT)
    ok = tg.send(text)
    if ok:
        st["sent"].append("check")
        _save(p, st)
    log("telegram: 9:16 check %s" % ("sent" if ok else "NOT sent"))
    return ok


def _rvol(doc, st):
    """Opening volume ratio of a waiting stock (cached for the day in the state file)."""
    ix = doc["index"]
    if ix not in st["rvol"]:
        day = dt.date.fromisoformat(doc["day"])
        try:
            st["rvol"][ix] = orb.open_rvol(ix, day, orb.candles(orb.INDEXES[ix]["key"], day))
        except Exception:     # noqa: BLE001
            return None       # try again next minute
    return st["rvol"][ix]


def _watch(docs, st):
    """[(doc, rvol, side, gap %)] for stocks still waiting before 13:00 whose opening volume is above normal, closest first."""
    out = []
    for d in docs:
        if d.get("index") not in orb.PICK_SET or d.get("status") != "waiting" or not d.get("range_high") or not d.get("index_last"):
            continue
        if (d.get("index_last_at") or "") >= "13:00":
            continue
        r = _rvol(d, st)
        if r is None or r <= orb.PICK_RVOL:
            continue
        last = d["index_last"]
        up, dn = (d["range_high"] - last) / last * 100, (last - d["range_low"]) / last * 100
        side, gap = ("CE", up) if up <= dn else ("PE", dn)
        out.append((d, r, side, max(gap, 0.0)))
    return sorted(out, key=lambda x: x[3])


def _pick(docs):
    day = next((d["day"] for d in docs if d.get("day")), None)
    best = orb.pick_of_day(day) if day else None
    return next((d for d in docs if d.get("index") == best and d.get("status") in ("open", "closed")), None)


def update(docs, log=print, ten_min=False):
    """Call every minute (ten_min=False: GET READY and the result card) and every 10 minutes (ten_min=True: the
    no-pick / P&L message)."""
    if not _on() or not docs:
        return 0
    now = dt.datetime.now(config.IST)
    if now.time() < dt.time(9, 45):
        return 0
    day = next((d["day"] for d in docs if d.get("day")), now.date().isoformat())
    p, st = _state(day)
    n = 0
    pk = _pick(docs)
    if pk is None and now.time() < dt.time(13, 1):
        for d, r, side, gap in _watch(docs, st):
            key = "ready-%s-%s" % (d["index"], side)
            if gap <= READY * 100 and key not in st["sent"]:
                ev = "near_high" if side == "CE" else "near_low"
                cap = ("🎯 GET READY · may be today's pick: %s is %.2f%% from its range %s, opening volume %.2fx normal. "
                       "It becomes the pick if it breaks %s with order flow its way.\n%s") % (
                    tg.NAMES.get(d["index"], d["index"]), gap, "high" if side == "CE" else "low", r,
                    "above" if side == "CE" else "below", FOOT)
                try:
                    from .telegram_cards import card
                    ok = tg.send_photo(card(ev, d), cap)
                except Exception:     # noqa: BLE001
                    ok = False
                if ok or tg.send(cap):
                    st["sent"].append(key)
                    n += 1
    if pk is not None and pk["status"] == "closed" and "result" not in st["sent"]:
        text = "🎯 PICK CLOSED: %s %s\nEntry Rs %s at %s, exit Rs %s at %s (%s)\nNet P&L %s for 1 lot after Rs %s charges\n%s" % (
            "PROFIT" if pk["net"] > 0 else "LOSS", pk["symbol"], pk["entry"], pk["entry_at"][11:], pk["exit"], pk["exit_at"][11:],
            orb.neutral_why(pk.get("why")), tg._rs(pk["net"]), format(pk["charges"], ",.0f"), FOOT)
        try:
            ok = tg.deliver("exit", text, pk)
        except Exception:     # noqa: BLE001
            ok = tg.send(text)
        if ok:
            st["sent"].append("result")
            n += 1
    if ten_min and (not st.get("last") or (now - dt.datetime.fromisoformat(st["last"])).total_seconds() >= 9.5 * 60):
        text = None
        if pk is not None and pk["status"] == "open":
            text = "🎯 PICK P&L %s · %s\nEntry Rs %s at %s → now Rs %s\nP&L %s (1 lot, before charges)\nStop-loss %s · targets %s\n%s" % (
                pk["last_at"][11:], pk["symbol"], pk["entry"], pk["entry_at"][11:], pk["last"], tg._rs(pk["gross"]),
                ("Rs %s" % pk["sl_option"]) if pk.get("sl_option") else "range", tg._tline(pk), FOOT)
        elif pk is None and now.time() < dt.time(13, 1):
            w = _watch(docs, st)
            broke = [tg.NAMES.get(d["index"], d["index"]) for d in docs
                     if d.get("index") in orb.PICK_SET and d.get("status") in ("open", "closed") and not d.get("pick")]
            text = "⏳ %s · No pick yet.\n%s%s\nThe pick needs a range break with opening volume above normal and order flow its way.\n%s" % (
                now.strftime("%H:%M"),
                ("Watching (volume above normal):\n" + "\n".join("• %s %.2f%% from its range %s (volume %.2fx)" % (
                    tg.NAMES.get(d["index"], d["index"]), g, "high" if s == "CE" else "low", r) for d, r, s, g in w))
                if w else "No stock with above-normal opening volume is still waiting.",
                ("\nBroke out but did not qualify: " + ", ".join(broke)) if broke else "", FOOT)
        elif pk is None and "nopick" not in st["sent"]:
            text = "No pick today: none of the 6 stocks broke its range with opening volume above normal and order flow its way by 13:00.\n" + FOOT
            st["sent"].append("nopick")
        if text and tg.send(text):
            st["last"] = now.isoformat(timespec="seconds")
            n += 1
    _save(p, st)
    if n:
        log("telegram pick feed: %d message(s)" % n)
    return n


if __name__ == "__main__":     # python -m optionlab.pick_alerts --sample : the feed with made-up numbers, marked SAMPLE
    import sys
    if "--sample" in sys.argv:
        tg.send("SAMPLE (made-up numbers): the new PICK OF THE DAY feed, in order. 1) 9:16 system check  2) 'no pick yet' "
                "every 10 min  3) GET READY card  4) the pick card  5) pick P&L every 10 min  6) the result.")
        ok = tg.send("✅ 09:16 system check: GitHub job running, Upstox prices arriving (6 of 6), Telegram OK.\n\n🎯 Today's pick "
                     "watchlist (9:45 breakout, one pick a day):\n• REC Ltd: open 512.40\n• Godrej Prop: open 1,902.10\n• PNB: open 100.85\n"
                     "• ABB: open 5,410.00\n• DLF: open 768.20\n• Indian Hotels: open 742.50\n\nThe pick = the first of these to break its "
                     "9:15-9:45 range with opening volume above normal and order flow its way.\n" + FOOT)
        ok &= tg.send("⏳ 09:55 · No pick yet.\nWatching (volume above normal):\n• PNB 0.18% from its range high (volume 3.32x)\n"
                      "• DLF 0.64% from its range low (volume 1.10x)\nBroke out but did not qualify: ABB\n" + FOOT)
        w = {"day": "SAMPLE", "index": "PNB", "status": "waiting", "range_high": 101.0, "range_low": 99.6, "index_last": 100.88,
             "index_last_at": "10:02", "step": 1, "warn": []}
        from .telegram_cards import card
        ok &= tg.send_photo(card("near_high", w), "🎯 GET READY · may be today's pick: PNB is 0.12% from its range high, opening "
                            "volume 3.32x normal. It becomes the pick if it breaks above with order flow its way.\n" + FOOT)
        d = {"day": "SAMPLE", "index": "PNB", "range_high": 101.0, "range_low": 99.6, "symbol": "PNB 101 CE", "side": "CE",
             "strike": 101, "expiry": "2026-12-29", "lot": 8000, "entry": 3.2, "entry_at": "2026-12-11 10:04",
             "sl_option": 2.55, "sl_index": 99.6, "status": "open", "take": True, "pick": True, "or_rvol": 3.32, "flow": 0.26,
             "nifty_move": 0.21, "early": False, "targets": [3.52, 3.84, 4.16], "target_hits": [], "last": 3.2,
             "last_at": "2026-12-11 10:04", "gross": 0.0}
        ok &= tg.deliver("entry", dict(tg.messages(d, set())).get("entry", ""), d)
        ok &= tg.send("🎯 PICK P&L 10:15 · PNB 101 CE\nEntry Rs 3.2 at 10:04 → now Rs 3.45\nP&L +Rs 2,000 (1 lot, before charges)\n"
                      "Stop-loss Rs 2.55 · targets T1 Rs 3.52 · T2 Rs 3.84 · T3 Rs 4.16\n" + FOOT)
        c = dict(d, status="closed", exit=4.16, exit_at="2026-12-11 11:38", why="Target T3", gross=7680.0, charges=120.0, net=7560.0,
                 last=4.16, last_at="2026-12-11 11:38", target_hits=[{"t": 1, "at": "10:31", "price": 3.52},
                                                                      {"t": 2, "at": "11:02", "price": 3.84}, {"t": 3, "at": "11:38", "price": 4.16}])
        ok &= tg.deliver("exit", "🎯 PICK CLOSED: PROFIT PNB 101 CE\nEntry Rs 3.2 at 10:04, exit Rs 4.16 at 11:38 (Target T3)\n"
                         "Net P&L +Rs 7,560 for 1 lot after Rs 120 charges\n" + FOOT, c)
        print("sent" if ok else "NOT sent")
        sys.exit(0 if ok else 1)
