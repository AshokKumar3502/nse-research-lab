"""Seller point of view, option BUYING on NIFTY and SENSEX: Telegram alerts from the phone (user's choice, 2 Jan 2027). Paper only, UNPROVEN:
the backtest (research/seller_pov.md) uses estimated option prices, and about 2 trades in 3 lose.

  levels  NIFTY's strikes where sellers hold the most open interest at the previous close: one call, one put, within 2% of NIFTY's last price,
          nearest weekly expiry after today. SENSEX uses the same NIFTY strikes.
  NIFTY   first 5-minute close past a level, 9:50-14:30: above the call strike = CE, below the put strike = PE. Stop 20 option points;
          once the option is up 60, the stop stays 30 below its highest price.
  SENSEX  the same signal 10:35-14:30, and SENSEX outside its own 9:15-9:29 range on that side. Stop 60 option points, no target.
  both    2 strikes in the money, one trade a day each, sold at 15:10; no new trade once the week's closed trades lost Rs 6,000.

  python -m optionlab.seller_pov --sample      send the messages with made-up numbers (the manual Telegram test job)
Standard library only (phone). It never places an order."""
import datetime as dt
import json
import os
import sys

from warehouse import config

from . import extra_checks, nifty_orb as no, telegram_alerts as tg

RULES = {"NIFTY": {"start": dt.time(9, 50), "stop": 20, "trail": (60, 30)}, "SENSEX": {"start": dt.time(10, 35), "stop": 60, "trail": None}}
LAST, EXIT, REACH, WEEK_LOSS, LATE, TELL = dt.time(14, 30), dt.time(15, 10), 0.02, -6000, 5, 10      # LATE: minutes; TELL: points the stop moves before a new message
FOOT = "Paper, unproven: about 2 of 3 trades lose. Not investment advice."
MIN = dt.timedelta(minutes=1)


def _path(day):
    return os.path.join(no.PICKS, "sellerpov-%s.json" % day)


def load(day):
    try:
        with open(_path(day), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def walls(day):
    """{"CE": strike, "PE": strike, "expiry"} from the open interest the phone loads each morning (extra_checks.load_oi); None = not in yet."""
    rows = {k[1:]: v for k, v in extra_checks._OI.get(day, {}).items() if k[0] == "NIFTY" and k[1] > str(day)}
    if not rows:
        return None
    e, prev = min(k[0] for k in rows), extra_checks.daily(no.INDEX_KEY, day)[-1][0]
    bars = [b for b in no.candles(no.INDEX_KEY, prev) if b[0].time() < dt.time(15, 30)]      # not the closing session, as tested
    pc = bars[-1][4] if bars else next(iter(rows.values()))[0][2]
    top = {t: max(((oi, k) for oi, k, _ in rows.get((e, t), []) if abs(k / pc - 1) < REACH), default=(0, None))[1] for t in ("CE", "PE")}
    return dict(top, expiry=e) if top["CE"] and top["PE"] else None


def side_at(ix, w, nifty, own, t):
    """The signal of the 5-minute candle that ends at t: "CE", "PE" or None."""
    px = [b for b in nifty if b[0] < t][-1][4]
    side = "CE" if px > w["CE"] else "PE" if px < w["PE"] else None
    if side and ix == "SENSEX":
        first = [b for b in own if b[0].time() < dt.time(9, 30)]
        o = [b for b in own if b[0] < t][-1][4]
        if not first or not (o > max(b[2] for b in first) if side == "CE" else o < min(b[3] for b in first)):
            return None
    return side


def stop_level(ix, entry, peak):
    r = RULES[ix]
    return peak - r["trail"][1] if r["trail"] and peak - entry >= r["trail"][0] else entry - r["stop"]


def track(ix, entry, bars):
    """The option's minutes after the buy -> {"stop", "peak", "last"} and, when the stop was touched, {"exit", "exit_at"}."""
    peak, last = entry, entry
    for b in bars:
        lv = stop_level(ix, entry, peak)
        if b[3] <= lv:
            return {"stop": lv, "peak": peak, "last": min(lv, b[1]), "exit": min(lv, b[1]), "exit_at": b[0].strftime("%H:%M")}
        peak, last = max(peak, b[2]), b[4]
    return {"stop": stop_level(ix, entry, peak), "peak": peak, "last": last}


def net(buy, sell, lot):
    """Rupees for one lot after charges. STT on option sales is 0.15% since 1 Apr 2026; no.charges still has 0.1%."""
    return round((sell - buy) * lot - no.charges(buy, sell, lot) - 0.0005 * sell * lot)


def week_net(day):
    """Closed trades of this week so far, both indexes, rupees."""
    docs = [load(day - dt.timedelta(days=n)) for n in range(day.weekday() + 1)]
    return sum((d.get(ix) or {}).get("net") or 0 for d in docs for ix in RULES)


def open_now(day):
    return any((load(day).get(ix) or {}).get("status") == "open" for ix in RULES)


def levels(day):
    """What the live feed must watch: (id, option key, "below", stop, text with {px})."""
    return [("sp:%s:%s" % (ix, p["entry_at"]), p["key"], "below", p["stop"], "🔴 SELLER POV · STOP HIT NOW · SELL %s at ₹{px:.2f} (stop ₹%.2f)" % (p["symbol"], p["stop"]))
            for ix, p in ((ix, load(day).get(ix) or {}) for ix in RULES) if p.get("status") == "open"]


def _rs(x):
    return "%s₹%s" % ("+" if x > 0 else "-" if x < 0 else "", format(abs(round(x)), ","))


def buy_text(ix, p):
    r = RULES[ix]
    return "\n".join(["🟢 SELLER POV · BUY NOW · %s" % p["symbol"],
                      "Price ₹%.2f at %s · 1 lot (%d) = ₹%s" % (p["entry"], p["entry_at"], p["lot"], format(round(p["entry"] * p["lot"]), ",")),
                      "🔴 Stop-loss ₹%.2f (%d points on the option, about %s)" % (p["stop"], r["stop"], _rs(net(p["entry"], p["stop"], p["lot"]))),
                      "🎯 At ₹%.2f (+%d) start trailing: stop %d below the option's highest price" % (p["entry"] + r["trail"][0], *r["trail"]) if r["trail"] else "🎯 No target",
                      "⏰ Sell by 15:10",
                      _why(ix, p), FOOT])


def _why(ix, p):
    a, b = ("above", "call") if p["side"] == "CE" else ("below", "put")
    return "Why: NIFTY closed %s the sellers' %s strike %s%s" % (a, b, format(p["wall"], ",g"), ", and SENSEX is %s its first 15 minutes" % a if ix == "SENSEX" else "")


def exit_text(p):
    return "%s SELLER POV · SELL · %s\n%s at %s: ₹%.2f → ₹%.2f\n1 lot after charges: %s\n%s" % (
        "✅" if p["net"] > 0 else "❌", p["symbol"], p["why"], p["exit_at"], p["entry"], p["exit"], _rs(p["net"]), FOOT)


def _buy(ix, side, w, day, now, own):
    """The paper buy at the option's price now; None: the option is not listed or has no price yet."""
    spot, step = own[-1][4], no.INDEXES[ix]["step"]
    want = round(spot / step) * step + (-2 if side == "CE" else 2) * step
    c = [x for x in no.contracts(day, ix) if x["type"] == side and x["expiry"] > str(day)]
    c = [x for x in c if x["expiry"] == min(y["expiry"] for y in c) and x["strike"] == want]
    if not c:
        return None
    c, since = c[0], now.replace(second=0, microsecond=0)
    px = no.LIVE_PRICE(c["key"], since=since.replace(tzinfo=config.IST).timestamp()) if no.LIVE_PRICE else None
    if px is None:
        t = [b for b in no.candles(c["key"], day) if b[5] > 0 and b[0] >= since - 5 * MIN]
        px = t[-1][4] if t else None
    return px and {"status": "open", "side": side, "key": c["key"], "strike": want, "expiry": c["expiry"], "lot": c["lot"], "entry": px, "entry_at": now.strftime("%H:%M"),
                   "symbol": "%s %g %s (%s)" % (ix, want, side, dt.date.fromisoformat(c["expiry"]).strftime("%d %b")), "wall": w[side], "stop": stop_level(ix, px, px), "told": stop_level(ix, px, px)}


def _follow(ix, p, day, now, say):
    t0 = dt.datetime.combine(day, dt.time.fromisoformat(p["entry_at"]))
    bars = [b for b in no.candles(p["key"], day) if b[5] > 0 and t0 <= b[0] and b[0] + MIN <= now and b[0].time() < EXIT]
    bars = [(b[0], b[4], b[4], b[4], b[4]) if b[0] == t0 else b for b in bars]       # the buy's own minute: part of it is before the buy
    p.update(track(ix, p["entry"], bars))
    if "exit" in p:
        p["why"] = "Trailing stop hit" if p["stop"] > p["entry"] else "Stop-loss hit"
    elif now.time() >= EXIT:
        live = no.LIVE_PRICE(p["key"]) if no.LIVE_PRICE else None
        p.update(exit=live or p["last"], exit_at=now.strftime("%H:%M"), why="15:10 exit")
    if "exit" in p:
        p.update(status="closed", net=net(p["entry"], p["exit"], p["lot"]))
        say(exit_text(p))
    elif p["stop"] >= p["told"] + TELL:
        p["told"] = p["stop"]
        say("🔒 SELLER POV · MOVE STOP · %s\nNew stop ₹%.2f (bought ₹%.2f, highest ₹%.2f)\n%s" % (p["symbol"], p["stop"], p["entry"], p["peak"], FOOT))


def check(now, log=print):
    """One pass, every minute. now: IST without a timezone. -> True when a candle this minute needs is not in yet (look again)."""
    day, late = now.date(), False
    if not dt.time(9, 50) <= now.time() < dt.time(15, 30):
        return False
    doc = load(day)
    before, out = json.dumps(doc), doc.setdefault("unsent", [])

    def say(text):
        log("seller pov: " + text.splitlines()[0])
        out.append(text)

    for ix in RULES:
        if (doc.get(ix) or {}).get("status") == "open":
            try:
                _follow(ix, doc[ix], day, now, say)
            except Exception as e:     # noqa: BLE001 - one index must not stop the other; next minute again
                log("seller pov %s: %s" % (ix, e))
    try:
        late = _signals(doc, day, now, say)
    except Exception as e:     # noqa: BLE001
        log("seller pov signal: %s" % e)
        late = True
    if out or json.dumps(doc) != before:
        no._save(doc, _path(day))                       # the trade first: a crash while sending must not buy twice
        doc["unsent"] = [t for t in out if not tg.send(t, pick=tg.SP)]
        no._save(doc, _path(day))
    return late


def _signals(doc, day, now, say):
    mark = now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0)
    mark = min(mark, dt.datetime.combine(day, LAST))
    todo = [ix for ix in RULES if ix not in doc and mark.time() >= RULES[ix]["start"] and doc.get("seen", {}).get(ix, "") < mark.strftime("%H:%M")]
    if not todo:
        return False
    w = doc.get("walls") or walls(day)
    if not w:
        if "no_walls" not in doc:
            doc["no_walls"] = True
            say("⚠️ SELLER POV: yesterday's open interest from NSE is not in yet. No NIFTY or SENSEX signal until it arrives.\n" + FOOT)
        return False
    doc["walls"] = w
    bars = {ix: [b for b in no.candles(no.INDEXES[ix]["key"], day) if b[0] + MIN <= now] for ix in {"NIFTY", *todo}}
    late = False
    for ix in todo:
        t = dt.datetime.combine(day, RULES[ix]["start"])
        while t <= mark:
            hm = t.strftime("%H:%M")
            if hm > doc.get("seen", {}).get(ix, ""):
                if min(b[-1][0] if b else t - 2 * MIN for b in (bars["NIFTY"], bars[ix])) < t - MIN:
                    late = True                          # this 5-minute candle is not complete yet
                    break
                side = side_at(ix, w, bars["NIFTY"], bars[ix], t)
                if side and now - t >= LATE * MIN:
                    doc[ix] = {"status": "missed", "side": side, "at": hm}
                    say("⚠️ SELLER POV · %s %s signal of %s was missed (phone or data was late). Do not chase it: no trade today.\n%s" % (ix, side, hm, FOOT))
                    break
                if side and week_net(day) <= WEEK_LOSS:
                    doc[ix] = {"status": "week limit", "side": side, "at": hm}
                    say("⛔ SELLER POV · %s %s signal at %s SKIPPED: this week is at %s, past the %s limit. No new trades until Monday.\n%s" % (ix, side, hm, _rs(week_net(day)), _rs(WEEK_LOSS), FOOT))
                    break
                if side:
                    p = _buy(ix, side, w, day, now, bars[ix])
                    if not p:
                        late = True                      # no option price yet: again, until LATE minutes have passed
                        break
                    doc[ix] = p
                    say(buy_text(ix, p))
                    break
                doc.setdefault("seen", {})[ix] = hm
            t += 5 * MIN
    return late


def _sample():
    """The messages with made-up numbers, through the live gate."""
    p = {"side": "CE", "symbol": "NIFTY 25900 CE (05 Jan)", "lot": 65, "entry": 210.0, "entry_at": "09:50", "stop": 190.0, "wall": 25950}
    q = {"side": "PE", "symbol": "SENSEX 84700 PE (07 Jan)", "lot": 20, "entry": 480.0, "entry_at": "10:35", "stop": 420.0, "wall": 25900}
    texts = [buy_text("NIFTY", p), buy_text("SENSEX", q), exit_text(dict(p, why="Trailing stop hit", exit_at="11:20", exit=262.0, net=net(210.0, 262.0, 65)))]
    return all([tg.send("TEST (made-up numbers)\n" + t, pick=tg.SP) for t in texts])


if __name__ == "__main__":
    if "--sample" in sys.argv:
        sys.exit(0 if _sample() else "the sample was not sent")
