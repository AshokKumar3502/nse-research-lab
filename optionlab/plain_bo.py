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

from warehouse import config
from warehouse.loaders import minute

from . import nifty_orb as no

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
        if hm < pos["entry_at"] or pos["status"] != "open":
            continue
        u = ux.get(b[0])
        if b[0].time() >= no.EXIT:
            px, why = b[1], "15:15 exit"
        elif b[2] >= t3:
            px, why = max(b[1], t3), "Target T3"
        elif pos["sl"] is not None and b[3] <= pos["sl"]:
            px, why = min(b[1], pos["sl"]), "SL: option back to its 9:15-9:44 low"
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


def _path(day):
    return os.path.join(no.PICKS, "plainbo-%s.json" % day)


def _bars(key, day, now):
    return [b for b in no.candles(key, day) if b[0] + dt.timedelta(minutes=1) <= now]


def check(docs=None, day=None, alert=True, log=print, now=None):
    """docs: this minute's nifty_orb docs (phone). Without docs (cloud, a past day) every instrument is looked at."""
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
    changed, nbars = False, None
    for index, ix in no.INDEXES.items():
        if day < ix.get("start", day) or day > ix.get("end", day) or day.weekday() >= 5:
            continue
        s = doc.get(index)
        if s is None:
            d = by.get(index)
            if docs is not None and not (d and (d.get("signal_at") or (d.get("index_last") and d.get("range_high") and not
                                                 d["range_low"] <= d["index_last"] <= d["range_high"]))):
                continue                                   # no close outside the range yet: no extra candle fetch
            bars = _bars(ix["key"], day, now)
            if nbars is None:
                nbars = bars if index == "NIFTY" else _bars(no.INDEX_KEY, day, now)
            s = score(bars, nbars, history(ix["key"], day), history(no.INDEX_KEY, day))
            if s is None:
                continue
            s["strike"] = no.itm(round(s["price"] / ix["step"]) * ix["step"], ix["step"], s["side"], day)
            s["strike_label"] = no.strike_label(day)
            s["found_at"] = now.strftime("%H:%M")
            try:                                           # the paper position on the card's option (BUY now)
                s["pos"] = open_position(index, s, day, now) if now.time() < no.EXIT else None
            except Exception as e:     # noqa: BLE001 - the card still goes out
                log("plain breakout %s position: %s" % (index, e))
                s["pos"] = None
            s["pos_tries"] = 1
            doc[index], changed = s, True
            if alert:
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
        if s.get("pos") is None and s.get("pos_tries", 0) < 5 and now.time() < no.EXIT:   # no option trade yet: retry
            try:
                s["pos"] = open_position(index, s, day, now)
            except Exception as e:     # noqa: BLE001
                log("plain breakout %s position: %s" % (index, e))
            s["pos_tries"], changed = s.get("pos_tries", 0) + 1, True
            if s.get("pos") and alert:
                send_pos(index, s["pos"], "BOUGHT", "\n" + pos_lines(s["pos"])[0])
        p_ = s.get("pos")
        if p_ and p_["status"] == "open":
            try:
                under = _bars(ix["key"], day, now) if p_["sl"] is None else []
                closed = track(p_, _bars(p_["key"], day, now), under, s["side"])
                changed = True
                if alert:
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
    pos3 = dict(pos, status="open", sl=80.0, last=100.0)
    assert track(pos3, [(T, 75.0, 76.0, 74.0, 75.0, 1.0)], [], "CE") and pos3["exit"] == 75.0       # gap below: the open


_selftest()
