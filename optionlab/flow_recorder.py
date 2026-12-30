"""Order flow recorder (user's request, 30 Dec 2026): every 5 seconds, 9:15-15:20 IST, the order book of the 50 NIFTY stocks and the
nearest NIFTY future: 5 best bids and asks (price, quantity, orders), all waiting buy / sell quantity, volume, last price; and the last
price of NIFTY and India VIX. For later research: this history cannot be bought or downloaded afterwards.

Its OWN process, started by optionlab/phone.py, on Upstox's full quote call (not the live feed: 2 connections a user, the alerts need
theirs), so a failure here never touches the alerts. Read-only analytics token (UPSTOX_ANALYTICS_TOKEN), never printed.
    python -m optionlab.flow_recorder        # writes $NSEWH_DATA/flow/<day>.csv, .csv.gz at the end
"""
import csv
import datetime as dt
import glob
import gzip
import io
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from optionlab import nifty_orb as no
from warehouse import config, net

QUOTE = "https://api.upstox.com/v2/market-quote/quotes?instrument_key=%s"
LIST = config.ARCH + "content/indices/ind_nifty50list.csv"
START, END, EVERY = dt.time(9, 15), dt.time(15, 20), 5
FREE = 10 ** 9                  # a full phone would break the alerts
EVERY_BIG = 20                  # if Upstox answers uncompressed (about 10 times the mobile data)
COLS = ["ts", "sym", "last", "last_trade", "volume", "avg", "oi", "buy_qty", "sell_qty"] + \
       ["%s%d_%s" % (s, k, f) for s in ("bid", "ask") for k in range(1, 6) for f in ("p", "q", "n")]


def names(day):
    """{instrument key: name}: today's NIFTY 50 list from NSE (the last saved one if NSE does not answer), NIFTY's near future, NIFTY, VIX."""
    p = os.path.join(config.DATA, "flow", "names.json")
    try:
        rows = list(csv.DictReader(io.StringIO(net.text(net.get(LIST, 30)))))
        out = {"NSE_EQ|" + r["ISIN Code"].strip(): r["Symbol"].strip() for r in rows}
        fut = [x for x in json.loads(net.get(no.INDEXES["NIFTY"]["list"], 120).decode("utf-8"))
               if x.get("segment") == "NSE_FO" and x.get("name") == "NIFTY" and x.get("instrument_type") == "FUT"
               and dt.datetime.fromtimestamp(x["expiry"] / 1000, config.IST).date() >= day]
        out[min(fut, key=lambda x: x["expiry"])["instrument_key"]] = "NIFTY-FUT"
        out.update({no.INDEX_KEY: "NIFTY", "NSE_INDEX|India VIX": "VIX"})
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(out, fh)
        return out
    except Exception:      # noqa: BLE001
        if not os.path.exists(p):
            raise
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)


def quote(keys, tok):
    """-> (answer, bytes received, compressed?)"""
    req = urllib.request.Request(QUOTE % ",".join(urllib.parse.quote(k, safe="") for k in keys),
                                 headers={"Authorization": "Bearer " + tok, "Accept": "application/json", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=4) as r:
        raw = r.read()
    gz = raw[:2] == b"\x1f\x8b"
    return json.loads(gzip.decompress(raw) if gz else raw), len(raw), gz


def rows_from(doc, who, ts):
    out = []
    for q in (doc.get("data") or {}).values():
        if q.get("instrument_token") in who:
            d = q.get("depth") or {}
            book = [(lv.get(f) or "") for s in ("buy", "sell") for lv in ((d.get(s) or []) + [{}] * 5)[:5] for f in ("price", "quantity", "orders")]
            out.append([ts, who[q["instrument_token"]]] + [q.get(f) for f in ("last_price", "last_trade_time", "volume", "average_price", "oi",
                                                                               "total_buy_quantity", "total_sell_quantity")] + book)
    return out


def pack(path):
    """<day>.csv -> <day>.csv.gz (added to it after a restart); the .csv is only this program's working file."""
    with open(path, "rb") as a, gzip.open(path + ".gz", "ab") as b:
        shutil.copyfileobj(a, b)
    os.remove(path)


def run(log=print):
    tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN")
    if not tok:
        sys.exit("UPSTOX_ANALYTICS_TOKEN is not set")
    if hasattr(os, "nice"):
        os.nice(10)                                       # the alerts go first
    day, parent, clock = config.today_ist(), os.getppid(), lambda: dt.datetime.now(config.IST)
    folder = os.path.join(config.DATA, "flow")
    os.makedirs(folder, exist_ok=True)
    if shutil.disk_usage(folder).free < FREE:
        return log("less than 1 GB free: not recording, the alerts need the space")
    path = os.path.join(folder, "%s.csv" % day)
    for old in glob.glob(os.path.join(folder, "*.csv")):  # a day the phone was switched off in the middle
        if old != path:
            pack(old)
    who = names(day)
    new = not (os.path.exists(path) or os.path.exists(path + ".gz"))
    log("order flow %s: %d instruments" % (day, len(who)))
    n = got = bad = 0
    every, hour = EVERY, None
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(COLS)
        while clock().time() < END and os.getppid() == parent:      # the alerts were stopped or restarted: stop too, never two recorders
            wait = 0
            if clock().time() >= START:
                try:
                    doc, size, gz = quote(list(who), tok)
                    rows = rows_from(doc, who, clock().strftime("%H:%M:%S"))
                    w.writerows(rows)
                    fh.flush()
                    n, got, bad, every = n + bool(rows), got + size, 0, EVERY if gz else EVERY_BIG
                except urllib.error.HTTPError as e:
                    if e.code in (401, 403):
                        log("Upstox refused (HTTP %d): stopping for today" % e.code)
                        break
                    bad, wait = bad + 1, 60               # 429 = too many calls
                    log("%s HTTP %d, waiting a minute" % (clock().strftime("%H:%M:%S"), e.code))
                except Exception as e:     # noqa: BLE001 - keep recording; never print the token
                    bad += 1
                    wait = 60 if bad >= 5 else 0
                    if bad in (1, 5):
                        log("%s no quote (%s)" % (clock().strftime("%H:%M:%S"), type(e).__name__))
                if hour != clock().hour:
                    hour = clock().hour
                    log("%s recording: %d snapshots, %.1f MB of data used" % (clock().strftime("%H:%M"), n, got / 1e6))
            time.sleep(wait or every - time.time() % every)
    pack(path)
    log("done: %d snapshots, %.1f MB of data used, file %.1f MB" % (n, got / 1e6, os.path.getsize(path + ".gz") / 1e6))


if __name__ == "__main__":
    run(lambda m: print(m, flush=True))
