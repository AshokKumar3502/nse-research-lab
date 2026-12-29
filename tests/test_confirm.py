"""The 3-minute confirm trade: the only strategy on Telegram (optionlab/plain_bo.py, telegram_alerts.muted, phone.Exits)."""
import datetime as dt
import json

import pytest

from optionlab import nifty_orb as no, phone, pick_alerts, plain_bo as pb, telegram_alerts as tg

DAY = dt.date(2027, 1, 5)
T0 = dt.datetime.combine(DAY, dt.time(9, 15))


def bar(k, o, h, l, c):
    return (T0 + dt.timedelta(minutes=k), o, h, l, c, 10.0)


# range 99-101, breaks up at 9:45, the 3 candles after it reach 102.2, the 9:49 candle breaks that
STOCK = [bar(k, 100, 101, 99, 100) for k in range(30)] + [bar(30, 101, 102, 101, 101.9)] + \
        [bar(k, 101.9, 102.2, 101.5, 102) for k in (31, 32, 33)] + [bar(34, 102, 102.5, 101.9, 102.4)] + \
        [bar(k, 102.4, 102.5, 102, 102.4) for k in range(35, 60)]
OPT = [bar(k, 50, 50.5, 49.5, 50) for k in range(40)] + [bar(40, 50, 56, 50, 55)] + [bar(k, 55, 55, 54, 55) for k in range(41, 60)]


@pytest.fixture
def world(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "C3_ONLY", True)
    monkeypatch.setattr(tg, "send", lambda t, pick=False, silent=False: tg.muted(pick) or sent.append(t) or True)
    monkeypatch.setattr(tg, "send_photo", lambda png, t, pick=False, silent=False: tg.muted(pick) or sent.append(t) or True)
    monkeypatch.setattr(tg, "STATE", str(tmp_path))
    monkeypatch.setattr(no, "PICKS", str(tmp_path))
    monkeypatch.setattr(no, "LIVE_PRICE", lambda key, since=None: 50.0)
    monkeypatch.setattr(no, "INDEXES", {"ABC": {"key": "K", "step": 1}})
    monkeypatch.setattr(no, "candles", lambda key, day: OPT if key == "O" else STOCK)
    monkeypatch.setattr(pb, "history", lambda key, day: [])
    monkeypatch.setattr(pb, "_contract", lambda *a: {"key": "O", "strike": 100, "expiry": "2027-01-26", "lot": 100, "type": "CE"})
    real = pb.score
    monkeypatch.setattr(pb, "score", lambda *a: (lambda s: s and dict(s, score=6))(real(*a)))
    return sent


def run(first, last):
    for k in range(first, last + 1):
        now = T0 + dt.timedelta(minutes=k, seconds=4)
        pb.check([], DAY, log=lambda m: None, now=now, fast=True)
        doc = pb.check(None, DAY, log=lambda m: None, now=now)
    return doc


def test_only_the_confirm_trade_is_sent(world):
    assert tg.muted(True) and tg.muted(False) and not tg.muted(tg.C3)
    assert pick_alerts._post(lambda: 1 / 0, "x", "x", False) is True          # muted before the card is drawn
    run(31, 34)
    assert world == []                                                        # the breakout itself sends nothing
    c = run(35, 35)["ABC"]["c3"]
    assert c["at"] == "09:49" and c["pos"]["entry"] == 50 and c["pos"]["sl"] == 40 and c["pos"]["targets"] == [55]
    assert len(world) == 1 and world[0].startswith("🔔 BUY ABC 100 CE")
    assert pb.c3_open(DAY)
    c = run(36, 50)["ABC"]["c3"]                                               # target in the 9:55 candle
    assert c["pos"]["exit"] == 55 and c["done"] and len(world) == 2 and "CLOSED" in world[1] and not pb.c3_open(DAY)


def test_instant_exit_text_once(world):
    run(31, 35)
    e = phone.Exits(DAY)
    assert e.update([]) == {"O"}                                               # the plain position's levels are off
    e.on_price("O", 54.9)
    e.on_price("O", 55.2)
    e.on_price("O", 55.3)
    assert len(world) == 2 and "TARGET 1 HIT NOW" in world[1]


def test_late_phone_never_buys_a_stale_signal(world):
    c = run(50, 52)["ABC"]["c3"]
    assert c["state"] == "missed" and "pos" not in c and len(world) == 1 and "MISSED" in world[0]


def test_score_under_5_and_sensex_stay_quiet(world, monkeypatch):
    monkeypatch.setattr(no, "INDEXES", {"SENSEX": {"key": "K", "step": 1}})
    assert run(31, 45)["SENSEX"]["c3"]["state"] == "no" and world == []


def test_a_failure_after_the_buy_does_not_buy_twice(world, monkeypatch):
    run(31, 34)
    monkeypatch.setattr(pb, "track", lambda *a: 1 / 0)
    run(35, 37)
    assert len(world) == 1
    with open(pb._path(DAY), encoding="utf-8") as fh:
        assert json.load(fh)["ABC"]["c3"]["sent"] is True


def test_phone_check_runs_confirm_first(world, monkeypatch):
    order = []
    monkeypatch.setattr(phone.plain_bo, "check", lambda docs, log=None, fast=False: order.append(("plain", fast)) or {})
    monkeypatch.setattr(phone.nifty_orb, "run", lambda log=None, index=None: order.append(index) or {"index": index, "status": "no trade"})
    monkeypatch.setattr(phone, "publish", lambda docs: order.append("publish"))
    phone.check(T0 + dt.timedelta(minutes=36), lambda docs: order.append("follow"))
    assert order == [("plain", True), "follow", "ABC", "publish", ("plain", False), "follow"]


def test_running_message_once_a_day_and_retried(world, monkeypatch):
    send, now = tg.send, T0 + dt.timedelta(minutes=1)
    monkeypatch.setattr(tg, "send", lambda *a, **k: False)
    phone.running_note(now, True)
    monkeypatch.setattr(tg, "send", send)
    phone.running_note(now, True)
    phone.running_note(now, True)
    assert len(world) == 1 and "PHONE IS RUNNING · 09:16 · prices arriving" in world[0]
    phone.running_note(now + dt.timedelta(days=1), False)
    assert len(world) == 2 and "no new prices" in world[1]


def test_only_the_first_trade_of_the_day_is_sent(world, monkeypatch):
    monkeypatch.setattr(no, "INDEXES", {"ABC": {"key": "K", "step": 1}, "XYZ": {"key": "K2", "step": 1}})
    later = STOCK[:34] + [bar(34, 102, 102.1, 101.9, 102)] + [bar(35, 102, 102.5, 101.9, 102.4)] + STOCK[36:]   # confirms a minute later
    monkeypatch.setattr(no, "candles", lambda key, day: OPT if key == "O" else later if key == "K" else STOCK)
    doc = run(31, 37)
    assert doc["XYZ"]["c3"]["pos"] and "quiet" not in doc["XYZ"]["c3"]
    assert doc["ABC"]["c3"]["quiet"] and doc["ABC"]["c3"]["pos"]["entry"] == 50        # recorded, not sent
    assert len(world) == 1 and world[0].startswith("🔔 BUY XYZ")
    assert {x[0].split(":")[1] for x in (lambda e: (e.update([]), e.levels)[1])(phone.Exits(DAY))} == {"XYZ"}
    doc = run(38, 59)
    assert doc["ABC"]["c3"]["done"] and len(world) == 2 and "CLOSED" in world[1]


def test_a_missed_first_trade_uses_up_the_day(world, monkeypatch):
    monkeypatch.setattr(no, "INDEXES", {"ABC": {"key": "K", "step": 1}, "XYZ": {"key": "K2", "step": 1}})
    run(50, 52)
    assert len(world) == 1 and "MISSED ABC" in world[0]


def test_an_option_nobody_trades_is_no_trade_and_no_message(world, monkeypatch):
    monkeypatch.setattr(no, "LIVE_PRICE", None)
    quiet = OPT[:35]                                                          # its last trade is in the confirming minute
    monkeypatch.setattr(no, "candles", lambda key, day: quiet if key == "O" else STOCK)
    c = run(31, 45)["ABC"]["c3"]
    assert c["state"] == "no" and "no option trade" in c["why"] and not c["pos"] and world == []


def test_live_price_must_be_a_new_trade():
    from optionlab.live_feed import Watcher
    w = Watcher("t", lambda k, p: None)
    msg = lambda ltt: w._message({"feeds": {"O": {"ltpc": {"ltp": 50, "ltt": str(ltt)}}}})
    monkey = iter([1_000_000, 2_000_000])
    w.last = type("D", (dict,), {"pop": lambda self, *a: msg(next(monkey))})()     # the price arrives right after subscribing
    assert w.ltp("O", wait=0.3, since=1500) is None and w.ltp("O", wait=0.3, since=1500) == 50
