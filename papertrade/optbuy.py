"""Option-buying paper tests (user's choice, 8 Dec 2026), timed with Black-Scholes implied volatility. UNPROVEN.

  nifty-squeeze       NIFTY: 5-day volatility <= 0.6 x 20-day volatility and ATM IV rank <= 50 -> buy the ATM CE + PE
                      of the next weekly expiry (6-13 days away) at the close; sell both at the close 4 sessions later.
                      2019-2026 test: 80 trades, +Rs 1,757 a lot (65) after costs, t about 1.4, a few big wins.
  banknifty-breakout  BANKNIFTY: close above the previous 20-day high (below the 20-day low) and IV rank <= 50 -> buy
                      the ATM CE (PE) of the nearest expiry 6+ days away at the close; sell at the close 2 sessions later.
                      2019-2026 test: 132 trades, +Rs 1,182 a lot (30), t 2.28 vs a coin-flip side.
  sensex-squeeze      SENSEX, looser squeeze: 5-day vol <= 0.7 x 20-day and IV rank <= 70 -> buy the ATM CE + PE of the
                      nearest expiry 6-13 days away at the close; sell both at the close 4 sessions later.
                      Aug 2024 - Nov 2026 test: 39 trades, +Rs 3,005 a lot (20), t 1.07; 8 trades made +Rs 68,553 of it.
                      SENSEX options trade on BSE, so prices come from BSE's daily derivatives file (bse_day), not
                      the warehouse; the SENSEX close is the file's underlying price.

Fills are NSE's daily closing prices, as in the backtest; on expiry day an option is valued at intrinsic (the
exchange's expiry-day close is a stale last trade). IV rank = today's ATM straddle IV against the previous 250 days.
The cloud keeps only 30 days of option prices, so the daily IV history lives in data/picks/optbuy-iv.json (seeded
from the full warehouse; the evening run adds each new day). One trade at a time per rule.
-> data/picks/optbuy-<rule>-<date>.json; papertrade/book.py turns them into trades (kind 'optbuy').
"""
import datetime
import csv
import glob
import io
import json
import math
import os
import urllib.request

from scipy.optimize import brentq
from scipy.stats import norm

from warehouse import config

PICKS = os.path.join(config.DATA, "picks")
IV_FILE = os.path.join(PICKS, "optbuy-iv.json")
R = 0.065
INDEX = {"NIFTY": {"idx": "Nifty 50", "lot": 65, "dte": (6, 13), "slip": 1.0},
         "BANKNIFTY": {"idx": "Nifty Bank", "lot": 30, "dte": (6, 40), "slip": 2.0},
         "SENSEX": {"idx": None, "lot": 20, "dte": (6, 13), "slip": 2.0}}
RULES = {"nifty-squeeze": {"index": "NIFTY", "hold": 4, "title": "NIFTY squeeze straddle"},
         "banknifty-breakout": {"index": "BANKNIFTY", "hold": 2, "title": "BANKNIFTY breakout"},
         "sensex-squeeze": {"index": "SENSEX", "hold": 4, "title": "SENSEX squeeze straddle (looser)", "max_ratio": 0.7, "max_rank": 70}}
MAX_RV_RATIO, MAX_IV_RANK = 0.6, 50
BSE_URL = "https://www.bseindia.com/download/BhavCopy/Derivative/BhavCopy_BSE_FO_0_0_0_%s_F_0000.CSV"
BSE_HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
           "Referer": "https://www.bseindia.com/"}


def _bs(S, K, T, s, kind):
    d1 = (math.log(S / K) + (R + s * s / 2) * T) / (s * math.sqrt(T))
    d2 = d1 - s * math.sqrt(T)
    return S * norm.cdf(d1) - K * math.exp(-R * T) * norm.cdf(d2) if kind == "CE" else K * math.exp(-R * T) * norm.cdf(-d2) - S * norm.cdf(-d1)


def straddle_iv(price, S, K, T):
    try:
        return brentq(lambda s: _bs(S, K, T, s, "CE") + _bs(S, K, T, s, "PE") - price, 0.01, 3.0)
    except ValueError:
        return None


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _save(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(path + ".tmp", path)


def closes(con, ix, upto, n=260, hist=None):
    """[(date, close)] of the index, oldest first, the last n sessions up to `upto`."""
    if ix == "SENSEX":
        c = (hist or _load(IV_FILE, {})).get("SENSEX-close", {})
        return [(k, c[k]) for k in sorted(c) if c[k] and k <= str(upto)][-n:]
    rows = con.execute("SELECT date, close FROM idx_daily WHERE index_name = ? AND date <= ? ORDER BY date DESC LIMIT ?",
                       [INDEX[ix]["idx"], upto, n]).fetchall()
    return rows[::-1]


def atm(con, ix, d):
    """The day's ATM contract pair for the rule's expiry window: dict(expiry, K, ce, pe, S, iv) or None."""
    c = INDEX[ix]
    S = con.execute("SELECT close FROM idx_daily WHERE index_name = ? AND date = ?", [c["idx"], d]).fetchone()
    if not S:
        return None
    S = float(S[0])
    lo, hi = d + datetime.timedelta(days=c["dte"][0]), d + datetime.timedelta(days=c["dte"][1])
    e = con.execute("SELECT min(expiry) FROM fo_options WHERE symbol = ? AND date = ? AND expiry BETWEEN ? AND ?", [ix, d, lo, hi]).fetchone()[0]
    if e is None:
        return None
    rows = con.execute("""SELECT strike, option_type, close FROM fo_options WHERE symbol = ? AND date = ? AND expiry = ? AND close > 0""",
                       [ix, d, e]).fetchall()
    px = {}
    for k, t, v in rows:
        px.setdefault(float(k), {})[t] = float(v)
    both = [k for k, v in px.items() if "CE" in v and "PE" in v]
    if not both:
        return None
    K = min(both, key=lambda k: abs(k - S))
    if abs(K - S) > (100 if ix == "NIFTY" else 200):
        return None
    ce, pe = px[K]["CE"], px[K]["PE"]
    iv = straddle_iv(ce + pe, S, K, (e - d).days / 365)
    return {"expiry": str(e), "K": K, "ce": ce, "pe": pe, "S": S, "iv": iv}


def bse_day(d):
    """SENSEX options from BSE's derivatives bhavcopy for day d: (SENSEX close, {(expiry, strike, type): close of contracts
    that traded}), or None when BSE published no file for the day (holiday). Network errors raise."""
    raw = urllib.request.urlopen(urllib.request.Request(BSE_URL % d.strftime("%Y%m%d"), headers=BSE_HDR), timeout=60).read()
    if not raw.startswith(b"TradDt"):
        return None
    S, px = None, {}
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        if r.get("TckrSymb") != "SENSEX" or r.get("FinInstrmTp") != "IDO":
            continue
        S = float(r["UndrlygPric"])
        if float(r["TtlTradgVol"] or 0) > 0 and float(r["ClsPric"] or 0) > 0:
            px[(r["XpryDt"], float(r["StrkPric"]), r["OptnTp"])] = float(r["ClsPric"])
    return (S, px) if S else None


def sensex_atm(d, S, px):
    """bse_day's prices -> the ATM pair of the nearest expiry 6-13 days away: dict(expiry, K, ce, pe, S, iv) or None."""
    lo, hi = str(d + datetime.timedelta(days=6)), str(d + datetime.timedelta(days=13))
    es = sorted({e for e, _, _ in px if lo <= e <= hi})
    if not es:
        return None
    e = es[0]
    both = [k for (x, k, t) in px if x == e and t == "CE" and (e, k, "PE") in px]
    if not both:
        return None
    K = min(both, key=lambda k: abs(k - S))
    if abs(K - S) > 200:
        return None
    ce, pe = px[(e, K, "CE")], px[(e, K, "PE")]
    return {"expiry": e, "K": K, "ce": ce, "pe": pe, "S": S, "iv": straddle_iv(ce + pe, S, K, (datetime.date.fromisoformat(e) - d).days / 365)}


def update_sensex(con, hist, log=print):
    """Fetch every NSE session since the last SENSEX day (at most 40 days back) from BSE: SENSEX close, ATM IV, and the
    closes of the contracts an open SENSEX pick holds (kept in the pick file, as the warehouse has no BSE prices)."""
    h, cl = hist.setdefault("SENSEX", {}), hist.setdefault("SENSEX-close", {})
    start = max(max(cl) if cl else "", str(datetime.date.today() - datetime.timedelta(days=40)))
    days = [d for (d,) in con.execute("SELECT date FROM idx_daily WHERE index_name = 'Nifty 50' AND date > ? ORDER BY date", [start]).fetchall()]
    picks = [(path, _load(path, None)) for path in sorted(glob.glob(os.path.join(PICKS, "optbuy-sensex-*.json")))]
    n = 0
    for d in days:
        try:
            r = bse_day(d)
        except Exception as e:  # noqa: BLE001 - retried next evening (later days wait, so none is skipped)
            log("option buying: BSE file for %s failed (%s)" % (d, e))
            break
        cl[str(d)] = r[0] if r else None
        if not r:
            continue
        n += 1
        S, px = r
        a = sensex_atm(d, S, px)
        if a and a["iv"]:
            h[str(d)] = {"iv": round(a["iv"], 5), "S": S, "K": a["K"], "expiry": a["expiry"], "ce": a["ce"], "pe": a["pe"]}
        for path, p in picks:
            if p and p["session"] < str(d) <= p["expiry"] and len(p.get("closes", {})) < p["hold"]:
                p.setdefault("closes", {})[str(d)] = {"%g%s" % (l["strike"], l["type"]): px.get((p["expiry"], float(l["strike"]), l["type"]))
                                                      for l in p["legs"]}
                _save(path, p)
    log("option buying: SENSEX +%d day(s) from BSE, %d IV days in all" % (n, len(h)))


def update_iv(con, since=None, log=print):
    """Add every missing day's ATM IV (all indexes) to the history file."""
    hist = _load(IV_FILE, {})
    try:
        update_sensex(con, hist, log)
    except Exception as e:  # noqa: BLE001 - NIFTY / BANKNIFTY must not depend on BSE
        log("option buying: SENSEX update failed (%s)" % e)
    for ix in INDEX:
        if ix == "SENSEX":
            continue
        h = hist.setdefault(ix, {})
        start = since or (max(h) if h else str(datetime.date.today() - datetime.timedelta(days=60)))
        days = [d for (d,) in con.execute("""SELECT DISTINCT date FROM fo_options WHERE symbol = ? AND date >= ? ORDER BY date""",
                                          [ix, start]).fetchall()]
        n = 0
        for d in days:
            if str(d) in h:
                continue
            a = atm(con, ix, d)
            if a and a["iv"]:
                h[str(d)] = {"iv": round(a["iv"], 5), "S": a["S"], "K": a["K"], "expiry": a["expiry"]}
                n += 1
        log("option buying: IV history %s +%d day(s), %d in all" % (ix, n, len(h)))
    _save(IV_FILE, hist)
    return hist


def iv_rank(h, d):
    """Percent of the previous 250 days' IV below day d's IV; None with under 120 days of history."""
    ks = sorted(k for k in h if k < d)[-250:]
    if d not in h or len(ks) < 120:
        return None
    return 100.0 * sum(h[k]["iv"] < h[d]["iv"] for k in ks) / len(ks)


def _vol(c):
    r = [math.log(b / a) for a, b in zip(c[:-1], c[1:])]
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252)


def signal(con, rule, d, hist):
    """The rule's legs for day d ([(strike, 'CE'/'PE')]) and why, or (None, why)."""
    ix = RULES[rule]["index"]
    cfg = RULES[rule]
    cl = [float(c) for _, c in closes(con, ix, d, 22, hist)]
    if len(cl) < 22:
        return None, "not enough index history"
    rank = iv_rank(hist.get(ix, {}), str(d))
    if rank is None:
        return None, "no IV rank for %s" % d
    a = hist[ix][str(d)]
    if rule.endswith("squeeze"):
        ratio = _vol(cl[-6:]) / _vol(cl[-21:])
        why = "5-day vol / 20-day vol %.2f, IV %.1f%%, IV rank %.0f" % (ratio, a["iv"] * 100, rank)
        if ratio <= cfg.get("max_ratio", MAX_RV_RATIO) and rank <= cfg.get("max_rank", MAX_IV_RANK):
            return [(a["K"], "CE"), (a["K"], "PE")], why
        return None, why
    hi, lo, c = max(cl[-21:-1]), min(cl[-21:-1]), cl[-1]
    why = "close %.0f vs 20-day high %.0f / low %.0f, IV %.1f%%, IV rank %.0f" % (c, hi, lo, a["iv"] * 100, rank)
    if rank <= MAX_IV_RANK and (c > hi or c < lo):
        return [(a["K"], "CE" if c > hi else "PE")], why
    return None, why


def _sessions_after(con, ix, d, hist=None):
    if ix == "SENSEX":
        return [datetime.date.fromisoformat(k) for k, _ in closes(con, ix, "9999", 10 ** 6, hist) if k > str(d)]
    return [x for (x,) in con.execute("SELECT date FROM idx_daily WHERE index_name = ? AND date > ? ORDER BY date",
                                      [INDEX[ix]["idx"], d]).fetchall()]


def run(con, log=print):
    """Evening: refresh the IV history, then a new pick per rule if it fires today and the rule has no open trade."""
    hist = update_iv(con, log=log)
    out = []
    for rule, cfg in RULES.items():
        ix = cfg["index"]
        d = con.execute("SELECT max(date) FROM fo_options WHERE symbol = ?", ["NIFTY" if ix == "SENSEX" else ix]).fetchone()[0]
        if ix == "SENSEX" and not (hist.get("SENSEX-close") or {}).get(str(d)):
            log("option buying %s: no BSE prices for %s yet" % (rule, d))
            continue
        prev = sorted(glob.glob(os.path.join(PICKS, "optbuy-%s-*.json" % rule)))
        if prev:
            pd_ = datetime.date.fromisoformat(os.path.basename(prev[-1])[-15:-5])
            if pd_ >= d or len(_sessions_after(con, ix, pd_, hist)) < cfg["hold"]:
                log("option buying %s: trade from %s still open" % (rule, pd_))
                continue
        legs, why = signal(con, rule, d, hist)
        if not legs:
            log("option buying %s: no signal on %s (%s)" % (rule, d, why))
            continue
        a = hist[ix][str(d)]
        px = {"CE": a.get("ce"), "PE": a.get("pe")}
        for t in ([] if ix == "SENSEX" else px):
            r = con.execute("SELECT close FROM fo_options WHERE symbol = ? AND date = ? AND expiry = ? AND strike = ? AND option_type = ?",
                            [ix, d, a["expiry"], a["K"], t]).fetchone()
            px[t] = float(r[0]) if r else None
        doc = {"session": str(d), "rule": rule, "title": cfg["title"], "index": ix, "expiry": a["expiry"], "lot": INDEX[ix]["lot"],
               "hold": cfg["hold"], "why": why, "iv": a["iv"], "legs": [{"strike": k, "type": t, "entry": px[t]} for k, t in legs]}
        _save(os.path.join(PICKS, "optbuy-%s-%s.json" % (rule, d)), doc)
        log("option buying %s: BUY %s at the %s close (%s)" % (rule, " + ".join("%s %d %s @ %s" % (ix, k, t, px[t]) for k, t in legs), d, why))
        out.append(doc)
    return out


def _cost(buy, sell, lot):
    """One option leg, bought and sold: Rs 20 x 2 + GST, STT 0.1% on the sale, exchange 0.035%, stamp 0.003%."""
    return 40 * 1.18 + 0.00035 * 1.18 * (buy + sell) * lot + 0.001 * sell * lot + 0.00003 * buy * lot


def trades(con, prev=None):
    """Paper trades from the pick files (kind 'optbuy'). prev: the last published trades by id, so a closed trade
    survives when the cloud's 30-day option window no longer holds its prices."""
    prev = prev or {}
    hist = _load(IV_FILE, {})
    out = []
    for path in sorted(glob.glob(os.path.join(PICKS, "optbuy-*-*.json"))):
        if path.endswith("optbuy-iv.json"):
            continue
        p = _load(path, None)
        if not p or any(l["entry"] is None for l in p["legs"]):
            continue
        ix, lot, hold, e = p["index"], p["lot"], p["hold"], p["expiry"]
        tid = "OB-%s-%s" % (p["rule"], p["session"])
        if (prev.get(tid) or {}).get("status") == "closed":
            out.append(prev[tid])
            continue
        legs = p["legs"]
        ent = sum(l["entry"] for l in legs)
        name = "%s %d %s" % (ix, legs[0]["strike"], "+".join(l["type"] for l in legs))
        t = {"id": tid, "kind": "optbuy", "rule": p["rule"], "title": p["title"], "side": "long", "symbol": name,
             "expiry": e, "why": p.get("why"), "signal_date": p["session"], "hold": hold, "status": "open",
             "entry_date": p["session"], "entry_at": "%s 15:30" % p["session"], "entry": round(ent, 2), "qty": lot,
             "exit_date": None, "exit": None, "exit_reason": None, "gross": 0.0, "charges": 0.0, "net": 0.0, "marks": [],
             "last": round(ent, 2), "last_at": "%s 15:30" % p["session"], "flag": None}
        prev_val = 0.0
        for k, d in enumerate(_sessions_after(con, ix, p["session"], hist)[:hold], 1):
            if str(d) > e:
                break
            if str(d) == e:                                   # expiry day: intrinsic value from the index close
                S = float(hist["SENSEX-close"][str(d)] if ix == "SENSEX" else
                          con.execute("SELECT close FROM idx_daily WHERE index_name = ? AND date = ?", [INDEX[ix]["idx"], d]).fetchone()[0])
                v = sum(max(S - l["strike"], 0) if l["type"] == "CE" else max(l["strike"] - S, 0) for l in legs)
            elif ix == "SENSEX":
                c = (p.get("closes") or {}).get(str(d))
                if c is None:
                    break
                vals = [c.get("%g%s" % (l["strike"], l["type"])) for l in legs]
                v = sum(vals) if None not in vals else t["last"]   # a leg that did not trade that day keeps its last value
            else:
                v = 0.0
                for l in legs:
                    r = con.execute("""SELECT close FROM fo_options WHERE symbol = ? AND date = ? AND expiry = ? AND strike = ? AND option_type = ?""",
                                    [ix, d, e, l["strike"], l["type"]]).fetchone()
                    if not r:
                        v = None
                        break
                    v += float(r[0])
                if v is None:
                    break
            total = (v - ent) * lot
            t["marks"].append({"date": str(d), "session": k, "close": round(v, 2), "mark": round(v, 2),
                               "day_pnl": round(total - prev_val, 2), "total_pnl": round(total, 2)})
            prev_val = total
            t.update(last=round(v, 2), last_at="%s 15:30" % d)
            if k == hold or str(d) == e:
                t.update(status="closed", exit_date=str(d), exit=round(v, 2),
                         exit_reason="expiry: intrinsic value" if str(d) == e else "%d sessions done" % hold)
        n, slip = len(legs), INDEX[ix]["slip"]
        full = sum(_cost(l["entry"], t["last"] / n, lot) for l in legs) + 2 * slip * n * lot
        t["gross"] = round((t["last"] - ent) * lot, 2)
        t["charges"] = round(full if t["status"] == "closed" else full / 2, 2)
        t["net"] = round(t["gross"] - t["charges"], 2)
        out.append(t)
    return out


def _self_check():
    c, p = _bs(100, 100, 0.5, 0.2, "CE"), _bs(100, 100, 0.5, 0.2, "PE")
    assert abs(c - p - (100 - 100 * math.exp(-R * 0.5))) < 1e-9 and abs(straddle_iv(c + p, 100, 100, 0.5) - 0.2) < 1e-6
    h = {"2026-01-%02d" % i: {"iv": i / 100} for i in range(1, 31)}
    assert iv_rank(h, "2026-01-30") is None                    # too little history
    h = {str(datetime.date(2025, 1, 1) + datetime.timedelta(days=i)): {"iv": (i % 10) / 100} for i in range(200)}
    last = max(h)
    assert 0 <= iv_rank(h, last) <= 100


_self_check()
