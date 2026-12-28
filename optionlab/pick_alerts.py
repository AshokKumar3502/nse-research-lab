"""Telegram feed for the PICK OF THE DAY (the instruments of optionlab/nifty_orb.pick_set: from 14 Dec 2026 the 8 stocks, picks at 1x / 1.5x / 2x opening volume). Paper trade, places no order.
The only thing Telegram carries (telegram_alerts.PICK_ONLY). Messages never explain the rule (user's choice, 10 Dec 2026).
Picture cards (optionlab/pick_cards.py, user's choice 12 Dec 2026); only BUY and the result ring, the rest arrive silently.

  9:16           READY: system check and the 8 pick stocks' opening prices
  every minute   for each pick (up to 3: 1x / 1.5x / 2x opening volume, often the same trade, tagged with its levels):
                 BUY card; HOLDING once it passes the 5-minute check; the result when it closes
  every 10 min   OPEN TRADE card while the pick is open, counted from the entry
  every 15 min   NO PICK YET, 10:00-12:45 (only if nothing triggered)
  13:00          NO TRADE TODAY once, if nothing triggered
  15:16+         DAY SUMMARY: each level's pick today and its month so far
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
UPDATE_MIN = 10
WAIT_AT = tuple("%02d:%02d" % divmod(m, 60) for m in range(10 * 60, 13 * 60, 15))   # "no pick yet" every 15 min, 10:00-12:45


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
    if tg.muted(True):
        return True          # muted: do not spend time drawing it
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


def _picks(docs):
    """Today's picks, one per distinct trade, earliest first: [(doc + 'levels' text, level names)]. Up to 3 (1x / 1.5x / 2x)."""
    day = next((d["day"] for d in docs if d.get("day")), None)
    if not day:
        return []
    by = {}
    for lv, ix in orb.picks_of_day(day).items():
        by.setdefault(ix, []).append(orb.level_name(lv) if lv is not None else "")
    out = []
    for d in docs:
        if d.get("index") in by and d.get("status") in ("open", "closed"):
            names = [x for x in by[d["index"]] if x]
            out.append((dict(d, levels=" · ".join(names)) if names else d, names))
    return sorted(out, key=lambda x: x[0].get("entry_at") or "")


def _tag(names):
    return ("[%s] " % " · ".join(names)) if names else ""


def check5_due(pk):
    """True once the 5-minute check's candle has closed (entry minute + 5, closed one minute later) and the trade is held."""
    if str(pk.get("day")) < str(orb.EARLY_FROM) or not pk.get("entry_at") or not pk.get("last_at"):
        return False
    t = dt.datetime.fromisoformat(pk["entry_at"]) + dt.timedelta(minutes=orb.EARLY_MIN + 1)
    return pk["status"] == "open" and pk["last_at"] >= t.strftime("%Y-%m-%d %H:%M")


def month_so_far(day, level=None):
    """(trades, wins, net) of the pick at this volume level from the 1st of day's month to day."""
    n = w = 0
    net = 0.0
    seen = set()
    for f in sorted(glob.glob(os.path.join(orb.PICKS, "option-*-%s-*.json" % str(day)[:7]))):
        d0 = os.path.basename(f)[-15:-5]
        if d0 > str(day) or d0 in seen:
            continue
        seen.add(d0)
        best = orb.pick_of_day(d0, level)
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


def _score(pk):
    """The plain 9:45 breakout's confluence score (0-8) for the pick's stock today, None if it has none."""
    try:
        with open(os.path.join(orb.PICKS, "plainbo-%s.json" % (pk.get("day") or pk["entry_at"][:10])), encoding="utf-8") as fh:
            return json.load(fh).get(pk["index"], {}).get("score")
    except (OSError, ValueError, KeyError):
        return None


def update(docs, log=print):
    """Call every minute: BUY, HOLDING, OPEN TRADE (every UPDATE_MIN minutes from the entry), result, waiting / no trade, summary."""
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
    picks = _picks(docs)
    for pk, names in picks:
        k = ":" + pk["index"]
        tag = _tag(names)
        if "entry" + k not in st["sent"]:
            sl = ("₹%s" % pk["sl_option"]) if pk.get("sl_option") else "range"
            m = pk.get("nifty_move")
            warn = " · ⚠️ NIFTY against (%+.2f%%)" % m if m is not None and m < orb.NIFTY_WARN else ""   # before 18 Dec only: later such entries are skipped
            if pk.get("live_price") is not None and pk["entry"] == pk["live_price"]:
                warn += " · live price (record: the %s open)" % pk["entry_at"][11:16]
            text = "🎯 %sBUY %s (expiry %s)%s\nBuy ₹%s at %s · stop-loss %s · 1 lot (%d qty)\n%s" % (
                tag, pk["symbol"], pk["expiry"], warn, pk["entry"], pk["entry_at"][11:], sl, pk.get("lot") or 0, FOOT)
            pk = dict(pk, score=_score(pk))
            if _post(lambda: pc.buy(pk), "🎯 %sBUY %s at ₹%s · %s%s%s" % (tag, pk["symbol"], pk["entry"], pk["entry_at"][11:16],
                                                                 "" if pk["score"] is None else " · score %d/8" % pk["score"], warn), text, False):
                st["sent"].append("entry" + k)
                st["last" + k] = now.isoformat(timespec="seconds")      # the first OPEN TRADE card comes UPDATE_MIN minutes later
                n += 1
        if "entry" + k in st["sent"] and "check5" + k not in st["sent"] and check5_due(pk):
            text = "✅ %s%s · 5-MIN CHECK PASSED · %s holding · ₹%s → ₹%s\n%s" % (tag, pk["last_at"][11:], pk["symbol"], pk["entry"], pk["last"], FOOT)
            if _post(lambda: pc.holding(pk), "✅ %s5-MIN CHECK PASSED · %s stays open" % (tag, pk["symbol"]), text, True):
                st["sent"].append("check5" + k)
                n += 1
        if pk["status"] == "closed" and "result" + k not in st["sent"]:
            c = dict(pk, reason=orb.neutral_why(pk.get("why")))
            res = "PROFIT" if pk["net"] > 0 else "LOSS"
            text = "🏁 %sCLOSED · %s %s\nBought ₹%s at %s → sold ₹%s at %s (%s)\nNet %s after ₹%s charges\n%s" % (
                tag, res, pk["symbol"], pk["entry"], pk["entry_at"][11:], pk["exit"], pk["exit_at"][11:], c["reason"], _rs(pk["net"]),
                format(pk["charges"], ",.0f"), FOOT)
            failed = str(pk.get("why") or "").startswith("5-min")
            if failed:
                text = "❌ %s5-MIN CHECK FAILED · %s closed at %s\nReason: option below the buy price 5 minutes after entry\nBought ₹%s → sold ₹%s · net %s\n%s" % (
                    tag, pk["symbol"], pk["exit_at"][11:], pk["entry"], pk["exit"], _rs(pk["net"]), FOOT)
            if _post((lambda: pc.check_failed(c)) if failed else (lambda: pc.result(c)),
                     ("❌ %s5-MIN CHECK FAILED · %s closed · net %s" if failed else "🏁 %s" + res + " %s · net %s") % (tag, pk["symbol"], _rs(pk["net"])), text, False):
                st["sent"].append("result" + k)
                n += 1
        if pk["status"] == "open" and "entry" + k in st["sent"] and \
                (not st.get("last" + k) or (now - dt.datetime.fromisoformat(st["last" + k])).total_seconds() >= (UPDATE_MIN - 0.5) * 60):
            text = "📊 %sOPEN %s · %s · ₹%s → ₹%s · P&L %s (before charges)\n%s" % (
                tag, pk["last_at"][11:], pk["symbol"], pk["entry"], pk["last"], _rs(pk["gross"]), FOOT)
            if _post(lambda: pc.update(pk), "%sOPEN TRADE · %s · %s" % (tag, pk["symbol"], _rs(pk["gross"])), text, True):
                st["last" + k] = now.isoformat(timespec="seconds")
                n += 1
    for d in docs:                                # the NIFTY filter skipped a confirmed entry (from 18 Dec 2026)
        if d.get("skipped") == "nifty" and "skip:" + d["index"] not in st["sent"]:
            if _send("⏭️ SKIPPED %s %s · %s\n%s" % (d["index"], d.get("side", ""), d.get("note", ""), FOOT), True):
                st["sent"].append("skip:" + d["index"])
                n += 1
    pk = picks[0][0] if picks else None
    if pk is None:
        due = [t for t in WAIT_AT if hm >= t and "wait" + t not in st["sent"]]
        if due and now.time() < dt.time(13, 0):
            for t in due:                         # a restarted job sends only one card for both
                st["sent"].append("wait" + t)
            if _post(lambda: pc.waiting(hm), "NO PICK YET · %s" % hm, "⏳ %s · No pick yet. Last possible entry 13:00.\n%s" % (hm, FOOT), True):
                n += 1
        elif now.time() >= dt.time(13, 1) and "nopick" not in st["sent"]:
            if _post(lambda: pc.no_trade(hm), "NO TRADE TODAY", "⚪ No trade today: no pick at any level by 13:00.\n" + FOOT, True):
                st["sent"].append("nopick")
                n += 1
    if now.time() >= dt.time(15, 16) and "summary" not in st["sent"] and all(x["status"] == "closed" for x, _ in picks):
        label = dt.date.fromisoformat(str(day)).strftime("%a %d %b")
        rows, lines = [], []
        for lv in orb.VOL_LEVELS:
            nm = orb.level_name(lv)
            got = next((x for x, names in picks if nm in names), None)
            m = month_so_far(day, lv)
            rows.append((nm, (got["symbol"], got["net"], orb.neutral_why(got.get("why"))) if got else None, m))
            lines.append("%s: %s · month %d trades, %d wins, %s" % (nm, ("%s %s" % (got["symbol"], _rs(got["net"]))) if got else "no trade",
                                                                    m[0], m[1], _rs(m[2])))
        text = "📋 DAY SUMMARY %s\n%s\n%s" % (label, "\n".join(lines), FOOT)
        if _post(lambda: pc.summary(label, rows), "DAY SUMMARY · %s" % label, text, True):
            st["sent"].append("summary")
            n += 1
    if now.time() >= orb.REVIEW_AT and "review" not in st["sent"] and not any(d.get("status") == "open" for d in docs) \
            and (now.time() >= dt.time(15, 25) or all("regret" in d for d in docs if _needs_regret(d))):
        text = day_review(docs, dt.date.fromisoformat(str(day)).strftime("%a %d %b"))
        if text is None or _send(text + "\n" + FOOT, True):
            st["sent"].append("review")
            n += text is not None
    _save(p, st)
    if n:
        log("telegram pick feed: %d message(s)" % n)
    return n


def _needs_regret(d):
    return str(d.get("why") or "").startswith("5-min") or d.get("skipped") == "nifty"


def day_review(docs, label):
    """The 15:16+ diagnostics text for all of today's option trades (None if nothing traded or was skipped)."""
    done = [d for d in docs if d.get("status") == "closed" and d.get("net") is not None]
    skips = [d for d in docs if d.get("skipped") == "nifty"]
    if not done and not skips:
        return None
    gross, chg = sum(d.get("gross") or 0 for d in done), sum(d.get("charges") or 0 for d in done)
    lines = ["🔍 DAY REVIEW %s · all %d option trades" % (label, len(done))]
    if done:
        lines.append("Gross %s · charges ₹%s%s · net %s" % (_rs(gross), format(round(chg), ","),
                     " (%d%% of gross)" % round(100 * chg / abs(gross)) if gross else "", _rs(gross - chg)))
        mf = [d["mfe_pct"] for d in done if d.get("mfe_pct") is not None]
        ma = [d["mae_pct"] for d in done if d.get("mae_pct") is not None]
        if mf:
            lines.append("While held: best move avg %+.1f%% · worst avg %+.1f%%" % (sum(mf) / len(mf), sum(ma) / len(ma)))
    for rule, group in (("5-min check", [d for d in done if str(d.get("why") or "").startswith("5-min")]), ("NIFTY skip", skips)):
        if not group:
            continue
        r = [d.get("regret") or {} for d in group]
        cost = [x["better"] for x in r if x.get("better") is not None]
        lines.append("%s: %d · would have done better %d · %s" % (
            rule, len(group), sum(c > 0 for c in cost),
            ("the rule %s %s" % ("saved" if sum(cost) < 0 else "cost", _rs(abs(sum(cost))).lstrip("+"))) if cost else "what-if not known"))
        for d, x in zip(group, r):
            if x.get("net") is not None:
                lines.append("  %s %s: without it %s (%s)" % (d["index"], d.get("side", ""), _rs(x["net"]), x.get("why") or ""))
    return "\n".join(lines)


_t = day_review([{"index": "A", "side": "CE", "status": "closed", "net": -500.0, "gross": -440.0, "charges": 60.0, "why": "5-min exit: x",
                  "mfe_pct": 2.0, "mae_pct": -8.0, "regret": {"net": 900.0, "why": "Target T3", "better": 1400.0}},
                 {"index": "B", "side": "PE", "status": "no trade", "skipped": "nifty", "regret": {"net": -1100.0, "why": "Stop-loss", "better": -1100.0}}], "Thu")
assert "net −₹500" in _t and "5-min check: 1 · would have done better 1 · the rule cost ₹1,400" in _t \
    and "NIFTY skip: 1 · would have done better 0 · the rule saved ₹1,100" in _t and day_review([], "x") is None, _t


if __name__ == "__main__":     # python -m optionlab.pick_alerts --sample : the cards with made-up numbers, marked SAMPLE
    import sys
    if "--sample" in sys.argv:
        from . import pick_cards as pc
        _send("SAMPLE (made-up numbers): the PICK OF THE DAY cards, in the order they arrive. Only BUY and CLOSED ring.", True)
        rows = [("BSE Ltd", 4030), ("Laurus Labs", 2715), ("PNB", 100.85), ("Adani Ent", 2470), ("Godrej Prop", 1840), ("ABB", 7410),
                ("REC Ltd", 291.5), ("Dixon", 12650)]
        d = {"day": "2026-12-14", "index": "PNB", "symbol": "PNB 99 CE", "side": "CE", "strike": 99, "expiry": "2026-12-29", "lot": 8000, "strike_label": "ITM-2", "score": 6,
             "entry": 4.4, "entry_at": "2026-12-14 10:04", "sl_option": 3.75, "status": "open", "targets": [4.72, 5.04, 5.36],
             "last": 4.51, "last_at": "2026-12-14 10:10", "gross": 880.0, "levels": "1x · 1.5x"}
        steps = [(lambda: pc.ready(rows, "09:16"), "SAMPLE · READY · 09:16 · 8 stocks watched", True),
                 (lambda: pc.waiting("10:30"), "SAMPLE · NO PICK YET · 10:30", True),
                 (lambda: pc.buy(d), "SAMPLE · 🎯 [1x · 1.5x] BUY PNB 99 CE at ₹4.4 · 10:04", False),
                 (lambda: pc.holding(d), "SAMPLE · ✅ 5-MIN CHECK PASSED · PNB 99 CE stays open", True),
                 (lambda: pc.update(dict(d, last=4.82, last_at="2026-12-14 10:40")), "SAMPLE · OPEN TRADE · PNB 99 CE · +₹3,360", True),
                 (lambda: pc.result(dict(d, status="closed", exit=5.36, exit_at="2026-12-14 11:38", net=7560, charges=120, reason="Target hit")),
                  "SAMPLE · 🏁 PROFIT PNB 99 CE · net +₹7,560", False),
                 (lambda: pc.check_failed(dict(d, status="closed", exit=4.25, exit_at="2026-12-14 10:10", net=-1310, charges=110)),
                  "SAMPLE (another day) · ❌ 5-MIN CHECK FAILED · PNB 99 CE closed · net −₹1,310", True),
                 (lambda: pc.no_trade("13:00"), "SAMPLE · NO TRADE TODAY (a day with no pick)", True),
                 (lambda: pc.summary("Mon 14 Dec", [("1x", ("PNB 99 CE", 7560, "Target hit"), (8, 3, 4200)), ("1.5x", ("PNB 99 CE", 7560, "Target hit"), (5, 2, 6100)),
                                                     ("2x", None, (3, 2, 9800))]), "SAMPLE · DAY SUMMARY · Mon 14 Dec", True)]
        if "--buy" in sys.argv:              # just the BUY card, with and without the NIFTY-against warning
            steps = [(lambda: pc.buy(dict(d, nifty_move=-0.27)), "SAMPLE · 🎯 BUY PNB 99 CE at ₹4.4 · 10:04 · ⚠️ NIFTY against (-0.27%)", False),
                     (lambda: pc.buy(dict(d, nifty_move=0.21)), "SAMPLE · 🎯 BUY PNB 99 CE at ₹4.4 · 10:04 (NIFTY ok)", True)]
        ok = all([tg.send_photo(make(), cap, pick=True, silent=silent) for make, cap, silent in steps])
        print("sent" if ok else "NOT sent")
        sys.exit(0 if ok else 1)
