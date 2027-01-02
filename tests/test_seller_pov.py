"""The seller point-of-view trades on NIFTY and SENSEX (optionlab/seller_pov.py): signal, stop, trail, 15:10, week limit, one trade a day."""
import datetime as dt

import pytest

from optionlab import extra_checks as xc, nifty_orb as no, phone, seller_pov as sp, telegram_alerts as tg

DAY = dt.date(2027, 1, 5)                      # a Tuesday: NIFTY's own expiry day, so next week's contract is bought
T0 = dt.datetime.combine(DAY, dt.time(9, 15))
at = lambda hm: dt.datetime.combine(DAY, dt.time.fromisoformat(hm)) + dt.timedelta(seconds=4)
k_of = lambda hm: int((at(hm) - T0).total_seconds() // 60)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Flat NIFTY 26,000 / SENSEX 85,000 until a test moves them; w.px[key] = {minute: price from then on}."""
    class W:
        sent, px, ok, now = [], {"N": {0: 26000}, "S": {0: 85000}, "O": {0: 200}}, True, None
    w = W()

    def candles(key, day):
        if day != DAY:
            return [(dt.datetime.combine(day, dt.time(15, m)), 1, 1, 1, c, 1.0) for m, c in ((29, 26000.0), (39, 26600.0))]     # 15:39: closing session, not used
        out, p = [], None
        for k in range(k_of(w.now.strftime("%H:%M"))):
            q = float(w.px[key[0]].get(k, p or 0))
            o = p if p is not None else q
            out.append((T0 + dt.timedelta(minutes=k), o, max(o, q), min(o, q), q, 10.0))
            p = q
        return out
    monkeypatch.setattr(no, "candles", candles)
    monkeypatch.setattr(no, "PICKS", str(tmp_path))
    monkeypatch.setattr(no, "LIVE_PRICE", None)
    monkeypatch.setattr(no, "INDEXES", {"NIFTY": {"key": "N", "step": 50}, "SENSEX": {"key": "S", "step": 100}})
    monkeypatch.setattr(no, "INDEX_KEY", "N")
    monkeypatch.setattr(no, "contracts", lambda day, ix: [{"key": "O%s%d%s%s" % (ix, s, t, e), "strike": float(s), "type": t, "expiry": e, "lot": 65 if ix == "NIFTY" else 20}
                                                        for s in range(25000, 27000, 50) for t in ("CE", "PE") for e in ("2027-01-05", "2027-01-12")] if ix == "NIFTY" else
                        [{"key": "OS%d%s" % (s, t), "strike": float(s), "type": t, "expiry": "2027-01-07", "lot": 20} for s in range(83000, 87000, 100) for t in ("CE", "PE")])
    monkeypatch.setattr(xc, "daily", lambda key, day: [(dt.date(2027, 1, 4), 26000.0, 0)])
    far = {("NIFTY", "2027-01-12", "CE"): [(900, 27000.0, 26000.0), (500, 26100.0, 26000.0), (400, 26200.0, 26000.0)], ("NIFTY", "2027-01-12", "PE"): [(500, 25900.0, 26000.0)]}
    near = {("NIFTY", "2027-01-05", t): [(999, 26000.0, 26000.0)] for t in ("CE", "PE")}
    monkeypatch.setattr(xc, "_OI", {DAY: {**far, **near}})
    monkeypatch.setattr(tg, "C3_ONLY", True)
    monkeypatch.setattr(tg, "send", lambda t, pick=False, silent=False: w.ok and not tg.muted(pick) and (w.sent.append(t) or True))

    def run(a, b):
        for k in range(k_of(a), k_of(b) + 1):
            w.now = T0 + dt.timedelta(minutes=k, seconds=4)
            sp.check(w.now, log=lambda m: None)
        return sp.load(DAY)
    w.run = run
    return w


def test_levels_use_next_expiry_and_two_percent(world):
    assert sp.walls(DAY) == {"CE": 26100.0, "PE": 25900.0, "expiry": "2027-01-12"}      # 27,000 has more, but is over 2% away


def test_buy_both_two_strikes_in_the_money(world):
    world.px["N"][k_of("11:02")], world.px["S"][k_of("11:01")] = 26120, 85300
    d = world.run("09:45", "11:04")
    assert "NIFTY" not in d and not world.sent                                             # the 5-minute candle is not complete
    d = world.run("11:05", "11:30")
    assert (d["NIFTY"]["strike"], d["NIFTY"]["expiry"], d["NIFTY"]["stop"], d["NIFTY"]["entry_at"]) == (26000, "2027-01-12", 180, "11:05")
    assert (d["SENSEX"]["strike"], d["SENSEX"]["stop"]) == (85100, 140)
    assert len(world.sent) == 2 and all("BUY NOW" in t for t in world.sent)


def test_sensex_waits_for_its_own_range_and_0950_start(world):
    world.px["N"][k_of("09:20")] = 25800
    d = world.run("09:45", "10:40")
    assert d["NIFTY"]["side"] == "PE" and d["NIFTY"]["entry_at"] == "09:50" and d["NIFTY"]["strike"] == 25900 and "SENSEX" not in d
    world.px["S"][k_of("10:42")] = 84900
    assert world.run("10:41", "10:46")["SENSEX"]["entry_at"] == "10:45"


def test_stop_then_no_second_trade(world):
    world.px["N"][k_of("09:20")] = 26150
    world.px["O"][k_of("10:00")] = 170
    d = world.run("09:45", "11:30")["NIFTY"]
    assert (d["status"], d["exit"], d["exit_at"], d["why"]) == ("closed", 180, "10:00", "Stop-loss hit") and -1450 < d["net"] < -1300
    assert [("BUY" in t, "SELL ·" in t) for t in world.sent] == [(True, False), (False, True)]


def test_trail(world):
    world.px["N"][k_of("09:20")] = 26150
    world.px["O"].update({k_of("10:00"): 259, k_of("10:05"): 262, k_of("10:10"): 290, k_of("10:20"): 255})
    assert world.run("09:45", "10:05")["NIFTY"]["stop"] == 180
    assert world.run("10:06", "10:08")["NIFTY"]["stop"] == 232
    d = world.run("10:09", "10:30")["NIFTY"]
    assert (d["exit"], d["why"], d["status"]) == (260, "Trailing stop hit", "closed") and sum("MOVE STOP" in t for t in world.sent) == 2


def test_sensex_has_no_target_and_sells_at_1510(world):
    world.px["N"][k_of("10:40")], world.px["S"][k_of("10:40")], world.px["O"][k_of("12:00")] = 26150, 85300, 600
    d = world.run("09:45", "15:09")["SENSEX"]
    assert d["status"] == "open" and d["stop"] == 140
    d = world.run("15:10", "15:11")["SENSEX"]
    assert (d["exit"], d["exit_at"], d["why"]) == (600, "15:10", "15:10 exit")


def test_week_limit(world):
    no._save({"NIFTY": {"status": "closed", "net": -6100}}, sp._path(dt.date(2027, 1, 4)))
    world.px["N"][k_of("09:20")] = 26150
    assert world.run("09:45", "10:30")["NIFTY"]["status"] == "week limit" and len(world.sent) == 1 and "SKIPPED" in world.sent[0]


def test_late_start_does_not_chase(world):
    world.px["N"][k_of("09:20")] = 26150
    assert world.run("10:20", "10:30")["NIFTY"]["status"] == "missed" and "BUY" not in world.sent[0]


def test_no_signal_after_1430_and_unsent_is_sent_again(world):
    world.px["N"][k_of("14:31")] = 26150
    assert "NIFTY" not in world.run("14:20", "14:50")
    world.px["N"] = {0: 26150}
    world.ok = False
    assert not world.sent
    (sp._path(DAY) and __import__("os").remove(sp._path(DAY)))
    world.run("09:50", "09:51")
    world.ok = True
    world.run("09:52", "09:55")
    assert len(world.sent) == 1 and "BUY NOW" in world.sent[0]


def test_late_candle_is_waited_for(world, monkeypatch):
    world.px["N"] = {0: 26150}
    world.now = at("09:50")
    full = no.candles
    monkeypatch.setattr(no, "candles", lambda key, day: full(key, day)[:-1] if day == DAY else full(key, day))
    assert sp.check(world.now, log=lambda m: None) is True and not world.sent
    monkeypatch.setattr(no, "candles", full)
    assert sp.check(world.now, log=lambda m: None) is False and len(world.sent) == 1


def test_live_feed_stop_alert(world, tmp_path, monkeypatch):
    monkeypatch.setattr(tg, "STATE", str(tmp_path))
    monkeypatch.setattr(phone.fake_bo, "SET", ())
    world.px["N"] = {0: 26150}
    key = world.run("09:45", "09:51")["NIFTY"]["key"]
    ex = phone.Exits(DAY)
    assert ex.update([]) == {key}
    ex.on_price(key, 181.0)
    assert len(world.sent) == 1
    ex.on_price(key, 179.5)
    ex.on_price(key, 179.0)
    assert len(world.sent) == 2 and "STOP HIT NOW" in world.sent[1]
    assert sp.open_now(DAY) and not tg.muted(tg.SP) and tg.muted(True)
