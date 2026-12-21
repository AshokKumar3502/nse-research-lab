"""Option snapshot recorder (Step 3): every minute 9:15-15:30 IST, the best bid/ask, sizes, last price, volume and OI of
every option CANDIDATE, traded or not, so later research can measure real spreads and fills instead of modelling them.

Candidates: for each active instrument in nifty_orb.INDEXES (start/end respected), the nearest expiry's ATM +-3 listed
strikes, CE and PE (ITM-2 included on both sides), re-centred every minute on the underlying's last price.
One Upstox full-market-quote call a minute (<= 500 keys). Read-only analytics token (UPSTOX_ANALYTICS_TOKEN).

Runs as its OWN process, separate from optionlab/phone.py, so a failure here can never stop the alerts:
    python -m optionlab.opt_recorder              # until 15:30, writes $NSEWH_DATA/optsnap/<day>.csv(.gz at the end)
    python -m optionlab.opt_recorder --test       # offline self-check
Never prints the token. Paper research only.
"""
import csv
import datetime as dt
import gzip
import json
import os
import shutil
import sys
import time
import urllib.parse
import urllib.request

from optionlab import nifty_orb as no
from warehouse import config

QUOTE = "https://api.upstox.com/v2/market-quote/quotes?instrument_key=%s"
N_SIDE = 3                      # strikes each side of ATM
START, END = dt.time(9, 15), dt.time(15, 30)
COLS = ["ts", "inst", "key", "type", "strike", "expiry", "under", "last", "bid", "bid_qty", "ask", "ask_qty",
        "volume", "oi", "last_trade"]


def active(day):
    return {k: ix for k, ix in no.INDEXES.items() if ix.get("start", day) <= day <= ix.get("end", day)}


def chain(day, index):
    """Nearest-expiry contracts of one instrument: {strike: {"CE": c, "PE": c}}, expiry."""
    cs = no.contracts(day, index)
    exp = min((c["expiry"] for c in cs if c["expiry"] >= day.isoformat()), default=None)
    out = {}
    for c in cs:
        if c["expiry"] == exp:
            out.setdefault(c["strike"], {})[c["type"]] = c
    return out, exp


def pick_keys(strikes, price, n=N_SIDE):
    """The n listed strikes either side of the strike nearest to price (2n+1 strikes)."""
    ks = sorted(strikes)
    if not ks or price is None:
        return []
    a = min(range(len(ks)), key=lambda i: abs(ks[i] - price))
    return ks[max(0, a - n): a + n + 1]


def best(depth, side):
    lvl = (depth or {}).get(side) or []
    top = lvl[0] if lvl else {}
    p, q = top.get("price"), top.get("quantity")
    return (p if p else None), (q if q else None)       # Upstox sends 0 for an empty book


def rows_from(doc, meta, ts, under):
    """Upstox quote response -> CSV rows. meta: instrument_token -> (inst, type, strike, expiry)."""
    out = []
    for q in (doc.get("data") or {}).values():
        m = meta.get(q.get("instrument_token"))
        if not m:
            continue
        inst, typ, strike, exp = m
        bid, bq = best(q.get("depth"), "buy")
        ask, aq = best(q.get("depth"), "sell")
        out.append([ts, inst, q.get("instrument_token"), typ, strike, exp, under.get(inst), q.get("last_price"), bid, bq, ask, aq,
                    q.get("volume"), q.get("oi"), q.get("last_trade_time")])
    return out


def quote(keys, tok):
    url = QUOTE % ",".join(urllib.parse.quote(k, safe="") for k in keys)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + tok, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def run(day=None, log=print):
    tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN")
    if not tok:
        sys.exit("UPSTOX_ANALYTICS_TOKEN is not set")
    day = day or config.today_ist()
    ins = active(day)
    chains = {k: chain(day, k) for k in ins}
    under_key = {k: ix["key"] for k, ix in ins.items()}
    price = {}
    folder = os.path.join(config.DATA, "optsnap")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "%s.csv" % day)
    new = not os.path.exists(path)
    fh = open(path, "a", newline="", encoding="utf-8")
    w = csv.writer(fh)
    if new:
        w.writerow(COLS)
    log("recorder %s: %d instruments, %d keys a minute" % (day, len(ins), len(ins) * (2 * N_SIDE + 1) * 2 + len(ins)))
    misses = 0
    while True:
        now = dt.datetime.now(config.IST)
        if now.time() >= END:
            break
        if now.time() >= START:
            meta, keys = {}, list(under_key.values())
            for k, (ch, exp) in chains.items():
                for s in pick_keys(ch, price.get(k)) if price.get(k) else []:
                    for typ, c in ch[s].items():
                        keys.append(c["key"])
                        meta[c["key"]] = (k, typ, s, exp)
            try:
                doc = quote(keys[:500], tok)
                by_tok = {q.get("instrument_token"): q for q in (doc.get("data") or {}).values()}
                for k, uk in under_key.items():
                    if by_tok.get(uk, {}).get("last_price"):
                        price[k] = by_tok[uk]["last_price"]
                rows = rows_from(doc, meta, now.strftime("%Y-%m-%d %H:%M:%S"), price)
                w.writerows(rows)
                fh.flush()
                misses = 0
            except Exception as e:      # noqa: BLE001 - keep recording; never print the URL (it is harmless) or token
                misses += 1
                log("%s quote failed (%s)" % (now.strftime("%H:%M"), type(e).__name__))
                if misses >= 30:
                    log("30 failures in a row: stopping")
                    break
        time.sleep(60 - dt.datetime.now(config.IST).second + 2)
    fh.close()
    with open(path, "rb") as a, gzip.open(path + ".gz", "ab") as b:
        shutil.copyfileobj(a, b)
    os.remove(path)          # the .gz holds the same rows; the plain CSV is only the day's working file
    log("recorder done: %s.gz" % path)


def _selftest():
    assert pick_keys([100, 105, 110, 115, 120, 125, 130, 135, 140], 121, 2) == [110, 115, 120, 125, 130]
    assert pick_keys([100, 105], 300, 3) == [100, 105] and pick_keys([], 100) == []
    doc = {"data": {"NSE_FO:X": {"instrument_token": "NSE_FO|1", "last_price": 10.5, "volume": 1200, "oi": 50000,
                                 "last_trade_time": "1766300000000",
                                 "depth": {"buy": [{"price": 10.4, "quantity": 650}], "sell": [{"price": 0, "quantity": 0}]}},
                    "NSE_FO:Y": {"instrument_token": "NSE_FO|9"}}}
    r = rows_from(doc, {"NSE_FO|1": ("PNB", "CE", 105.0, "2026-12-29")}, "2026-12-22 09:16:02", {"PNB": 103.2})
    assert r == [["2026-12-22 09:16:02", "PNB", "NSE_FO|1", "CE", 105.0, "2026-12-29", 103.2, 10.5, 10.4, 650, None, None,
                  1200, 50000, "1766300000000"]], r
    print("selftest ok")


if __name__ == "__main__":
    _selftest()
    if "--test" not in sys.argv:
        run()
