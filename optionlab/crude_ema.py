"""MCX crude oil paper trial (UNPROVEN, added 4 Dec 2026): EMA 9/21 cross on 1-hour candles of the near-month CRUDEOIL future.

Backtest on WTI as a proxy (Jul 2024 - Dec 2026, IST 09:00-23:30): 336 trades, 48% win, +Rs 2.7 L for 1 lot after costs,
t 2.06 and positive in all 3 years, but about 25 crude rules were tried, so one t-2 result is what luck alone gives;
5-minute versions lost. This paper trade on real MCX candles is the test.
  signal  a completed hourly candle where EMA9 crosses EMA21 (both candles of the cross on the same session day)
  entry   the next hourly candle's open: BUY on an up cross, SELL on a down cross; 1 lot CRUDEOIL futures (100 bbl)
  exit    the next opposite cross (at the following candle's open, and the new side is taken there), else the session's
          last candle close (flat every night)
P&L per lot after Zerodha-style MCX futures charges. Nothing here places an order.

-> docs/data/crude.json (the app reads it) ; python -m optionlab.crude_ema [--force] [--day YYYY-MM-DD]
"""
import datetime as dt
import json
import os
import sys
import urllib.parse

from warehouse import config, net

LIST = "https://assets.upstox.com/market-quote/instruments/exchange/MCX.json.gz"
HIST = "https://api.upstox.com/v3/historical-candle/%s/hours/1/%s/%s"
TODAY = "https://api.upstox.com/v3/historical-candle/intraday/%s/hours/1"
OUT = os.path.join(config.ROOT, "docs", "data", "crude.json")
FAST, SLOW, ROLL_DAYS, KEEP_DAYS = 9, 21, 4, 120
RULE = "EMA 9/21 cross on 1-hour candles · enter next candle open · exit on the opposite cross or the session close"


def session_day(now):
    """The MCX session a moment belongs to (the evening runs past midnight in US summer)."""
    return (now - dt.timedelta(hours=1)).date()


def contract(day):
    """Near-month CRUDEOIL future, rolled ROLL_DAYS before expiry."""
    rows = json.loads(net.get(LIST, timeout=120).decode("utf-8"))
    fut = sorted((x for x in rows if x.get("segment") == "MCX_FO" and x.get("asset_symbol") == "CRUDEOIL"
                  and x.get("instrument_type") == "FUT"), key=lambda x: x["expiry"])
    for x in fut:
        exp = dt.datetime.fromtimestamp(x["expiry"] / 1000, config.IST).date()
        if exp - dt.timedelta(days=ROLL_DAYS) > day:
            return {"key": x["instrument_key"], "symbol": x["trading_symbol"], "expiry": exp.isoformat(), "lot": int(x["lot_size"])}
    raise RuntimeError("no CRUDEOIL future found")


def candles(key, day):
    """Hourly candles (ts, open, high, low, close) for the 14 days to `day`, oldest first, IST wall clock."""
    k = urllib.parse.quote(key, safe="")
    rows = (net.get_json(HIST % (k, day.isoformat(), (day - dt.timedelta(days=14)).isoformat())).get("data") or {}).get("candles") or []
    if day >= config.today_ist() - dt.timedelta(days=1):     # today's candles are only in the intraday feed
        try:
            rows += (net.get_json(TODAY % k).get("data") or {}).get("candles") or []
        except OSError:
            pass
    out = {}
    for c in rows:
        out[dt.datetime.fromisoformat(c[0]).replace(tzinfo=None)] = tuple(float(v) for v in c[1:5])
    return [(t,) + out[t] for t in sorted(out)]


def ema(xs, n):
    a, out = 2 / (n + 1), []
    for x in xs:
        out.append(x if not out else out[-1] + a * (x - out[-1]))
    return out


def charges(entry, exit_, lot):
    """MCX futures, 1 lot: Rs 20 an order, CTT 0.01% of the sell side, MCX 0.0021% each side, stamp 0.002% of the buy, GST."""
    n_buy, n_sell = entry * lot, exit_ * lot          # the same whichever side is bought first, to a rounding
    brk, exch = 40.0, 0.000021 * (n_buy + n_sell)
    return round(brk + 0.0001 * n_sell + exch + 0.00002 * n_buy + 0.18 * (brk + exch), 2)


def trades(bars, day, settled):
    """Replay the rule on `day`'s completed candles. bars: all candles, the last of the day maybe still forming."""
    closes = [b[4] for b in bars]
    f, s = ema(closes, FAST), ema(closes, SLOW)
    today = [i for i, b in enumerate(bars) if session_day(b[0] + dt.timedelta(hours=1)) == day]
    done = today if settled else today[:-1]                 # the newest candle is still forming until the session ends
    out, pos = [], None
    for i in done:
        if i == 0 or i - 1 not in today:
            continue
        cross = 1 if f[i] > s[i] and f[i - 1] <= s[i - 1] else -1 if f[i] < s[i] and f[i - 1] >= s[i - 1] else 0
        if not cross or i + 1 not in today:                 # no candle left today to act on
            continue
        nxt = bars[i + 1]
        if pos and pos["dir"] == -cross:
            pos.update(exit=nxt[1], exit_at=nxt[0].isoformat(), why="Opposite cross")
            pos = None
        if pos is None:
            pos = {"dir": cross, "side": "BUY" if cross == 1 else "SELL", "entry": nxt[1], "entry_at": nxt[0].isoformat(),
                   "signal_at": bars[i][0].isoformat(), "ema_fast": round(f[i], 2), "ema_slow": round(s[i], 2)}
            out.append(pos)
    if pos and settled:
        last = bars[today[-1]]
        pos.update(exit=last[4], exit_at=last[0].isoformat(), why="Session close")   # close of the day's last candle
    return out


def run(now=None, log=print, send=None):
    now = now or dt.datetime.now(config.IST).replace(tzinfo=None)
    day = session_day(now)
    if day.weekday() >= 5:
        log("crude: weekend")
        return None
    try:
        with open(OUT, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        doc = {"days": {}}
    c = (doc["days"].get(day.isoformat()) or {}).get("contract") or contract(day)
    bars = [b for b in candles(c["key"], day) if session_day(b[0] + dt.timedelta(hours=1)) <= day]
    if not any(session_day(b[0] + dt.timedelta(hours=1)) == day for b in bars):
        log("crude: no candles for %s (holiday?)" % day)
        return None
    settled = now >= dt.datetime.combine(day, dt.time(23, 58))
    old = {t["entry_at"]: t for t in (doc["days"].get(day.isoformat()) or {}).get("trades", [])}
    last = bars[-1][4]
    ts = trades(bars, day, settled)
    for t in ts:
        t["sent"] = old.get(t["entry_at"], {}).get("sent", [])
        x = t.get("exit", last)
        t["pnl"] = round((x - t["entry"]) * t["dir"] * c["lot"] - charges(t["entry"], x, c["lot"]), 2)
        t["status"] = "closed" if "exit" in t else "open"
    doc["days"][day.isoformat()] = {"contract": c, "trades": ts, "last": last, "last_at": bars[-1][0].isoformat(), "settled": settled}
    doc["days"] = dict(sorted(doc["days"].items())[-KEEP_DAYS:])
    closed = [t for d in doc["days"].values() for t in d["trades"] if t["status"] == "closed"]
    doc.update(rule=RULE, status="UNPROVEN paper trial since 2026-12-04", updated=now.isoformat(timespec="minutes"),
               summary={"trades": len(closed), "wins": sum(t["pnl"] > 0 for t in closed), "net": round(sum(t["pnl"] for t in closed), 2)})
    if send:
        for t in ts:
            for ev, text in alerts(t, c):
                if ev not in t["sent"] and send(text):
                    t["sent"].append(ev)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    log("crude %s: %d trades, %s, last %.0f" % (day, len(ts), "settled" if settled else "live", last))
    return doc


def alerts(t, c):
    head = "🛢 CRUDE OIL · paper trial (unproven)\n"
    foot = "\n%s · 1 lot = %d bbl · exit on the opposite hourly cross or the session close\nPaper trade. Not investment advice." % (
        c["symbol"], c["lot"])
    yield "entry", head + "%s 1 lot at %s (%s candle open)\nEMA9 %s EMA21 on the %s hourly candle%s" % (
        t["side"], format(t["entry"], ",.0f"), t["entry_at"][11:16], "crossed above" if t["dir"] == 1 else "crossed below",
        t["signal_at"][11:16], foot)
    if t["status"] == "closed":
        yield "exit", head + "CLOSED %s at %s (%s, %s candle)\nEntry %s → P&L %s₹%s after charges%s" % (
            t["side"], format(t["exit"], ",.0f"), t["why"].lower(), t["exit_at"][11:16], format(t["entry"], ",.0f"),
            "+" if t["pnl"] >= 0 else "−", format(abs(round(t["pnl"])), ","), foot)


def _self_check():
    t0 = dt.datetime(2026, 12, 7, 9)
    closes = [100] * 30 + [101, 102, 103, 104, 105, 104, 102, 99, 96, 93, 92]
    bars = [(t0 + dt.timedelta(hours=h - 30), c, c, c, c) for h, c in enumerate(closes)]
    ts = trades(bars, t0.date(), True)
    assert [t["side"] for t in ts] == ["BUY", "SELL"] and ts[0]["why"] == "Opposite cross" and ts[1]["why"] == "Session close", ts
    assert ts[1]["entry"] == ts[0]["exit"]


if __name__ == "__main__":
    _self_check()
    a = sys.argv[1:]
    when = None
    if "--day" in a:                                  # replay a past session
        when = dt.datetime.combine(dt.date.fromisoformat(a[a.index("--day") + 1]) + dt.timedelta(days=1), dt.time(0, 30))
    from optionlab.telegram_alerts import send
    run(when, send=None if "--quiet" in a else send)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        from cloud.__main__ import _git_push
        _git_push(["docs/data/crude.json"], "Crude paper trial: %s" % dt.datetime.now(config.IST).strftime("%Y-%m-%d %H:%M IST"))
