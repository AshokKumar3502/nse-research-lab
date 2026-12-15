"""Record REAL expiry-day option prices (NIFTY Tuesday, SENSEX Thursday; BANKNIFTY,
FINNIFTY, MIDCPNIFTY and BANKEX monthly) for later expiry-strategy tests.

Upstox's free history feed drops a contract once it expires, so 0DTE option candles have to be saved the same
day. After the close this saves today's 1-minute candles (open, high, low, close, volume, OI) of every option
expiring today whose strike lies within PAD steps of the day's index range, plus the index itself, to
data/expiry/<index>-<day>.csv.gz (private, never committed:
Upstox data must not be republished). Does nothing on a day with no expiry. Run: python -m optionlab.expiry_record
"""
import csv, datetime as dt, gzip, os, sys, urllib.parse

from warehouse import config, net
from warehouse.loaders import minute
from optionlab.nifty_orb import CANDLES, INDEXES, contracts

OUT = os.path.join(config.DATA, "expiry")   # private: data/ is never committed; the cloud keeps it in the Actions cache
PAD = {"NIFTY": 8, "SENSEX": 12, "BANKNIFTY": 10, "FINNIFTY": 10, "MIDCPNIFTY": 16, "BANKEX": 10}  # strikes beyond the day's
#        low/high, in strike steps: 400 / 1200 / 1000 / 500 / 400 / 1000 points
# recorded only, never paper-traded, so kept out of nifty_orb.INDEXES
EXTRA = {"FINNIFTY": {"key": "NSE_INDEX|Nifty Fin Service", "step": 50, "segment": "NSE_FO", "name": "FINNIFTY",
                      "file": "finnifty", "list": minute.INSTRUMENTS_URL},
         "MIDCPNIFTY": {"key": "NSE_INDEX|NIFTY MID SELECT", "step": 25, "segment": "NSE_FO", "name": "MIDCPNIFTY",
                        "file": "midcpnifty", "list": minute.INSTRUMENTS_URL},
         "BANKEX": {"key": "BSE_INDEX|BANKEX", "step": 100, "segment": "BSE_FO", "name": "BANKEX",
                    "file": "bankex", "list": INDEXES["SENSEX"]["list"]}}


def today_candles(key, day):
    minute._throttle()
    doc = net.get_json(CANDLES % urllib.parse.quote(key, safe=""))
    out = []
    for c in (doc.get("data") or {}).get("candles") or []:
        ts = dt.datetime.fromisoformat(c[0]).replace(tzinfo=None)
        if ts.date() == day:
            out.append([ts.strftime("%H:%M")] + [c[i] for i in range(1, 5)] + [c[5] or 0, (c[6] if len(c) > 6 else 0) or 0])
    return sorted(out)


def record(index, day, log=print):
    ix = EXTRA.get(index) or INDEXES[index]
    p = os.path.join(OUT, "%s-%s.csv.gz" % (ix["file"], day))
    if os.path.exists(p):
        return log("%s %s: already saved" % (index, day))
    opts = [c for c in contracts(day, ix) if c["expiry"] == day.isoformat()]
    if not opts:
        return log("%s %s: no expiry today" % (index, day))
    if day == config.today_ist() and dt.datetime.now(config.IST).time() < dt.time(15, 31):
        return log("%s %s: market still open, not saving yet" % (index, day))   # GitHub can start the job hours early
    spot = today_candles(ix["key"], day)
    if len(spot) < 360:                      # holiday / short data: try again on the next run
        return log("%s %s: only %d index candles, not saving" % (index, day, len(spot)))
    pad = PAD[index] * ix["step"]
    lo, hi = min(r[3] for r in spot) - pad, max(r[2] for r in spot) + pad
    rows = [["IX", 0] + r for r in spot]
    for o in sorted((o for o in opts if lo <= o["strike"] <= hi), key=lambda o: (o["strike"], o["type"])):
        try:
            rows += [[o["type"], o["strike"]] + r for r in today_candles(o["key"], day)]
        except OSError as e:
            log("  %s %s: %s" % (o["strike"], o["type"], e))
    os.makedirs(OUT, exist_ok=True)
    with gzip.open(p, "wt", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["type", "strike", "time", "open", "high", "low", "close", "volume", "oi"])
        w.writerows(rows)
    log("%s %s: saved %d rows (%d contracts, strikes %d-%d) -> %s" % (
        index, day, len(rows), len({(r[0], r[1]) for r in rows}) - 1, lo, hi, p))


def main():
    day = config.today_ist()
    for index in PAD:
        try:
            record(index, day)
        except Exception as e:     # noqa: BLE001 - one index failing must not stop the other
            print("%s: ERROR %s: %s" % (index, type(e).__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
