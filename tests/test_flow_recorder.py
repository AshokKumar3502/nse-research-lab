"""The order flow recorder (optionlab/flow_recorder.py), with a made-up Upstox and clock."""
import csv
import datetime as dt
import gzip
import json
import urllib.error

import pytest

from optionlab import flow_recorder as fr, phone

DAY = dt.date(2027, 1, 5)
LEVEL = lambda p: {"price": p, "quantity": 10, "orders": 2}
DOC = {"data": {"NSE_EQ:ABC": {"instrument_token": "K", "last_price": 100.5, "last_trade_time": "1", "volume": 900, "average_price": 100.1, "oi": 0.0,
                               "total_buy_quantity": 5000, "total_sell_quantity": 7000, "depth": {"buy": [LEVEL(100.4), LEVEL(100.3)], "sell": [LEVEL(100.6)]}},
                "NSE_INDEX:Nifty 50": {"instrument_token": "I", "last_price": 25000.0}, "X": {"instrument_token": "other"}}}


@pytest.fixture
def day(tmp_path, monkeypatch):
    """run(answers) records from 15:19:30 to 15:20 on a fake clock; answers: one per call, an exception is raised."""
    now, logs = [dt.datetime(2027, 1, 5, 15, 19, 30, tzinfo=fr.config.IST)], []

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]
    monkeypatch.setattr(fr.dt, "datetime", Clock)
    monkeypatch.setattr(fr.time, "time", lambda: now[0].timestamp())
    monkeypatch.setattr(fr.time, "sleep", lambda s: now.__setitem__(0, now[0] + dt.timedelta(seconds=s)))
    monkeypatch.setattr(fr.config, "today_ist", lambda: DAY)
    monkeypatch.setattr(fr.config, "DATA", str(tmp_path))
    monkeypatch.setattr(fr, "names", lambda d: {"K": "ABC", "I": "NIFTY"})
    monkeypatch.setenv("UPSTOX_ANALYTICS_TOKEN", "secret-token")

    def run(answers):
        now[0] = now[0].replace(minute=19, second=30)
        it = iter(answers)

        def quote(keys, tok):
            a = next(it)
            if isinstance(a, Exception):
                raise a
            return DOC, 1000, a
        monkeypatch.setattr(fr, "quote", quote)
        fr.run(logs.append)
        with gzip.open(tmp_path / "flow" / "2027-01-05.csv.gz", "rt") as fh:
            return list(csv.DictReader(fh)), logs
    return run, tmp_path


def test_a_snapshot_every_5_seconds_and_a_restart_adds_to_the_file(day):
    run, folder = day
    rows, logs = run([True] * 6)
    assert len(rows) == 12 and [r["ts"] for r in rows[::2]] == ["15:19:%d" % s for s in range(30, 60, 5)]
    a, i = rows[0], rows[1]
    assert (a["sym"], a["last"], a["buy_qty"], a["sell_qty"], a["bid2_p"], a["bid3_p"], a["ask1_p"], a["ask1_n"]) == ("ABC", "100.5", "5000", "7000", "100.3", "", "100.6", "2")
    assert i["sym"] == "NIFTY" and i["last"] == "25000.0" and i["bid1_p"] == ""
    assert len(run([True] * 6)[0]) == 24 and not list(folder.glob("flow/*.csv"))
    assert "secret-token" not in "".join(logs)


def test_failures_wait_and_a_refusal_stops(day):
    run, _ = day
    http = lambda c: urllib.error.HTTPError("u", c, "x", {}, None)
    assert len(run([OSError(), True, True, True, True, True])[0]) == 10
    assert len(run([True, http(429)])[0]) == 12                                 # a minute's pause goes past 15:20
    rows, logs = run([http(403)])
    assert len(rows) == 12 and any("HTTP 403" in m for m in logs)


def test_an_uncompressed_answer_slows_down_to_save_mobile_data(day):
    assert len(day[0]([False] * 2)[0]) == 4                                     # 15:19:30, 15:19:40


def test_a_nearly_full_phone_is_not_filled_up(day, monkeypatch):
    run, folder = day
    run([True] * 6)
    monkeypatch.setattr(fr.shutil, "disk_usage", lambda p: type("U", (), {"free": 5 * 10 ** 8}))
    rows, logs = run([True] * 6)
    assert len(rows) == 12 and "not recording" in logs[-1]


def test_the_recorder_can_never_stop_the_alerts(tmp_path, monkeypatch):
    monkeypatch.setattr(phone.config, "DATA", str(tmp_path / "missing"))
    phone.record_flow(DAY)                                                      # no folder: logged, not raised
