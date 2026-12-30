"""PLAIN 9:45 BREAKOUT alerts (user's choice, 20 Dec 2026), next to the filtered PICK alerts, which stay as they are.

Each live instrument: the first 1-minute close outside its 9:15-9:44 range, 9:45-12:59, no filters. A 0-8 confluence
score and how that score band did on these instruments 2022-26 (plainbo_bands.json, from scratch plainbo_bands.py:
underlying to 15:15 after 0.05% cost). Info only, paper, not investment advice; the backtest flatters these 11
instruments (they were chosen because breakouts worked on them).

The phone calls check(docs) every minute after nifty_orb.run: an instrument whose last close is outside its range (or
that has a signal) gets its candles fetched once and its card sent; after 15:15 the result is filled. The cloud evening job
calls check(day=..., alert=False) to fill the day for the app. -> data/picks/plainbo-<day>.json
"""
import datetime as dt
import json
import os
import threading
import time

from warehouse import config
from warehouse.loaders import minute

from . import extra_checks, nifty_orb as no

BANDS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "plainbo_bands.json"), encoding="utf-8"))
CHECKS = ["NIFTY vs previous close", "NIFTY vs its 9:15 open", "Breakout before 10:00", "Opening volume >= 1.5x normal",
          "Range wider than normal", "Beyond yesterday's high/low", "20-day average side", "Strong breakout candle"]
COST = 0.0005
_HIST = {}


def band(score):
    lab = "0-2" if score <= 2 else "3-4" if score <= 4 else "5-6" if score <= 6 else "7-8"
    return lab, BANDS["bands"][lab]


def history(key, day):
    """Past sessions before `day`, oldest first: (date, close, high, low, range width, 9:15-9:44 volume), ~63 sessions."""
    if (key, day) not in _HIST:
        rows = []
        for a, z in ((95, 64), (63, 32), (31, 1)):        # the history feed takes at most a month a call
            try:
                rows += minute.fetch_upstox(key, day - dt.timedelta(days=a), day - dt.timedelta(days=z))
            except OSError:
                pass
        byd = {}
        for r in rows:
            byd.setdefault(r[0], []).append(r)
        out = []
        for d in sorted(byd):
            b = sorted(byd[d], key=lambda r: r[1])
            rng = [r for r in b if r[1].time() < no.RANGE_END]
            if len(b) < 300 or len(rng) < 25:
                continue
            hi, lo = max(float(r[3]) for r in rng), min(float(r[4]) for r in rng)
            out.append((d, float(b[-1][5]), max(float(r[3]) for r in b), min(float(r[4]) for r in b), (hi - lo) / lo,
                        sum(float(r[6] or 0) for r in rng)))
        _HIST[(key, day)] = out
    return _HIST[(key, day)]


def no_break(bars):
    """No close outside the 9:15-9:44 range yet (no need for the slow history download)."""
    rng = [b for b in bars if b[0].time() < no.RANGE_END]
    if not rng:
        return True
    hi, lo = max(b[2] for b in rng), min(b[3] for b in rng)
    return all(lo <= b[4] <= hi for b in bars if b[0].time() >= no.RANGE_END)


def _med(xs):
    s = sorted(xs)
    return (s[(len(s) - 1) // 2] + s[len(s) // 2]) / 2 if s else None


def score(bars, nbars, hist, nhist):
    """bars / nbars: today's completed 1-min candles (ts, o, h, l, c, v) of the instrument / NIFTY; hist / nhist: history().
    The same checks as the backtest; unknown = not passed. None if no breakout yet."""
    rng = [b for b in bars if b[0].time() < no.RANGE_END]
    if len(rng) < 25:
        return None
    hi, lo = max(b[2] for b in rng), min(b[3] for b in rng)
    sig = next((b for b in bars if no.RANGE_END <= b[0].time() < no.LAST_ENTRY and (b[4] > hi or b[4] < lo)), None)
    if sig is None:
        return None
    sd = 1 if sig[4] > hi else -1
    nc = {b[0]: b[4] for b in nbars}.get(sig[0])
    nprev, nopen = (nhist[-1][1] if nhist else None), (nbars[0][1] if nbars else None)
    med_ov, med_w = _med([x[5] for x in hist[-20:]]), _med([x[4] for x in hist[-60:]])
    closes = [x[1] for x in hist[-20:]]
    span = sig[2] - sig[3]
    pos = (sig[4] - sig[3]) / span if span > 0 else 0.5
    ok = [nc is not None and nprev is not None and (nc - nprev) * sd > 0,
          nc is not None and nopen is not None and (nc - nopen) * sd > 0,
          sig[0].time() < dt.time(10, 0),
          bool(med_ov) and sum(b[5] for b in rng) / med_ov >= 1.5,
          med_w is not None and (hi - lo) / lo > med_w,
          bool(hist) and (sig[4] > hist[-1][2] if sd > 0 else sig[4] < hist[-1][3]),
          len(closes) >= 20 and (closes[-1] - sum(closes) / len(closes)) * sd > 0,
          pos >= 0.75 if sd > 0 else pos <= 0.25]
    return {"side": "CE" if sd > 0 else "PE", "at": sig[0].strftime("%H:%M"), "price": round(sig[4], 2),
            "range_high": round(hi, 2), "range_low": round(lo, 2), "checks": ok, "score": int(sum(ok))}


def result(sig, bars):
    """Underlying to the 15:14 close, side-signed, after 0.05% cost; and the range-stop version."""
    sd = 1 if sig["side"] == "CE" else -1
    at = dt.datetime.strptime(sig["at"], "%H:%M").time()
    rest = [b for b in bars if at < b[0].time() < no.EXIT]
    if not rest:
        return None
    x = rest[-1][4]
    hit = next((b for b in rest if (b[3] <= sig["range_low"] if sd > 0 else b[2] >= sig["range_high"])), None)
    xs = (sig["range_low"] if sd > 0 else sig["range_high"]) if hit else x
    return {"exit": round(x, 2), "ret_pct": round((sd * (x - sig["price"]) / sig["price"] - COST) * 100, 3),
            "ret_rangestop_pct": round((sd * (xs - sig["price"]) / sig["price"] - COST) * 100, 3),
            "range_stop_at": hit[0].strftime("%H:%M") if hit else None}


def text(index, s):
    lab, b = band(s["score"])
    lines = ["📘 PLAIN 9:45 BREAKOUT · %s · %s %s at %s (%s)" % (index, "▲ UP" if s["side"] == "CE" else "▼ DOWN", s["side"],
                                                              format(s["price"], ",.2f"), s["at"]),
             "Range %s – %s · %s %s %s · confluence %d/8" % (format(s["range_low"], ",.2f"), format(s["range_high"], ",.2f"),
                                                            s.get("strike_label", "ATM"), s["strike"], s["side"], s["score"])]
    lines += pos_lines(s["pos"]) if s.get("pos") else []
    lines += ["%s %s" % ("✅" if ok else "❌", n) for n, ok in zip(CHECKS, s["checks"])]
    lines.append("Score %s, %s-%s: %s trades, %s%% won, avg %+.2f%% to 15:15 after costs (underlying)." % (
        lab, BANDS["from"][:4], BANDS["to"][:4], format(b["trades"], ","), b["win_pct"], b["avg_pct"]))
    lines.append("No filters, info only. Paper. Not investment advice.")
    return "\n".join(lines)


# ---------------------------------------------------------------- paper position on the card's option (user's request, 22 Dec)
T_PCT = (0.10, 0.20, 0.30)     # T1/T2/T3, the same as the pick (nifty_orb.T1 +0/+10/+20%); the whole lot sells at T3
UPDATE_MIN = 10


def _contract(index, day, side, strike, price):
    """The listed contract of the card's strike, nearest expiry; a stock strike off the grid -> nearest listed, then ITM-N."""
    live = [c for c in no.contracts(day, index) if c["type"] == side and c["expiry"] >= str(day)]
    if not live:
        return None
    if strike is None:                            # the confirm trade buys the monthly, as tested; only NIFTY has weeklies here (user's choice, 29 Dec 2026)
        last = {}
        for c in live:
            last[c["expiry"][:7]] = max(c["expiry"], last.get(c["expiry"][:7], ""))
        live = [c for c in live if c["expiry"] in last.values()]
    near = [c for c in live if c["expiry"] == min(x["expiry"] for x in live)]
    cs = [c for c in near if c["strike"] == strike]
    if not cs:
        ks = sorted({c["strike"] for c in near})
        a = min(range(len(ks)), key=lambda i: abs(ks[i] - price))
        k = ks[max(0, min(len(ks) - 1, a - no.itm_n(day) if side == "CE" else a + no.itm_n(day)))]
        cs = [c for c in near if c["strike"] == k]
    return cs[0]


def levels(entry, opt_pre):
    """SL = the option's own 9:15-9:44 low (None if not below the entry: then the underlying range is the stop); T1-T3."""
    sl = min(b[3] for b in opt_pre) if opt_pre else None
    return (sl if sl is not None and sl < entry else None), [round(entry * (1 + k), 2) for k in T_PCT]


def open_position(index, s, day, now):
    c = _contract(index, day, s["side"], s["strike"], s["price"])
    if c is None:
        return None
    opt = _bars(c["key"], day, now)
    px = no.LIVE_PRICE(c["key"]) if no.LIVE_PRICE else None
    if px is None:
        if not opt or opt[-1][0].time() < no.RANGE_END:
            return None                                    # no option trade since the breakout yet: next minute
        px = opt[-1][4]
    sl, tg = levels(px, [b for b in opt if b[0].time() < no.RANGE_END])
    return {"symbol": "%s %s %s" % (index, format(c["strike"], "g"), s["side"]), "key": c["key"], "expiry": c["expiry"],
            "lot": c["lot"], "strike": c["strike"], "entry": round(px, 2), "entry_at": now.strftime("%H:%M"), "sl": sl,
            "sl_under": s["range_low"] if s["side"] == "CE" else s["range_high"], "targets": tg, "status": "open",
            "last": round(px, 2), "last_at": now.strftime("%H:%M"), "gross": 0.0, "net": 0.0, "upd_at": now.strftime("%H:%M")}


def track(pos, opt, under, side):
    """Walk the option's 1-minute bars after the entry: T3, the stop (option low, or the underlying back across the range)
    or 15:15. Updates pos in place; True if it closed now."""
    t3, up = pos["targets"][-1], side == "CE"
    ux = {b[0]: b for b in under}
    for b in opt:
        hm = b[0].strftime("%H:%M")
        if hm < pos["entry_at"] or pos["status"] != "open" or (pos.get("live") and hm == pos["entry_at"]):
            continue                              # live: bought inside this minute, its candle also has the prices before
        u = ux.get(b[0])
        if b[0].time() >= no.EXIT:
            px, why = b[1], "15:15 exit"
        elif b[2] >= t3:
            px, why = max(b[1], t3), "Target 1 (+10%)" if pos.get("c3") else "Target T3"
        elif pos["sl"] is not None and b[3] <= pos["sl"]:
            px, why = min(b[1], pos["sl"]), "Stop-loss (−%d%%)" % round(100 * C3_SL) if pos.get("c3") else "SL: option back to its 9:15-9:44 low"
        elif pos["sl"] is None and u is not None and (u[3] <= pos["sl_under"] if up else u[2] >= pos["sl_under"]):
            px, why = b[4], "SL: back across the other side of the range"
        else:
            pos.update(last=round(b[4], 2), last_at=hm)
            continue
        pos.update(status="closed", exit=round(px, 2), exit_at=hm, why=why, last=round(px, 2), last_at=hm)
    pos["gross"] = round((pos["last"] - pos["entry"]) * pos["lot"], 2)
    pos["net"] = round(pos["gross"] - (no.charges(pos["entry"], pos["last"], pos["lot"]) if pos["status"] == "closed" else 0), 2)
    return pos["status"] == "closed"


def pos_lines(p):
    t = " / ".join("₹" + format(x, ",.2f") for x in p["targets"])
    sl = ("₹%s (option's 9:15-9:44 low)" % format(p["sl"], ",.2f")) if p["sl"] is not None else \
        "underlying back past %s" % format(p["sl_under"], ",.2f")
    return ["BUY %s (exp %s) at ₹%s · lot %d = ₹%s" % (p["symbol"], p["expiry"], format(p["entry"], ",.2f"), p["lot"],
                                                      format(round(p["entry"] * p["lot"]), ",")),
            "SL %s · T1/T2/T3 %s · sells all at T3, else SL or 15:15" % (sl, t)]


def pos_text(index, p, head):
    if p.get("c3"):
        pl = p["net"] if p["status"] == "closed" else p["gross"]
        return "\n".join([
            "%s %s · %s · P&L %s₹%s (1 lot%s)" % ("🔵" if p["status"] == "open" else "✅" if pl > 0 else "🔴", head, p["symbol"], "+" if pl >= 0 else "−",
                                                format(abs(round(pl)), ","), ", after charges" if p["status"] == "closed" else ""),
            "Bought ₹%s at %s · now ₹%s at %s" % (format(p["entry"], ",.2f"), p["entry_at"], format(p["last"], ",.2f"), p["last_at"]),
            "%s at %s" % (p["why"], p["exit_at"]) if p["status"] == "closed" else
            "🟢 TARGET: ₹%s · sell all\n🔴 STOP LOSS: ₹%s\n🟡 TIME EXIT: 15:15" % (format(p["targets"][0], ",.2f"), format(p["sl"], ",.2f")), C3_FOOT])
    pl = p["net"] if p["status"] == "closed" else p["gross"]
    lines = ["📘 PLAIN BREAKOUT · %s · %s" % (head, p["symbol"]),
             "Entry ₹%s at %s · now ₹%s at %s · P&L %s₹%s (1 lot)" % (
                 format(p["entry"], ",.2f"), p["entry_at"], format(p["last"], ",.2f"), p["last_at"], "+" if pl >= 0 else "-",
                 format(abs(round(pl)), ","))]
    if p["status"] == "closed":
        lines.append("%s at %s · after charges" % (p["why"], p["exit_at"]))
    else:
        lines.append(pos_lines(p)[1])
    lines.append("Paper. Not investment advice.")
    return "\n".join(lines)


def send_pos(index, p, head, extra=""):
    """The position card as a photo, its text as the caption; the text alone if the picture fails."""
    from .telegram_alerts import send, send_photo
    cap = pos_text(index, p, head) + extra
    try:
        from . import pick_cards
        if send_photo(pick_cards.plain_pos(index, p, head), cap, pick=True):
            return True
    except Exception:      # noqa: BLE001 - the text still goes out
        pass
    return send(cap, pick=True)


# ---------------------------------------------------------------- the 3-MINUTE CONFIRM trade (user's choice, 28 Dec 2026):
# the only strategy on Telegram. A breakout with score 5+, then a break of the high (CE) / low (PE) of the 3 candles after it;
# buy the ITM-2 option, SL 20% below, sell the whole lot at T1 (+10%), else 15:15. Same rule as T-11b in
# research/breakout_entry_exit.md: 44 trades 16 Nov - 24 Dec 2026, 68% won, avg +Rs 645, but -Rs 755 in total without the
# best 2 days: unproven. SENSEX was not in that test, so it is left out.
# EVERY trade that passes the extra checks is sent, not only the first of a day (user's choice, 30 Dec 2026, with the sellers' strike
# check: about 3 a week); a skipped one is still recorded with "quiet".
C3_SCORE, C3_SL, C3_LATE, C3_SKIP = 5, 0.20, 5, {"SENSEX", "DIXON"}      # DIXON: user's choice, 29 Dec 2026
# 20% stop: user's choice, 29 Dec 2026, after trying 10%. Research T-26, 3 months, one trade a day: +78,582 and 14 losers vs +56,762 and 21 losers at 10%.
C3_FOOT = "Paper, unproven: about break-even in 5 years of tests. Not investment advice."


_LOCK = threading.RLock()      # the minute check and the live-feed thread both change the day's file
_CLAIM, _FAST = set(), {}      # (day, index) already decided, by the live feed or the minute check; (day, index) -> an instant BUY to record


def _claim(day, index):
    """True for the first caller only: the live feed and the minute check must not both send the BUY."""
    with _LOCK:
        new = (day, index) not in _CLAIM
        _CLAIM.add((day, index))
        return new


def _three(at, bars, n=3):
    """High and low of the 3 (n) candles after the breakout (None: not complete yet)."""
    i = next((k for k, b in enumerate(bars) if b[0].strftime("%H:%M") == at), None)
    x = bars[i + 1:i + 1 + n] if i is not None else []
    return (max(b[2] for b in x), min(b[3] for b in x)) if len(x) == n else None


def confirm(side, at, bars):
    """-> (state, detail): "wait", "no" (why) or "entry" (HH:MM of the 1-minute candle that broke the 3-candle high / low)."""
    x = _three(at, bars)
    if x is None:
        return "wait", ""
    hi, lo = x
    i = next(k for k, b in enumerate(bars) if b[0].strftime("%H:%M") == at)
    for b in bars[i + 4:]:
        if b[0].time() >= no.LAST_ENTRY:
            return "no", "not confirmed by 13:00"
        up, dn = b[2] > hi, b[3] < lo
        if up and dn:
            return "no", "one candle broke both ends"
        if up or dn:
            return ("entry", b[0].strftime("%H:%M")) if up == (side == "CE") else ("no", "the other end broke first")
    return "wait", ""


def _at(day, hm):
    return dt.datetime.combine(day, dt.datetime.strptime(hm, "%H:%M").time())


def c3_open_position(index, s, day, now, live):
    """The paper buy: live = now at the live price (or the last candle), if the option traded after the break's minute; replay = the open of the option's first
    traded minute after the break. None: no option trade yet."""
    at = _at(day, s["c3"]["at"])
    c = _contract(index, day, s["side"], None, s["price"])       # 2 listed strikes in the money, as tested
    if c is None:
        return None
    if live:
        since = (at + dt.timedelta(minutes=1)).replace(tzinfo=config.IST).timestamp()
        px, hm = no.LIVE_PRICE(c["key"], since=since) if no.LIVE_PRICE else None, now.strftime("%H:%M")
        if px is None:
            opt = [b for b in _bars(c["key"], day, now) if b[5] > 0 and b[0] > at]
            px = opt[-1][4] if opt else None
    else:
        b = next((b for b in _bars(c["key"], day, now) if b[5] > 0 and b[0] > at), None)
        if b is None or b[0] > at + dt.timedelta(minutes=C3_LATE + 1):
            return None
        px, hm = b[1], b[0].strftime("%H:%M")
    return _c3_pos(index, s["side"], c, px, hm, day) if px else None


def _c3_pos(index, side, c, px, hm, day):
    px = round(px, 2)
    return {"c3": True, "symbol": "%s %s %s" % (index, format(c["strike"], "g"), side), "key": c["key"], "expiry": c["expiry"],
            "expires_today": c["expiry"] == str(day), "lot": c["lot"], "strike": c["strike"], "entry": px, "entry_at": hm,
            "sl": round(px * (1 - C3_SL), 2), "targets": [round(px * (1 + T_PCT[0]), 2)], "status": "open", "last": px,
            "last_at": hm, "gross": 0.0, "net": 0.0, "upd_at": hm}


def c3_instant(day, index, s, px, under, now, log):
    """The live feed saw the break (now): send the BUY at once at the option's live price; the next check records it.
    under: the instrument's own price. The text alone, a card takes seconds to draw and upload (c3_card follows). None: left to the minute check."""
    from .telegram_alerts import C3, send
    wall = extra_checks.wall(index, s["side"], under, day, s["c3"]["opt"]["expiry"], log)
    sp = None if extra_checks.not_past(s["side"], under, wall) else extra_checks.spread(s["c3"]["opt"]["key"], log)
    why = extra_checks.not_past(s["side"], under, wall) or extra_checks.wide(sp)
    if why:
        return log("instant BUY %s: %s, left to the minute check" % (index, why))
    if not _claim(day, index):
        return None
    hm = now.strftime("%H:%M")
    p = dict(_c3_pos(index, s["side"], s["c3"]["opt"], px, hm, day), live=True, clock=now.strftime("%H:%M:%S"))
    f = {"state": "entry", "at": hm, "pos": p, "sent": True, "spread": sp, "wall": wall}
    _FAST[(day, index)] = f                       # before sending: the minute check must not send it a second time
    s = dict(s, c3=dict(s["c3"], **f))
    for k in range(3):
        if send(c3_text(index, s), pick=C3):
            log("INSTANT BUY %s at %s, sent by %s" % (p["symbol"], p["entry"], dt.datetime.now(config.IST).strftime("%H:%M:%S")))
            return f
        time.sleep(3)
    f = _FAST[(day, index)] = dict(f, sent=False)     # the minute check keeps trying
    log("INSTANT BUY %s: Telegram did not take it, the minute check tries again" % p["symbol"])
    return f


def c3_card(index, s, f):
    """The picture of an instant BUY whose text is already out."""
    from . import pick_cards
    from .telegram_alerts import C3, send_photo
    send_photo(pick_cards.c3_buy(index, dict(s, c3=dict(s["c3"], **f))), "Card of the BUY above: %s" % f["pos"]["symbol"], pick=C3)


def c3_text(index, s):
    p = s["c3"]["pos"]
    r = lambda x: "₹" + format(x, ",.2f")
    sp = s["c3"].get("spread")
    unknown = (s["c3"].get("extra") or {}).get("unknown", []) + (["sellers' strike"] if s["c3"].get("wall") is None else []) + (["buy-sell gap"] if sp is None else [])
    return "\n".join([
        "🔔 BUY %s at %s · %s" % (p["symbol"], r(p["entry"]), p.get("clock", p["entry_at"])),
        "", "🔵 ENTRY: %s" % r(p["entry"]),                      # Telegram text has no colours, the dots stand in
        "🟢 TARGET: %s (+10%%) · sell all" % r(p["targets"][0]),
        "🔴 STOP LOSS: %s (−%d%%)" % (r(p["sl"]), round(100 * C3_SL)),
        "🟡 TIME EXIT: 15:15, if neither is hit", "",
        "Exp %s%s · lot %d = ₹%s" % (p["expiry"], " (EXPIRES TODAY)" if p["expires_today"] else "", p["lot"], format(round(p["entry"] * p["lot"]), ",")),
        "%s broke %s at %s, confirmed at %s · score %d/8" % (index, "up" if s["side"] == "CE" else "down", s["at"], s["c3"]["at"], s["score"]),
        ("⚠️ Not checked (no data): " + ", ".join(unknown)) if unknown else
        "✅ Extra checks passed · past the sellers' strike %s · buy-sell gap %.1f%%" % (format(s["c3"]["wall"], ",g"), sp),
        C3_FOOT])


def _c3_send(card, cap):
    """A card with its text as the caption; the text alone if the picture fails. False: not delivered (tried again next minute)."""
    from .telegram_alerts import C3, send, send_photo
    try:
        if send_photo(card(), cap, pick=C3):
            return True
    except Exception:      # noqa: BLE001 - the text still goes out
        pass
    return send(cap, pick=C3)


def _skip(index, c, why, log):
    if why:                                       # recorded, not sent
        c.update(quiet=True, skip=why)
        log("3-min confirm %s: SKIPPED, %s" % (index, why))


def _extra(index, key, s, day, now, log):
    """The extra checks of the breakout, once."""
    c = s["c3"]
    if "extra" not in c:
        c["extra"] = extra_checks.run(index, key, s["side"], s["at"], day, now, c.get("opt") or c.get("pos"), log)
        _skip(index, c, c["extra"]["skip"], log)


def _seller(index, key, s, day, now, until, log):
    """The sellers' strike check with the instrument's last price before `until`."""
    c = s["c3"]
    try:
        px = [b for b in _bars(key, day, now) if b[0] < until][-1][4]
        expiry = (c.get("pos") or c.get("opt") or _contract(index, day, s["side"], None, s["price"]))["expiry"]
    except Exception as e:     # noqa: BLE001 - no data never blocks a trade
        c["wall"] = None
        return log("3-min confirm %s: sellers' strike not checked (%s)" % (index, e))
    c["wall"] = extra_checks.wall(index, s["side"], px, day, expiry, log)
    _skip(index, c, extra_checks.not_past(s["side"], px, c["wall"]), log)


def c3_step(index, key, s, day, now, alert, log):
    """Move one instrument's confirm trade on by this minute; True if its record changed."""
    from . import pick_cards
    c = s.setdefault("c3", {"state": "no", "why": "not on the Telegram list" if index in C3_SKIP else "score under 5"}
                     if index in C3_SKIP or s["score"] < C3_SCORE else {"state": "wait"})
    if c["state"] == "wait":
        bars = _bars(key, day, now)
        st, d = confirm(s["side"], s["at"], bars)
        c["seen"] = bars[-1][0].strftime("%H:%M") if bars else ""
        if st == "wait":
            x = _three(s["at"], bars)
            if x:
                c["hi"], c["lo"] = x                       # the live feed watches these (phone.Entries)
            elif _three(s["at"], bars, 2):
                c["two"] = _three(s["at"], bars, 2)        # the feed follows the third candle itself
            if alert and not c.get("opt"):
                c["opt"] = _contract(index, day, s["side"], None, s["price"])
            _extra(index, key, s, day, now, log)
            return True
        c.update({"state": st, "at": d} if st == "entry" else {"state": st, "why": d})
        log("3-min confirm %s: %s %s" % (index, st, d))
    if c["state"] == "entry" and not c.get("pos"):
        late = now - _at(day, c["at"]) > dt.timedelta(minutes=C3_LATE + 1)
        if alert and late and not c.get("tries"):      # the phone was off: never buy at a stale signal
            c.update(state="missed", why="seen only at %s, over %d minutes late" % (now.strftime("%H:%M"), C3_LATE))
            if not c.get("quiet"):
                _seller(index, key, s, day, now, _at(day, c["at"]) + dt.timedelta(minutes=1), log)
            if c.get("quiet"):
                return True
            from .telegram_alerts import C3, send
            send("⏭️ MISSED %s %s: confirmed at %s, %s. No paper trade; do not chase it.\n%s" % (index, s["side"], c["at"], c["why"], C3_FOOT), pick=C3)
            return True
        c["tries"] = c.get("tries", 0) + 1
        c["pos"] = c3_open_position(index, s, day, now, alert)
        if not c["pos"]:
            if late:
                c.update(state="no", why="no option trade within %d minutes" % C3_LATE)
            return True
        if alert and not _claim(day, index):       # the live feed is sending this BUY right now: the next check records its trade
            c["pos"] = None
            return True
        _extra(index, key, s, day, now, log)
        if alert and not c.get("quiet"):
            _seller(index, key, s, day, now, _at(day, c["pos"]["entry_at"]), log)
        if alert and not c.get("quiet"):
            c["spread"] = extra_checks.spread(c["pos"]["key"], log)
            _skip(index, c, extra_checks.wide(c["spread"]), log)
    p = c.get("pos")
    if not p or c.get("done"):
        return False
    loud = alert and not c.get("quiet")
    if loud and not c.get("sent"):
        c["sent"] = _c3_send(lambda: pick_cards.c3_buy(index, s), c3_text(index, s))
        log("3-min confirm BUY %s at %s, sent %s" % (p["symbol"], p["entry"], c["sent"]))
    if p["status"] == "open":
        track(p, [b for b in _bars(p["key"], day, now) if b[5] > 0], [], s["side"])
    c["seen"] = (now - dt.timedelta(minutes=1)).strftime("%H:%M")
    if not loud:
        c["done"] = p["status"] == "closed"
    elif p["status"] == "closed":
        c["done"] = _c3_send(lambda: pick_cards.plain_pos(index, p, "CLOSED"), pos_text(index, p, "CLOSED"))
    elif now - _at(day, p["upd_at"]) >= dt.timedelta(minutes=UPDATE_MIN - 0.5):
        p["upd_at"] = now.strftime("%H:%M")
        _c3_send(lambda: pick_cards.plain_pos(index, p, "OPEN TRADE"), pos_text(index, p, "OPEN TRADE"))
    return True


def _c3_live(c):
    return c.get("state") == "wait" or (c.get("state") == "entry" and not c.get("done"))


def lagging(doc, now):
    """True while a waiting confirm has not seen the candle of the minute that just ended (a stock's can come after NIFTY's)."""
    prev = (now - dt.timedelta(minutes=1)).strftime("%H:%M")
    return any((s.get("c3") or {}).get("state") == "wait" and s["c3"].get("seen", "") < prev for s in (doc or {}).values())


def c3_open(day):
    """Is the sent confirm trade open now? (then a feed / internet warning matters)"""
    try:
        with open(_path(day), encoding="utf-8") as fh:
            return any((c.get("pos") or {}).get("status") == "open" and not c.get("quiet")
                       for c in (s.get("c3") or {} for s in json.load(fh).values()))
    except (OSError, ValueError):
        return False


def _path(day):
    return os.path.join(no.PICKS, "plainbo-%s.json" % day)


def _bars(key, day, now):
    return [b for b in no.candles(key, day) if b[0] + dt.timedelta(minutes=1) <= now]


def load(day):
    try:
        with open(_path(day), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def check(*a, **k):
    with _LOCK:
        return _check(*a, **k)


def _check(docs=None, day=None, alert=True, log=print, now=None, fast=False):
    """docs: this minute's nifty_orb docs (phone). Without docs (cloud, a past day) every instrument is looked at.
    fast: only the 3-minute confirm trades already known (the phone's first look each minute)."""
    now = now or dt.datetime.now(config.IST).replace(tzinfo=None)
    day = day or now.date()
    if day < now.date():
        now = dt.datetime.combine(day, dt.time(23, 59))
    p = _path(day)
    doc = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            doc = json.load(fh)
    by = {d.get("index"): d for d in docs or []}
    from .telegram_alerts import muted
    changed, nbars = False, None
    for index in doc:                             # an instant BUY from the live feed
        f = _FAST.pop((day, index), None)
        if f and not (f["sent"] and (doc[index].get("c3") or {}).get("pos")):
            doc[index]["c3"].update(f)
            changed = True
    for index, ix in {**no.INDEXES, **no.C3_EXTRA}.items():
        if day < ix.get("start", day) or day > ix.get("end", day) or day.weekday() >= 5:
            continue
        s = doc.get(index)
        if fast and s is None:
            continue
        if s is None:
            d, extra = by.get(index), index in no.C3_EXTRA
            if extra and now.time() < no.RANGE_END:
                continue
            if docs is not None and not extra and not (d and (d.get("signal_at") or (d.get("index_last") and d.get("range_high") and not
                                                 d["range_low"] <= d["index_last"] <= d["range_high"]))):
                continue                                   # no close outside the range yet: no extra candle fetch
            bars = _bars(ix["key"], day, now)
            if extra and no_break(bars):                    # no other rule looks at it, so no doc says so
                continue
            if nbars is None:
                nbars = bars if index == "NIFTY" else _bars(no.INDEX_KEY, day, now)
            s = score(bars, nbars, history(ix["key"], day), history(no.INDEX_KEY, day))
            if s is None:
                continue
            s["strike"] = no.itm(round(s["price"] / ix["step"]) * ix["step"], ix["step"], s["side"], day)
            s["strike_label"] = no.strike_label(day)
            s["found_at"] = now.strftime("%H:%M")
            try:                                           # the paper position on the card's option (BUY now)
                s["pos"] = open_position(index, s, day, now) if now.time() < no.EXIT and not extra else None
            except Exception as e:     # noqa: BLE001 - the card still goes out
                log("plain breakout %s position: %s" % (index, e))
                s["pos"] = None
            s["pos_tries"] = 5 if extra else 1             # an extra stock has only its confirm trade
            doc[index], changed = s, True
            if alert and not muted(True):
                late = (now - dt.datetime.combine(day, dt.datetime.strptime(s["at"], "%H:%M").time())).total_seconds() > 180
                cap = text(index, s) + ("\n(sent late: the phone saw it at %s)" % s["found_at"] if late else "")
                from .telegram_alerts import send, send_photo
                try:
                    from . import pick_cards
                    sent = send_photo(pick_cards.plain_bo(index, s), cap, pick=True)
                except Exception:      # noqa: BLE001 - the text still goes out
                    sent = False
                s["sent"] = bool(sent or send(cap, pick=True))
                log("plain breakout %s %s %s score %d" % (index, s["side"], s["at"], s["score"]))
        c3 = s.get("c3") or {}
        if not c3 or (_c3_live(c3) and c3.get("seen") != (now - dt.timedelta(minutes=1)).strftime("%H:%M")):
            try:
                changed = c3_step(index, ix["key"], s, day, now, alert, log) or changed
            except Exception as e:     # noqa: BLE001 - one instrument must not stop the rest
                log("3-min confirm %s: %s" % (index, e))
                changed = True              # keep what was done (a BUY already sent must not be sent again)
        if fast:
            continue
        if s.get("pos") is None and s.get("pos_tries", 0) < 5 and now.time() < no.EXIT:   # no option trade yet: retry
            try:
                s["pos"] = open_position(index, s, day, now)
            except Exception as e:     # noqa: BLE001
                log("plain breakout %s position: %s" % (index, e))
            s["pos_tries"], changed = s.get("pos_tries", 0) + 1, True
            if s.get("pos") and alert and not muted(True):
                send_pos(index, s["pos"], "BOUGHT", "\n" + pos_lines(s["pos"])[0])
        p_ = s.get("pos")
        if p_ and p_["status"] == "open":
            try:
                under = _bars(ix["key"], day, now) if p_["sl"] is None else []
                closed = track(p_, _bars(p_["key"], day, now), under, s["side"])
                changed = True
                if alert and not muted(True):
                    since = (now - dt.datetime.combine(day, dt.datetime.strptime(p_["upd_at"], "%H:%M").time())).total_seconds()
                    if closed:
                        send_pos(index, p_, "CLOSED")
                    elif since >= (UPDATE_MIN - 0.5) * 60:
                        p_["upd_at"] = now.strftime("%H:%M")
                        send_pos(index, p_, "OPEN TRADE")
            except Exception as e:     # noqa: BLE001
                log("plain breakout %s track: %s" % (index, e))
        if "result" not in s and now.time() >= dt.time(15, 16):
            s["result"] = result(s, _bars(ix["key"], day, now))
            changed = True
    if changed:
        os.makedirs(no.PICKS, exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=1)
        os.replace(p + ".tmp", p)
    return doc


def _selftest():
    t0 = dt.datetime(2026, 12, 18, 9, 15)
    bars = [(t0 + dt.timedelta(minutes=k), 100.0, 101.0, 99.0, 100.0, 1000.0) for k in range(30)]
    bars += [(t0 + dt.timedelta(minutes=30), 100.0, 101.6, 100.0, 101.5, 900.0)]          # 9:45 closes above 101 near its high
    nb = [(t0 + dt.timedelta(minutes=k), 200.0, 201.0, 199.0, 200.5, 0.0) for k in range(31)]
    hist = [(None, 99.0 + k * 0.01, 101.2, 98.0, 0.01, 500.0) for k in range(60)]
    s = score(bars, nb, hist, [(None, 200.0, 0, 0, 0, 0)])
    assert s and s["side"] == "CE" and s["at"] == "09:45", s
    assert s["checks"] == [True, True, True, True, True, True, True, True], s["checks"]
    after = bars + [(t0 + dt.timedelta(minutes=k), 101.5, 102.0, 101.4, 102.0, 1.0) for k in range(31, 359)]
    r = result(s, after)
    assert r["exit"] == 102.0 and abs(r["ret_pct"] - ((102.0 / 101.5 - 1) * 100 - 0.05)) < 1e-3 and r["range_stop_at"] is None, r
    assert band(0)[0] == "0-2" and band(6)[0] == "5-6" and band(8)[0] == "7-8"
    sl, tg = levels(100.0, [(t0, 90, 95, 80, 92, 0)])
    assert sl == 80 and tg == [110.0, 120.0, 130.0]
    assert levels(70.0, [(t0, 90, 95, 80, 92, 0)])[0] is None                      # option low above the entry: no option stop
    pos = {"entry": 100.0, "entry_at": "10:00", "lot": 50, "sl": 80.0, "sl_under": 99.0, "targets": tg, "status": "open",
           "last": 100.0, "last_at": "10:00"}
    T = dt.datetime(2026, 12, 18, 10, 0)
    ob = [(T + dt.timedelta(minutes=k), 100.0, 105.0 + k, 95.0, 104.0 + k, 1.0) for k in range(3)]
    assert not track(pos, ob, [], "CE") and pos["last"] == 106.0 and pos["gross"] == 300.0
    ob.append((T + dt.timedelta(minutes=3), 128.0, 131.0, 127.0, 130.5, 1.0))
    assert track(pos, ob, [], "CE") and pos["exit"] == 130.0 and pos["why"] == "Target T3" and pos["net"] < 1500
    pos2 = dict(pos, status="open", sl=80.0, last=100.0)
    assert track(pos2, [(T, 85.0, 86.0, 79.0, 80.0, 1.0)], [], "CE") and pos2["exit"] == 80.0       # SL at the stop
    B = [(T + dt.timedelta(minutes=k), 100.0, 101.0, 99.0, 100.0, 1.0) for k in range(4)]
    n4 = lambda h, l, t=T + dt.timedelta(minutes=4): B + [(t, 100.0, h, l, 100.0, 1.0)]
    assert confirm("CE", "10:00", B[:3])[0] == "wait" and confirm("CE", "10:00", n4(101.0, 99.0))[0] == "wait"
    assert confirm("CE", "10:00", n4(101.1, 99.5)) == ("entry", "10:04") and confirm("PE", "10:00", n4(100.5, 98.9)) == ("entry", "10:04")
    assert confirm("CE", "10:00", n4(100.5, 98.9))[0] == confirm("CE", "10:00", n4(102, 98))[0] == "no"
    assert confirm("CE", "10:00", n4(102, 99.5, T.replace(hour=13)))[0] == "no"
    pos3 = dict(pos, status="open", sl=80.0, last=100.0)
    assert track(pos3, [(T, 75.0, 76.0, 74.0, 75.0, 1.0)], [], "CE") and pos3["exit"] == 75.0       # gap below: the open


_selftest()


def _sample(buy_only=False):
    """The messages of the 3-minute confirm trade with made-up numbers (the manual Telegram test job)."""
    from . import pick_cards
    from .telegram_alerts import C3, send, send_photo
    p = {"c3": True, "symbol": "BSE 4100 CE", "key": "X", "expiry": "2026-12-30", "expires_today": False, "lot": 375, "strike": 4100,
         "entry": 142.5, "entry_at": "10:18", "clock": "10:18:07", "sl": 114.0, "targets": [156.75], "status": "open", "last": 142.5, "last_at": "10:19",
         "gross": 0.0, "net": 0.0, "upd_at": "10:19"}
    s = {"side": "CE", "at": "10:11", "price": 4188.8, "range_high": 4184.9, "range_low": 4079.8, "score": 6, "strike_label": "ITM-2",
         "strike": 4100, "checks": [True, True, False, True, True, True, True, False], "c3": {"state": "entry", "at": "10:18", "pos": p, "spread": 0.8, "wall": 4150.0}}
    t = "TEST (made-up numbers)\n"
    ok = [send(t + c3_text("BSE", s), pick=C3),            # the text first, then its card, like the instant BUY
          send_photo(pick_cards.c3_buy("BSE", s), t + "Card of the BUY above: BSE 4100 CE", pick=C3)]
    if buy_only:
        return all(ok)
    p.update(last=151.2, last_at="10:29", gross=3262.5)
    ok.append(_c3_send(lambda: pick_cards.plain_pos("BSE", p, "OPEN TRADE"), t + pos_text("BSE", p, "OPEN TRADE")))
    p.update(status="closed", exit=156.75, exit_at="10:34", why="Target 1 (+10%)", last=156.75, last_at="10:34", net=5210.0)
    ok.append(_c3_send(lambda: pick_cards.plain_pos("BSE", p, "CLOSED"), t + pos_text("BSE", p, "CLOSED")))
    return all(ok)


if __name__ == "__main__":
    import sys
    if "--sample" in sys.argv:
        sys.exit(0 if _sample("--buy" in sys.argv) else "the sample was not sent")
