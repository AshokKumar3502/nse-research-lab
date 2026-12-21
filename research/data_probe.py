"""Step 3: which official, dated datasets exist WITH history? One small request per source, about 1 a second.
Prints row counts, date fields and the oldest date reached. Never prints tokens (Upstox: status code only).

Run: .venv/Scripts/python -m research.data_probe   -> DATA/research/data_probe.json
"""
import datetime as dt
import json
import os
import urllib.error
import urllib.request

from warehouse import config, net
from warehouse.loaders.results import Session

NSE = "https://www.nseindia.com/api/"
ARCH = "https://nsearchives.nseindia.com/"
out = {}


def nse(name, url, field_hint=()):
    try:
        d = S.json(url)
        rows = d.get("data", d) if isinstance(d, dict) else d
        rows = rows if isinstance(rows, list) else [rows]
        keys = sorted(rows[0].keys())[:40] if rows and isinstance(rows[0], dict) else []
        dates = {k: [r.get(k) for r in rows[:2]] for k in field_hint if keys and k in rows[0]}
        out[name] = dict(ok=True, rows=len(rows), keys=keys, sample_dates=dates)
    except Exception as e:     # noqa: BLE001 - a probe reports, it does not stop
        out[name] = dict(ok=False, error="%s: %s" % (type(e).__name__, str(e)[:120]))
    print(name, json.dumps(out[name])[:300])


def archive(name, url):
    try:
        raw = net.get(url, timeout=30, tries=1)
        out[name] = dict(ok=True, bytes=len(raw), head=net.text(raw)[:160])
    except Exception as e:     # noqa: BLE001
        out[name] = dict(ok=False, error="%s: %s" % (type(e).__name__, str(e)[:120]))
    print(name, json.dumps(out[name])[:300])


S = Session(pause=1.2)
# insider trading (SEBI PIT reg 7) and takeovers (SAST reg 29): one old month each
nse("insider_pit_2018-01", NSE + "corporates-pit?index=equities&from_date=01-01-2018&to_date=31-01-2018",
    ("acqfromDt", "acqtoDt", "intimDt", "date", "secAcq", "secVal", "acqMode", "personCategory"))
nse("insider_pit_2026-12", NSE + "corporates-pit?index=equities&from_date=01-12-2026&to_date=18-12-2026",
    ("acqfromDt", "acqtoDt", "intimDt", "date", "acqMode", "personCategory"))
nse("sast_reg29_2020-01", NSE + "corporate-sast-reg29?index=equities&from_date=01-01-2020&to_date=31-01-2020",
    ("timestamp", "date", "acquisitionDate", "noOfShareAcq"))
# bulk / block deals history (already downloaded 2018-26 once for the bulk-sell test)
nse("block_deals_2018-01-02", NSE + "historicalOR/bulk-block-short-deals?optionType=block_deals&from=02-01-2018&to=02-01-2018", ("BD_DT_DATE",))
# shareholding pattern: per company, all quarters, with the filing date
nse("shareholding_RELIANCE", NSE + "corporate-share-holdings-master?index=equities&symbol=RELIANCE", ("date", "submissionDate", "pr_and_prgrp", "public_val"))
# FII / DII cash: NSE gives the latest day only
nse("fii_dii_cash_latest", NSE + "fiidiiTradeReact", ("date", "category", "buyValue", "sellValue", "netValue"))
# F&O ban list: one CSV per day in NSE's archive
for d in ("18122026", "02012018"):
    archive("fo_ban_%s" % d, ARCH + "archives/fo/sec_ban/fo_secban_%s.csv" % d)
# FII derivative statistics (daily, archive) - a market-wide footprint already partly in participant_oi
archive("fii_stats_fo_18-Dec-2026", ARCH + "content/fo/fii_stats_18-Dec-2026.xls")
# index constituents: today's list only (NSE/NSE Indices do not publish history as data)
archive("nifty50_list_today", ARCH + "content/indices/ind_nifty50list.csv")
# Upstox expired-option history (Plus plan feature): needs a token; status code only
tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN") or os.environ.get("UPSTOX_ACCESS_TOKEN")
if not tok:
    out["upstox_expired_options"] = dict(ok=False, error="no Upstox token in this PC's environment: not tested here")
else:
    try:
        req = urllib.request.Request("https://api.upstox.com/v2/expired-instruments/expiries?instrument_key=NSE_INDEX%7CNifty%2050",
                                     headers={"Authorization": "Bearer " + tok, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            body = json.loads(r.read().decode())
        out["upstox_expired_options"] = dict(ok=True, status=200, expiries=len(body.get("data") or []),
                                             oldest=min(body.get("data") or ["-"]))
    except urllib.error.HTTPError as e:
        out["upstox_expired_options"] = dict(ok=False, status=e.code)
    except Exception as e:     # noqa: BLE001
        out["upstox_expired_options"] = dict(ok=False, error=type(e).__name__)
print("upstox_expired_options", out["upstox_expired_options"])
out["_probed_at"] = dt.datetime.now(config.IST).isoformat(timespec="minutes")
json.dump(out, open(os.path.join(config.DATA, "research", "data_probe.json"), "w", encoding="utf-8"), indent=1, default=str)
