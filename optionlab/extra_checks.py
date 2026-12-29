"""Four extra SKIP checks on the 3-minute confirm trade (user's choice, 29 Dec 2026, added WITHOUT a backtest: unproven).

  results     the stock's results board meeting is today, or was after the previous session began
  sector      the stock's NSE sector index is not on the breakout's side of its previous close
  option cost the option's implied volatility is over IV_MAX times its own median of the last month
  spread      the option's buy-sell gap is over SPREAD_MAX % (needs the phone's Upstox token), looked at when buying

A check without data never blocks a trade: it is named on the BUY message instead. Skipped trades are still recorded
("quiet", with the reason), so new days show whether the skips help. Standard library only (phone).
"""
import datetime as dt
import math
import os
import urllib.parse

from warehouse import config, net
from warehouse.loaders import minute

from . import nifty_orb as no

IV_MAX, SPREAD_MAX, IV_DAYS = 1.3, 2.0, 5      # shortcut: 5 traded days are enough, a new monthly series has few
SECTOR = {"BSE": "Nifty Capital Mkt", "ANGELONE": "Nifty Capital Mkt", "MCX": "Nifty Capital Mkt", "RECLTD": "Nifty Fin Service",
          "POLICYBZR": "Nifty Fin Service", "PNB": "Nifty PSU Bank", "LAURUSLABS": "Nifty Pharma", "ADANIENT": "Nifty Metal",
          "APLAPOLLO": "Nifty Metal", "ABB": "Nifty Energy", "GODREJPROP": "Nifty Realty", "SWIGGY": "Nifty Internet",
          "TATAELXSI": "Nifty IT", "DATAPATTNS": "Nifty Ind Defence", "KALYANKJIL": "NIFTY CONSR DURBL"}
DAILY = "https://api.upstox.com/v3/historical-candle/%s/days/1/%s/%s"
QUOTE = "https://api.upstox.com/v2/market-quote/quotes?instrument_key=%s"
EVENTS = "https://www.nseindia.com/api/event-calendar?index=equities&from_date=%s&to_date=%s"
_DAILY, _RESULTS = {}, {}


def daily(key, day):
    """[(date, close, volume)] of the sessions before `day`, about a month and a half."""
    if (key, day) not in _DAILY:
        minute._throttle()
        doc = net.get_json(DAILY % (urllib.parse.quote(key, safe=""), day - dt.timedelta(days=1), day - dt.timedelta(days=40)), *no.LIVE_NET)
        _DAILY[(key, day)] = sorted((dt.date.fromisoformat(c[0][:10]), float(c[4]), float(c[5] or 0)) for c in doc["data"]["candles"])
    return _DAILY[(key, day)]


def results_dates(day):
    """{symbol: [results board-meeting dates]} around `day`, from NSE's event calendar (one download a day)."""
    if day not in _RESULTS:
        f = lambda n: (day + dt.timedelta(days=n)).strftime("%d-%m-%Y")
        out = {}
        for x in net.get_json(EVENTS % (f(-7), f(1)), 15, 3):
            if "result" in (x["purpose"] + " " + x["bm_desc"]).lower():
                out.setdefault(x["symbol"], []).append(dt.datetime.strptime(x["date"], "%d-%b-%Y").date())
        _RESULTS[day] = out
    return _RESULTS[day]


def warm(day, stocks, log=print):
    """Before the first breakout: the results dates (only loaded here, a slow NSE must not delay a BUY) and the daily closes."""
    for f, a in [(results_dates, (day,))] + [(daily, (stocks[i], day)) for i in stocks] + \
                [(daily, ("NSE_INDEX|" + n, day)) for n in sorted(set(SECTOR.values()))]:
        try:
            f(*a)
        except Exception as e:     # noqa: BLE001
            log("extra checks warm-up %s: %s" % (a[0], str(e)[:80]))


def _price(S, K, T, v, call, r=0.065):
    d = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T))
    n = lambda x: (1 + math.erf(x / math.sqrt(2))) / 2
    c = S * n(d) - K * math.exp(-r * T) * n(d - v * math.sqrt(T))
    return c if call else c - S + K * math.exp(-r * T)


def iv(px, S, K, T, call):
    """Implied volatility; None if the price has no time value to read it from."""
    lo, hi = 0.03, 4.0
    if T <= 0 or not _price(S, K, T, lo, call) < px < _price(S, K, T, hi, call):
        return None
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if _price(S, K, T, m, call) < px else (lo, m)
    return lo


def _years(t, expiry):
    return (dt.datetime.combine(dt.date.fromisoformat(expiry), dt.time(15, 30)) - t).total_seconds() / (365 * 86400)


def results(index, key, side, at, day, now, opt):
    if index not in SECTOR:                       # an index has no results
        return None
    prev = daily(key, day)[-1][0]
    d = next((d for d in _RESULTS[day].get(index, []) if prev <= d <= day), None)
    return "results on %s" % d.strftime("%d %b") if d else None


def sector(index, key, side, at, day, now, opt):
    if index not in SECTOR:
        return None
    k = "NSE_INDEX|" + SECTOR[index]
    px, prev = [b for b in no.candles(k, day) if b[0].strftime("%H:%M") <= at][-1][4], daily(k, day)[-1][1]
    return None if (px > prev if side == "CE" else px < prev) else "%s is %+.2f%%, against the %s" % (SECTOR[index], 100 * (px / prev - 1), side)


def option_cost(index, key, side, at, day, now, opt):
    live = lambda k: {b[0]: b[4] for b in no.candles(k, day) if b[5] > 0 or k == key}
    under, o = live(key), live(opt["key"])
    t = max(x for x in o if x in under)
    v = iv(o[t], under[t], opt["strike"], _years(t, opt["expiry"]), side == "CE")
    close = {d: c for d, c, _ in daily(key, day)}
    past = [iv(c, close[d], opt["strike"], _years(dt.datetime.combine(d, dt.time(15, 30)), opt["expiry"]), side == "CE")
            for d, c, vol in daily(opt["key"], day)[-21:] if vol > 0 and d in close]
    past = sorted(x for x in past if x)
    if v is None or len(past) < IV_DAYS:
        raise ValueError("%d days to compare with" % len(past))
    m = past[len(past) // 2]
    return "option costly: volatility %.0f%% vs its usual %.0f%%" % (100 * v, 100 * m) if v > IV_MAX * m else None


def run(index, key, side, at, day, now, opt, log=print):
    """At the breakout -> {"skip": why or None, "unknown": [checks without data]}."""
    out = {"skip": None, "unknown": []}
    for name, f in (("results date", results), ("sector", sector), ("option cost", option_cost)):
        try:
            out["skip"] = out["skip"] or f(index, key, side, at, day, now, opt)
        except Exception as e:     # noqa: BLE001 - no data never blocks a trade
            out["unknown"].append(name)
            log("extra check %s %s: no data (%s %s)" % (index, name, type(e).__name__, str(e)[:80]))
    return out


def spread(key, log=print):
    """The option's buy-sell gap now, % of its middle price; 100 = nobody on one side; None = not known."""
    tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN")
    if not tok:
        return None
    try:
        doc = net.json.loads(net.get(QUOTE % urllib.parse.quote(key, safe=""), 2, 1, {"Accept": "application/json", "Authorization": "Bearer " + tok}))
        d = next(iter(doc["data"].values()))["depth"]
        b, a = float(d["buy"][0]["price"]), float(d["sell"][0]["price"])
        return round(200 * (a - b) / (a + b), 2) if a > 0 and b > 0 else 100.0
    except Exception as e:     # noqa: BLE001
        log("extra check spread: no data (%s %s)" % (type(e).__name__, str(e)[:80]))
        return None


def wide(sp):
    return "buy-sell gap %.1f%% is over %g%%" % (sp, SPREAD_MAX) if sp is not None and sp > SPREAD_MAX else None
