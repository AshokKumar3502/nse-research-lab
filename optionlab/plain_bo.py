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
    lines += ["%s %s" % ("✅" if ok else "❌", n) for n, ok in zip(CHECKS, s["checks"])]
    lines.append("Score %s, %s-%s: %s trades, %s%% won, avg %+.2f%% to 15:15 after costs (underlying)." % (
        lab, BANDS["from"][:4], BANDS["to"][:4], format(b["trades"], ","), b["win_pct"], b["avg_pct"]))
    lines.append("No filters, info only. Paper. Not investment advice.")
    return "\n".join(lines)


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


_selftest()
