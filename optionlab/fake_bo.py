"""Multi-touch FAKE BREAKOUT reversal on NIFTY and SENSEX, 5-minute candles, paper traded from 14 Dec 2026.

UNPROVEN (13 Dec 2026 backtest, real index candles, 1 futures lot after costs): run >= 0.2% on 5-min made NIFTY
+Rs 50k on 74 trades (2022-26) and SENSEX +Rs 72k on 37 (2023-26), t <= 1.5; the same rule LOST on BANKNIFTY and on
3-min candles. Best of 18 variants, so likely chance. This paper trade on real option prices is the test.
The rule:
  level   swing highs (lows) of the last 2 sessions within 0.05% of each other, 3+ touches, never CLOSED through
  break   a 5-min close beyond the level by > 0.05%
  fake    within 6 candles the price ran >= 0.2% past the level and a candle CLOSES back on the other side
  trade   resistance fake-up -> buy the ATM PUT, support fake-down -> buy the ATM CALL, at the next candle's open
  stop    the index back past the fake-break extreme (+/- 0.03%); target 2R on the index; else 15:15
  when    signals 9:45-14:30, at most 2 a day
P&L per lot on the option's real 1-minute prices after charges. Nothing here places an order.
-> data/picks/fakebo-<index>-YYYY-MM-DD.json
"""
import datetime as dt
import glob
import json
import os

from warehouse import config

TOL, BUF, MIN_RUN, LOOK, MAX_A_DAY, R_TARGET = 0.0005, 0.0003, 0.002, 6, 2, 2.0
FROM, LAST, EXIT = dt.time(9, 45), dt.time(14, 30), dt.time(15, 15)
START = dt.date(2026, 12, 14)
SET = ("NIFTY", "SENSEX")


def five(bars):
    """1-minute (ts, o, h, l, c, ...) -> 5-minute (ts, o, h, l, c), candles labelled by their start."""
    out = {}
    for b in bars:
        t = b[0].replace(minute=b[0].minute - b[0].minute % 5, second=0, microsecond=0)
        if t in out:
            o, h, l, _ = out[t][1:]
            out[t] = (t, o, max(h, b[2]), min(l, b[3]), b[4])
        else:
            out[t] = (t, b[1], b[2], b[3], b[4])
    return [out[t] for t in sorted(out)]


def scan(c5, day):
    """Signals on `day` from 5-minute candles of the 2 sessions before it plus `day` (only complete candles).
    Each: dict(i=index of the candle that closed back, entry_i=i+1, side, level, far, stop, touches, run)."""
    ts = [b[0] for b in c5]
    o, h, l, c = ([b[k] for b in c5] for k in (1, 2, 3, 4))
    n = len(c5)
    ph = [k for k in range(2, n - 2) if h[k] == max(h[k - 2:k + 3])]
    pl = [k for k in range(2, n - 2) if l[k] == min(l[k - 2:k + 3])]
    seen, out = set(), []
    for i in range(n):          # the last candle too: its signal enters at the next candle's open (live: the minute it opens)
        if ts[i].date() != day or not (FROM <= ts[i].time() <= LAST) or len(out) >= MAX_A_DAY:
            continue
        for sd, P, ext in ((-1, ph, h), (1, pl, l)):
            hit = None
            for b in range(i - 1, max(i - LOOK - 1, 0), -1):
                if ts[b].date() != day:
                    break
                pv = [k for k in P if i - 150 <= k <= b - 3]
                for L in sorted({round(ext[k], 1) for k in pv}):
                    tch = [k for k in pv if abs(ext[k] - L) / L < TOL]
                    if len(tch) < 3:
                        continue
                    lv = max(ext[k] for k in tch) if sd < 0 else min(ext[k] for k in tch)
                    first = min(tch)
                    if sd < 0:
                        if any(x > lv * (1 + TOL) for x in c[first:b]) or not c[b] > lv * (1 + TOL):
                            continue
                        if any(x < lv for x in c[b + 1:i]) or not c[i] < lv:
                            continue
                        far = max(h[b:i + 1]); run = far / lv - 1; stop = far * (1 + BUF)
                    else:
                        if any(x < lv * (1 - TOL) for x in c[first:b]) or not c[b] < lv * (1 - TOL):
                            continue
                        if any(x > lv for x in c[b + 1:i]) or not c[i] > lv:
                            continue
                        far = min(l[b:i + 1]); run = 1 - far / lv; stop = far * (1 - BUF)
                    key = (sd, round(lv, 1))
                    if key in seen:
                        continue
                    seen.add(key)
                    hit = dict(i=i, entry_i=i + 1, side="CE" if sd > 0 else "PE", level=round(lv, 2), far=round(far, 2),
                               stop=round(stop, 2), touches=len(tch), run=round(run * 100, 3))
                    break
                if hit:
                    break
            if hit and hit["run"] >= MIN_RUN * 100:
                out.append(hit)
    return out


def index_exit(c5, sig, sd_entry):
    """Index-level exit for a signal entered at the open of candle entry_i: stop, 2R target or 15:15.
    Returns (exit candle ts, index level, why) or None while still open."""
    sd = 1 if sig["side"] == "CE" else -1
    risk = abs(sd_entry - sig["stop"])
    tgt = sd_entry + sd * R_TARGET * risk
    for b in c5[sig["entry_i"]:]:
        if b[0].time() >= EXIT:
            return b[0], b[1], "15:15"
        if (b[3] <= sig["stop"]) if sd > 0 else (b[2] >= sig["stop"]):
            return b[0], sig["stop"], "stop"
        if (b[2] >= tgt) if sd > 0 else (b[3] <= tgt):
            return b[0], tgt, "2R target"
    return None


def _lite_bs():
    """Standard-library Black-Scholes, IV and year fraction, same formulas as optionlab.replay."""
    import math
    R = 0.065                                  # same rate as optionlab.replay
    cdf = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))

    def bs(S, K, T, s, call):
        if T <= 1e-6:
            return max(S - K, 0.0) if call else max(K - S, 0.0)
        d1 = (math.log(S / K) + (R + 0.5 * s * s) * T) / (s * math.sqrt(T))
        d2 = d1 - s * math.sqrt(T)
        if call:
            return S * cdf(d1) - K * math.exp(-R * T) * cdf(d2)
        return K * math.exp(-R * T) * cdf(-d2) - S * cdf(-d1)

    def iv(price, S, K, T, call):
        lo, hi = 0.01, 3.0
        if not (bs(S, K, T, lo, call) - price) * (bs(S, K, T, hi, call) - price) < 0:
            return None                       # brentq would fail here too
        for _ in range(100):
            mid = (lo + hi) / 2
            if (bs(S, K, T, lo, call) - price) * (bs(S, K, T, mid, call) - price) <= 0:
                hi = mid
            else:
                lo = mid
        return (lo + hi) / 2

    def years(t, e):
        return max((dt.datetime.combine(e, dt.time(15, 30)) - t).total_seconds() / (365 * 86400), 0.0)
    return bs, iv, years


def option_levels(t, day, strike):
    """Rough option prices when the index reaches the stop / the target: Black-Scholes at the IV implied by the
    entry price, at the entry time (no time decay counted, so a late stop costs a little more). {} if it cannot."""
    try:
        from optionlab.replay import _bs, _iv, _years
    except ImportError:          # the phone engine: no numpy / scipy / duckdb
        _bs, _iv, _years = _lite_bs()
    call = t["side"] == "CE"
    try:
        at = dt.datetime.combine(dt.date.fromisoformat(str(day)), dt.time.fromisoformat(t["entry_at"]))
        T = _years(at, dt.date.fromisoformat(t["expiry"]))
        iv = _iv(t["entry"], t["index_entry"], strike, T, call)
        if not iv or T <= 0:
            return {}
        return {"opt_stop": round(_bs(t["stop"], strike, T, iv, call), 2), "opt_target": round(_bs(t["target"], strike, T, iv, call), 2)}
    except (KeyError, ValueError, TypeError):
        return {}


def _path(index, day):
    return os.path.join(config.DATA, "picks", "fakebo-%s-%s.json" % (index.lower(), day))


def run(day=None, index="NIFTY", log=print):
    """Today's (or a past day's) fake-breakout paper trades for one index, on real option prices."""
    from optionlab import nifty_orb as no
    ix = no.INDEXES[index]
    day = day or config.today_ist()
    now = dt.datetime.now(config.IST).replace(tzinfo=None)
    p = _path(index, day)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            old = json.load(fh)
        if old.get("final"):
            return old
    doc = {"day": str(day), "index": index, "trades": [], "updated": now.strftime("%H:%M"), "final": False}
    if day < START or day.weekday() >= 5:
        return doc
    prev, d = [], day
    while len(prev) < 2 and (day - d).days < 10:          # the 2 sessions before today (holidays skipped)
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            bars = no.candles(ix["key"], d)
            if bars:
                prev = bars + prev
    raw = no.candles(ix["key"], day)
    today = [b for b in raw if b[0] + dt.timedelta(minutes=1) <= now]
    if not today:
        return doc
    c5 = five(prev + today)
    if c5[-1][0] + dt.timedelta(minutes=4) > today[-1][0]:
        c5 = c5[:-1]                                     # the last 5-min candle is still forming
    for s in scan(c5, day):
        nxt = next((b for b in raw if b[0] == c5[-1][0] + dt.timedelta(minutes=5)), None) if s["entry_i"] == len(c5) else None
        if s["entry_i"] >= len(c5) and nxt is None:
            doc["trades"].append(dict(side=s["side"], level=s["level"], signal_at=c5[s["i"]][0].strftime("%H:%M"),
                                      status="waiting", note="Entry at the next 5-min candle's open"))
            continue
        en_t, en_ix = (c5[s["entry_i"]][0], c5[s["entry_i"]][1]) if nxt is None else (nxt[0], nxt[1])   # nxt: the 5-min candle just opened
        if (en_ix - s["stop"]) * (1 if s["side"] == "CE" else -1) <= 0:
            continue                                         # opened past the stop: no trade (as in the backtest)
        strike = no.itm(round(en_ix / ix["step"]) * ix["step"], ix["step"], s["side"], day)
        cs = [x for x in no.contracts(day, index) if x["type"] == s["side"] and x["strike"] == strike and x["expiry"] >= str(day)]
        if not cs:
            doc["trades"].append(dict(side=s["side"], level=s["level"], status="error", note="No %s %d contract" % (s["side"], strike)))
            continue
        con = min(cs, key=lambda x: x["expiry"])
        opt = {b[0]: b for b in no.candles(con["key"], day)}
        ob = opt.get(en_t) or next((opt[t] for t in sorted(opt) if t >= en_t), None)
        if ob is None:
            continue
        risk = abs(en_ix - s["stop"])
        t = dict(side=s["side"], level=s["level"], touches=s["touches"], run_pct=s["run"], far=s["far"],
                 signal_at=c5[s["i"]][0].strftime("%H:%M"), entry_at=ob[0].strftime("%H:%M"), index_entry=round(en_ix, 2),
                 stop=s["stop"], target=round(en_ix + (1 if s["side"] == "CE" else -1) * R_TARGET * risk, 2),
                 symbol="%s %d %s" % (index, strike, s["side"]), expiry=con["expiry"], lot=con["lot"], key=con["key"], entry=ob[1], status="open")
        t.update(option_levels(t, day, strike))
        x = index_exit(c5, s, en_ix)
        if x:
            xb = opt.get(x[0]) or next((opt[k] for k in sorted(opt) if k >= x[0]), None) or ob
            t.update(status="closed", exit_at=x[0].strftime("%H:%M"), exit=xb[1], why=x[2], index_exit=round(x[1], 2))
            last = xb[1]
        else:
            lastb = opt[max(opt)]
            last = lastb[4]
            t.update(last=last, last_at=(lastb[0] + dt.timedelta(minutes=1)).strftime("%H:%M"))
        gross = (last - t["entry"]) * t["lot"]
        t.update(gross=round(gross), charges=no.charges(t["entry"], last, t["lot"]))
        t["net"] = round(gross - t["charges"])
        doc["trades"].append(t)
    doc["final"] = day < now.date() or now.time() >= dt.time(15, 20)
    doc["net"] = sum(t.get("net", 0) for t in doc["trades"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, default=str)
    return doc


def history():
    """Every saved day, newest first, for the app."""
    out = []
    for f in glob.glob(os.path.join(config.DATA, "picks", "fakebo-*.json")):
        with open(f, encoding="utf-8") as fh:
            out.append(json.load(fh))
    return sorted(out, key=lambda d: (d["day"], d["index"]), reverse=True)


def _rs(x):
    return ("+" if x > 0 else "−" if x < 0 else "") + "Rs " + format(abs(int(round(x))), ",")


def messages(day, index, t):
    """Telegram texts for one trade: (entry, exit or None)."""
    sd = "resistance" if t["side"] == "PE" else "support"
    entry = ("🔁 FAKE BREAKOUT · %s · BUY %s\n%s\n"
             "Level %s (%s) hit %d times, broke %s by %.2f%% and closed back inside on the %s 5-min candle.\n"
             "Entry %s: option Rs %s (index %s)\n"
             "Stop: index %s %s%s · Target 2R: index %s%s · else exit 15:15\n"
             "Lot %d · expiry %s\nUnproven paper trial. Not investment advice."
             % (index, t["side"], t["symbol"], format(t["level"], ",.2f"), sd, t["touches"],
                "above" if t["side"] == "PE" else "below", t["run_pct"], t["signal_at"], t["entry_at"], t["entry"],
                format(t["index_entry"], ",.2f"), "above" if t["side"] == "PE" else "below", format(t["stop"], ",.2f"),
                " (option ≈ Rs %s)" % t["opt_stop"] if t.get("opt_stop") else "", format(t["target"], ",.2f"),
                " (option ≈ Rs %s)" % t["opt_target"] if t.get("opt_target") else "", t["lot"], t["expiry"]))
    if t.get("status") != "closed":
        return entry, None
    why = {"stop": "Stop-loss (index back past the fake-break extreme)", "2R target": "Target 2R reached", "15:15": "Time exit 15:15"}[t["why"]]
    ex = ("%s FAKE BREAKOUT CLOSED · %s\n%s · %s\nBought %s at Rs %s → sold %s at Rs %s\n"
          "Net %s for 1 lot (charges Rs %s)\nUnproven paper trial. Not investment advice."
          % ("✅" if t["net"] > 0 else "❌", index, t["symbol"], why, t["entry_at"], t["entry"], t["exit_at"], t["exit"],
             _rs(t["net"]), t["charges"]))
    return entry, ex


def alerts(doc, log=print):
    """Telegram: a BUY card when a trade opens and a CLOSED card when it ends, once each (state/picks/telegram-pick-fakebo-DAY.json)."""
    from optionlab import pick_alerts as pa, pick_cards as pc
    if not pa._on() or doc.get("day", "") < str(START):
        return
    p, st = pa._state("fakebo-" + doc["day"])
    for t in doc.get("trades", []):
        if t.get("entry") is None:
            continue
        en, ex = messages(doc["day"], doc["index"], t)
        k = "%s:%s:%s" % (doc["index"], t["entry_at"], t["side"])
        if "buy:" + k not in st["sent"] and pa._post(lambda: pc.fb_buy(t, doc["index"]),
                                                      "Fake breakout · %s · BUY %s" % (doc["index"], t["symbol"]), en, False):
            st["sent"].append("buy:" + k)
            log("telegram fake breakout: BUY %s" % t["symbol"])
        if ex and "exit:" + k not in st["sent"] and pa._post(lambda: pc.fb_result(t, doc["index"]),
                                                             "Fake breakout · %s · closed %s" % (doc["index"], _rs(t["net"])), ex, False):
            st["sent"].append("exit:" + k)
            log("telegram fake breakout: closed %s %s" % (t["symbol"], t["net"]))
    pa._save(p, st)


if __name__ == "__main__":
    import sys
    if "--sample" in sys.argv:          # a real past trade (SENSEX 9 Dec 2026, real option prices), marked SAMPLE
        from optionlab.telegram_alerts import send
        t = {"side": "PE", "level": 84743.38, "touches": 3, "run_pct": 0.215, "signal_at": "09:55", "entry_at": "10:00",
             "index_entry": 84719.94, "stop": 84951.17, "target": 84257.48, "symbol": "SENSEX 84700 PE", "expiry": "2026-12-17",
             "lot": 20, "entry": 665.35, "status": "closed", "exit_at": "13:45", "exit": 821.85, "why": "2R target",
             "charges": 76.33, "net": 3054}
        t.update(option_levels(t, "2026-12-09", 84700))
        from optionlab import pick_cards as pc
        from optionlab.telegram_alerts import send_photo
        ok = [send("SAMPLE: the FAKE BREAKOUT cards from 14 Dec (NIFTY & SENSEX paper trial). "
                   "A real past trade: SENSEX, Wed 9 Dec 2026, real option prices.", pick=True),
              send_photo(pc.fb_buy(t, "SENSEX"), "SAMPLE · Fake breakout · SENSEX · BUY %s" % t["symbol"], pick=True),
              send_photo(pc.fb_result(t, "SENSEX"), "SAMPLE · Fake breakout · SENSEX · closed %s" % _rs(t["net"]), pick=True)]
        print("sent %d of 3" % sum(ok))
        sys.exit(0 if all(ok) else 1)
