"""Dated F&O ban list (NSE archive fo_secban_DDMMYYYY.csv = securities banned FOR that trade date, published the
evening before) -> DATA/raw/fo_ban/YYYYMMDD.csv. Resumable; one request a second.
Run: .venv/Scripts/python -m research.ban_download 2022-01-01
"""
import os
import sys
import time

from warehouse import config, db, net

URL = "https://nsearchives.nseindia.com/archives/fo/sec_ban/fo_secban_%s.csv"
OUT = os.path.join(config.DATA, "raw", "fo_ban")


def main(since):
    os.makedirs(OUT, exist_ok=True)
    days = [r[0] for r in db.connect(read_only=True).execute(
        "SELECT DISTINCT date FROM fo_universe WHERE date >= ? ORDER BY 1", [since]).fetchall()]
    miss = 0
    for d in days:
        f = os.path.join(OUT, d.strftime("%Y%m%d") + ".csv")
        if os.path.exists(f):
            continue
        try:
            raw = net.get(URL % d.strftime("%d%m%Y"), timeout=30, tries=2)
            open(f, "wb").write(raw)
        except Exception as e:     # noqa: BLE001
            miss += 1
            print(d, "missing", type(e).__name__, flush=True)
        time.sleep(1.0)
    print("done", len(days), "days,", miss, "missing", flush=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2022-01-01")
