"""SEBI-PIT insider-trading disclosures from NSE (corporates-pit), one call a month -> data/raw/pit/YYYY-MM.json.
Resumes (a saved month is not asked again; the current month always is). About 1 request a second.

Run: .venv/Scripts/python -m research.pit_download [2018-01]
"""
import datetime as dt
import json
import os
import sys
import time

from warehouse import config
from warehouse.loaders.results import Session

URL = "https://www.nseindia.com/api/corporates-pit?index=equities&from_date=%s&to_date=%s"
DIR = os.path.join(config.DATA, "raw", "pit")


def months(a, b):
    y, m = a
    while (y, m) <= b:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def main(start="2018-01"):
    os.makedirs(DIR, exist_ok=True)
    today = config.today_ist()
    s, fails = Session(pause=1.2), 0
    for y, m in months(tuple(map(int, start.split("-"))), (today.year, today.month)):
        p = os.path.join(DIR, "%04d-%02d.json" % (y, m))
        if os.path.exists(p) and (y, m) != (today.year, today.month):
            continue
        a = dt.date(y, m, 1)
        z = min((a + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1), today)
        try:
            rows = s.json(URL % (a.strftime("%d-%m-%Y"), z.strftime("%d-%m-%Y"))).get("data") or []
        except Exception as e:      # noqa: BLE001 - NSE throttles: wait, new session, carry on
            fails += 1
            print("fail %04d-%02d %s" % (y, m, str(e)[:80]), flush=True)
            if fails > 10:
                sys.exit("too many failures; rerun to resume")
            time.sleep(30)
            s = Session(pause=1.2)
            continue
        json.dump(rows, open(p, "w", encoding="utf-8"))
        print("%04d-%02d %d rows" % (y, m, len(rows)), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
