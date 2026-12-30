"""The 3-minute confirm trade: the only strategy on Telegram (optionlab/plain_bo.py, telegram_alerts.muted, phone.Exits)."""
import datetime as dt
import json

import pytest

from optionlab import extra_checks as xc, nifty_orb as no, phone, pick_alerts, plain_bo as pb, telegram_alerts as tg

DAY = dt.date(2027, 1, 5)
T0 = dt.datetime.combine(DAY, dt.time(9, 15))
REAL_WALL = xc.wall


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
    pb._CLAIM.clear()
    pb._FAST.clear()
    monkeypatch.setattr(no, "PICKS", str(tmp_path))
    monkeypatch.setattr(no, "LIVE_PRICE", lambda key, since=None: 50.0)
    monkeypatch.setattr(no, "INDEXES", {"ABC": {"key": "K", "step": 1}})
    monkeypatch.setattr(no, "C3_EXTRA", {})
    monkeypatch.setattr(no, "candles", lambda key, day: OPT if key == "O" else STOCK)
    monkeypatch.setattr(pb, "history", lambda key, day: [])
    monkeypatch.setattr(pb, "_contract", lambda *a: {"key": "O", "strike": 100, "expiry": "2027-01-26", "lot": 100, "type": "CE"})
    monkeypatch.setattr(xc, "run", lambda *a: {"skip": None, "unknown": []})
    monkeypatch.setattr(xc, "spread", lambda key, log=None: 0.8)
    monkeypatch.setattr(xc, "wall", lambda *a: 101.0)                          # the sellers' strike, already passed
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


def test_every_trade_of_the_day_is_sent(world, monkeypatch):
    monkeypatch.setattr(no, "INDEXES", {"ABC": {"key": "K", "step": 1}, "XYZ": {"key": "K2", "step": 1}})
    later = STOCK[:34] + [bar(34, 102, 102.1, 101.9, 102)] + [bar(35, 102, 102.5, 101.9, 102.4)] + STOCK[36:]   # confirms a minute later
    monkeypatch.setattr(no, "candles", lambda key, day: OPT if key == "O" else later if key == "K" else STOCK)
    doc = run(31, 37)
    assert doc["XYZ"]["c3"]["pos"] and "quiet" not in doc["XYZ"]["c3"]
    assert "quiet" not in doc["ABC"]["c3"] and [t[:9] for t in world] == ["🔔 BUY XYZ", "🔔 BUY ABC"]
    assert {x[0].split(":")[1] for x in (lambda e: (e.update([]), e.levels)[1])(phone.Exits(DAY))} == {"ABC", "XYZ"}
    doc = run(38, 59)
    assert doc["ABC"]["c3"]["done"] and doc["XYZ"]["c3"]["done"] and sum("CLOSED" in t for t in world) == 2


def test_a_missed_trade_is_told_only_if_it_passed_the_sellers_strike(world, monkeypatch):
    monkeypatch.setattr(no, "INDEXES", {"ABC": {"key": "K", "step": 1}, "XYZ": {"key": "K2", "step": 1}})
    monkeypatch.setattr(xc, "wall", lambda ix, *a: 101.0 if ix == "ABC" else 103.0)
    doc = run(50, 52)
    assert len(world) == 1 and "MISSED ABC" in world[0] and "not past the sellers' strike 103" in doc["XYZ"]["c3"]["skip"]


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


class Feed:
    def __init__(self):
        self.last, self.trade_at = {}, {}


@pytest.fixture
def live(world, monkeypatch):
    """Entries on a fake feed and clock; its buy runs at once instead of in a thread."""
    clock = [T0 + dt.timedelta(minutes=34, seconds=12)]
    feed = Feed()
    monkeypatch.setattr(phone.Entries, "_now", lambda self: clock[0].replace(tzinfo=phone.config.IST))
    monkeypatch.setattr(phone.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda self: jobs.append((target, args))})())
    jobs = []

    def go():
        while jobs:
            f, a = jobs.pop(0)
            f(*a)

    def bought():
        pb.check([], DAY, log=lambda m: None, now=clock[0], fast=True)

    e = phone.Entries(DAY, feed, bought)
    return e, feed, clock, go


def trade(feed, px):
    feed.last["O"], feed.trade_at["O"] = px, phone.time.time()


def test_instant_buy_inside_the_minute_and_only_once(world, live):
    e, feed, clock, go = live
    run(31, 34)                                                                # the 3 candles 9:46-9:48 are in: high 102.2, low 101.5
    assert e.update() == {"K", "O"} and e.armed
    trade(feed, 51.0)
    e.on_price("K", 102.2)                                                     # at the high, not past it
    go()
    assert world == []
    e.on_price("K", 102.25)
    e.on_price("K", 102.3)
    e.update()                                                                 # a minute check in between must not arm it again
    e.on_price("K", 102.4)
    go()
    assert len(world) == 2 and world[0].startswith("🔔 BUY ABC 100 CE at ₹51.00 · 09:49:12") and world[1].startswith("Card of")
    c = pb.load(DAY)["ABC"]["c3"]
    assert c["state"] == "entry" and c["pos"]["entry"] == 51 and c["pos"]["sl"] == 40.8 and phone.Exits(DAY).update([]) == {"O"}
    c = run(35, 45)["ABC"]["c3"]                                               # the candle check agrees and sends nothing more
    assert "BUY" not in "".join(world[2:])
    assert c["at"] == "09:49" and e.update() == set()


def test_prices_before_the_levels_were_known_count(world, live):
    e, feed, clock, go = live
    run(31, 33)
    e.update()
    clock[0] = T0 + dt.timedelta(minutes=34, seconds=3)
    e.on_price("K", 102.3)                                                     # breaks 3 s into the minute, the last candle is not in yet
    trade(feed, 50.5)
    go()
    assert world == []
    run(34, 34)
    clock[0] = T0 + dt.timedelta(minutes=34, seconds=12)
    e.update()
    go()
    assert len([t for t in world if "🔔" in t]) == 1 and "₹50.50" in world[0]


def test_other_end_first_or_untraded_option_sends_nothing(world, live):
    e, feed, clock, go = live
    run(31, 34)
    e.update()
    e.on_price("K", 102.3)
    go()                                                                       # the option has not traded: left to the minute check
    assert world == [] and not pb._CLAIM
    trade(feed, 50)
    e.ticks.clear()
    e.update()
    e.on_price("K", 101.4)                                                     # the low goes first
    e.on_price("K", 102.5)
    go()
    assert world == []


def test_the_feed_and_the_minute_check_never_both_send(world, live):
    e, feed, clock, go = live
    run(31, 34)
    e.update()
    trade(feed, 50)
    e.on_price("K", 102.3)                                                     # the live BUY is on its way when the minute check sees the break too
    s = pb.load(DAY)["ABC"]
    assert pb._claim(DAY, "ABC")
    assert run(35, 35)["ABC"]["c3"]["pos"] is None and world == []             # the live BUY has the claim
    pb._CLAIM.clear()
    run(36, 36)
    assert len(world) == 1
    assert pb.c3_instant(DAY, "ABC", s, 50, 102.3, clock[0], lambda m: None) is None and len(world) == 1      # and the other way round


def test_not_past_the_sellers_strike_is_recorded_not_sent(world, live, monkeypatch):
    e, feed, clock, go = live
    monkeypatch.setattr(xc, "wall", lambda *a: 102.45)
    run(31, 34)
    e.update()
    trade(feed, 50)
    e.on_price("K", 102.3)
    go()
    assert world == []                                                         # not past it yet: the minute check decides, its candle closes at 102.4
    c = run(35, 50)["ABC"]["c3"]
    assert world == [] and c["quiet"] and c["done"] and c["skip"] == "price 102.40 is not past the sellers' strike 102.45"


def test_the_sellers_strike(monkeypatch):
    head = "TckrSymb,XpryDt,StrkPric,OptnTp,OpnIntrst,UndrlygPric"
    rows = ["ABC,2027-01-26,%s,%s,%s,100" % x for x in ((99, "CE", 900), (102, "CE", 50), (105, "CE", 80), (109, "CE", 999), (97, "PE", 70),
                                                      (95, "PE", 60), (103, "PE", 999))] + ["ABC,2027-02-23,102,CE,500,100", "ZZZ,2027-01-26,102,CE,500,100"]
    monkeypatch.setattr(xc, "_OI", {})
    monkeypatch.setattr(xc, "daily", lambda k, d: [(DAY - dt.timedelta(days=1), 100.0, 5.0)])
    urls = []
    monkeypatch.setattr(xc.net, "get", lambda u, *a: urls.append(u) or "\n".join([head] + rows).encode())
    w = lambda side, px=101.0, ix="ABC", ex="2027-01-26": REAL_WALL(ix, side, px, DAY, ex, lambda m: None)
    assert w("CE") is None                                                     # nothing loaded
    xc.load_oi(DAY, {"ABC"}, lambda m: None)
    assert "20270104" in urls[0] and w("CE") == 105 and w("PE") == 97 and w("CE", ex="2027-02-23") == 102
    assert w("CE", ix="ZZZ") is None and w("CE", px=50.0) is None
    assert xc.not_past("CE", 105.0, 105) and not xc.not_past("CE", 105.1, 105) and xc.not_past("PE", 98, 97) and not xc.not_past("PE", 96, 97)
    assert xc.not_past("CE", 1, None) is None


def test_a_live_entry_ignores_its_own_minute():
    p = pb._c3_pos("ABC", "CE", {"key": "O", "strike": 100, "expiry": "x", "lot": 1}, 50, "10:00", DAY)
    p["live"] = True
    t = T0 + dt.timedelta(minutes=45)
    assert not pb.track(p, [(t, 50, 60, 30, 50, 1)], [], "CE") and pb.track(p, [(t + dt.timedelta(minutes=1), 50, 56, 50, 55, 1)], [], "CE")


def test_a_refused_instant_buy_is_tried_again_by_the_minute_check(world, live, monkeypatch):
    e, feed, clock, go = live
    run(31, 34)
    e.update()
    trade(feed, 50)
    ok, tries = (tg.send, tg.send_photo), []
    monkeypatch.setattr(tg, "send", lambda t, pick=False, silent=False: tries.append(t) and False)
    monkeypatch.setattr(tg, "send_photo", lambda png, t, pick=False, silent=False: False)
    monkeypatch.setattr(pb, "time", type("T", (), {"sleep": staticmethod(lambda x: pb.check([], DAY, log=lambda *a: None, now=clock[0], fast=True))}))
    e.on_price("K", 102.3)
    go()                                                                       # the minute check runs between the tries too
    assert world == [] and len(tries) >= 3
    monkeypatch.setattr(tg, "send", ok[0])
    monkeypatch.setattr(tg, "send_photo", ok[1])
    run(35, 36)
    assert len([t for t in world if "BUY" in t]) == 1


def third(e, clock, prices, gap=5):
    """Only 9:46 and 9:47 are in; the feed follows the 9:48 candle itself, with a price every `gap` seconds."""
    run(31, 32)
    clock[0] = T0 + dt.timedelta(minutes=32, seconds=55)
    assert e.update() == {"K", "O"} and not e.armed
    e.on_price("K", 102.0)
    run(33, 33)
    e.update()
    assert e.soon and not e.armed
    for k in range(0, 60, gap):
        clock[0] = T0 + dt.timedelta(minutes=33, seconds=k)
        e.on_price("K", prices[k // gap % len(prices)])


def test_buy_before_the_third_candle_is_published(world, live):
    e, feed, clock, go = live
    third(e, clock, [102.0, 102.3, 101.8])                                     # 102.3 is above the first two candles' 102.2
    trade(feed, 51)
    clock[0] = T0 + dt.timedelta(minutes=34, seconds=1)
    e.on_price("K", 102.31)                                                    # past 102.3, but inside the safety margin
    go()
    e.update()                                                                 # the candle is still missing: the level stays armed
    assert world == [] and e.armed["K"][1]["c3"]["hi"] > 102.3
    clock[0] += dt.timedelta(seconds=1)
    e.on_price("K", 102.4)
    go()
    assert "· 09:49:02" in world[0] and [("BUY" in t) for t in world] == [True, True] and world[1].startswith("Card of")
    run(34, 36)
    assert len([t for t in world if "🔔 BUY" in t]) == 1


def test_third_candle_with_a_hole_or_decided_the_other_way_waits(world, live):
    e, feed, clock, go = live
    third(e, clock, [102.0], gap=20)
    trade(feed, 51)
    clock[0] = T0 + dt.timedelta(minutes=34, seconds=1)
    e.on_price("K", 102.6)
    go()
    assert world == [] and not e.armed                                         # prices missing: wait for the published candle


def test_the_other_end_first_is_final_while_the_candle_is_missing(world, live):
    e, feed, clock, go = live
    third(e, clock, [102.0])
    trade(feed, 51)
    clock[0] = T0 + dt.timedelta(minutes=34, seconds=1)
    e.on_price("K", 101.0)
    e.update()
    e.on_price("K", 102.6)
    go()
    assert world == [] and not e.armed


def test_an_extra_stock_gets_its_confirm_trade_without_a_doc(world, live, monkeypatch):
    e, feed, clock, go = live
    monkeypatch.setattr(no, "INDEXES", {})
    monkeypatch.setattr(no, "C3_EXTRA", {"NEW": {"key": "K", "step": 1}})
    slow = []
    monkeypatch.setattr(pb, "history", lambda key, day: slow.append(key) or [])
    for k in range(29, 31):                                                    # the phone's full check, which has no doc for it
        assert pb.check([], DAY, log=lambda m: None, now=T0 + dt.timedelta(minutes=k, seconds=4)) == {} and not slow
    for k in range(31, 35):
        doc = pb.check([], DAY, log=lambda m: None, now=T0 + dt.timedelta(minutes=k, seconds=4))
    assert doc["NEW"]["c3"]["state"] == "wait" and doc["NEW"]["pos"] is None and e.update() == {"K", "O"}
    trade(feed, 50)
    e.on_price("K", 102.3)
    go()
    assert world[0].startswith("🔔 BUY NEW 100 CE")


def test_the_telegram_list():
    on = [x for x, c in {**no.INDEXES, **no.C3_EXTRA}.items() if "end" not in c and x not in pb.C3_SKIP]
    assert len(on) == 17 and "DIXON" not in on and "SENSEX" not in on and {"SWIGGY", "MCX", "ANGELONE"} <= set(on)


def test_nifty_confirm_buys_the_monthly_option(monkeypatch):
    ex = ["2026-12-29", "2027-01-05", "2027-01-12", "2027-01-19", "2027-01-25", "2027-02-02", "2027-02-23", "2027-03-30"]
    monkeypatch.setattr(no, "contracts", lambda day, ix: [{"key": e, "strike": float(k), "type": t, "expiry": e, "lot": 65}
                                                          for e in ex for k in range(25000, 25600, 50) for t in ("CE", "PE")])
    pick = lambda m, d, strike=None: pb._contract("NIFTY", dt.date(2027, m, d) if m < 12 else dt.date(2026, m, d), "CE", strike, 25270)
    assert [pick(12, 30)["expiry"], pick(1, 25)["expiry"], pick(1, 27)["expiry"]] == ["2027-01-25", "2027-01-25", "2027-02-23"]
    assert pick(12, 30)["strike"] == 25150 and pick(12, 30, 25150)["expiry"] == "2027-01-05"      # the muted old card keeps the weekly


def test_a_skipped_trade_is_recorded_not_sent(world, live, monkeypatch):
    e, feed, clock, go = live
    monkeypatch.setattr(xc, "run", lambda *a: {"skip": "results on 05 Jan", "unknown": []})
    run(31, 34)
    assert e.update() == set() and not e.armed                                 # the live feed does not follow it either
    c = run(35, 50)["ABC"]["c3"]
    assert world == [] and c["quiet"] and c["skip"] == "results on 05 Jan" and c["done"]


def test_a_wide_gap_stops_the_instant_buy_and_the_minute_check_decides(world, live, monkeypatch):
    e, feed, clock, go = live
    monkeypatch.setattr(xc, "spread", lambda key, log=None: 3.1)
    run(31, 34)
    e.update()
    trade(feed, 51)
    e.on_price("K", 102.3)
    go()
    assert world == [] and not pb._CLAIM
    c = run(35, 36)["ABC"]["c3"]
    assert world == [] and "3.1%" in c["skip"]


def test_no_data_does_not_block_and_is_named(world, monkeypatch):
    monkeypatch.setattr(xc, "run", lambda *a: {"skip": None, "unknown": ["sector"]})
    monkeypatch.setattr(xc, "spread", lambda key, log=None: None)
    run(31, 35)
    assert len(world) == 1 and "Not checked (no data): sector, buy-sell gap" in world[0]


def test_the_extra_checks(monkeypatch):
    day, at = DAY, T0 + dt.timedelta(minutes=30)
    opt = {"key": "O", "strike": 100.0, "expiry": "2027-01-26"}
    px = lambda v, t: xc._price(100.0, 100.0, xc._years(t, opt["expiry"]), v, True)
    past = [day - dt.timedelta(days=n) for n in range(10, 0, -1)]
    monkeypatch.setattr(xc, "daily", lambda k, d: [(p, px(0.3, dt.datetime.combine(p, dt.time(15, 30))) if k == "O" else 100.0, 5.0) for p in past])
    now = {"O": px(0.45, at), "K": 100.0, "NSE_INDEX|Nifty PSU Bank": 101.0}
    monkeypatch.setattr(no, "candles", lambda k, d: [(at, 0, 0, 0, now[k], 0.0 if k.startswith("NSE") else 9.0)])
    monkeypatch.setattr(xc, "_RESULTS", {day: {}})
    go = lambda side="CE": xc.run("PNB", "K", side, "09:45", day, None, opt, lambda m: None)
    assert "volatility 45% vs its usual 30%" in go()["skip"]
    now["O"] = px(0.35, at)
    assert go() == {"skip": None, "unknown": []}
    assert "against the PE" in go("PE")["skip"]
    for d, hit in ((day, True), (past[-1], True), (past[-2], False), (day + dt.timedelta(days=1), False)):
        xc._RESULTS[day] = {"PNB": [d]}
        assert bool(go()["skip"]) == hit
    xc._RESULTS.clear()
    assert go() == {"skip": None, "unknown": ["results date"]}
    monkeypatch.delenv("UPSTOX_ANALYTICS_TOKEN", raising=False)
    assert xc.spread("O") is None and xc.wide(None) is None and xc.wide(2.0) is None and xc.wide(2.1)


def test_the_spread_reads_upstox_depth(monkeypatch):
    monkeypatch.setenv("UPSTOX_ANALYTICS_TOKEN", "t")
    book = lambda b, a: json.dumps({"data": {"NSE_FO:X": {"depth": {"buy": [{"price": b}], "sell": [{"price": a}]}}}}).encode()
    for b, a, want in ((99, 101, 2.0), (99, 0, 100.0)):
        monkeypatch.setattr(xc.net, "get", lambda *x, **k: book(b, a))
        assert xc.spread("K") == want


def test_every_telegram_stock_has_a_sector():
    on = {x for x, c in {**no.INDEXES, **no.C3_EXTRA}.items() if "end" not in c and x not in pb.C3_SKIP}
    assert on - set(xc.SECTOR) == {"NIFTY", "BANKNIFTY"}
