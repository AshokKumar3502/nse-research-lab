"""The 17 Dec 2026 diagnostics: MFE/MAE, the what-if replay's safety, the day review text, the stale-feed watchdog,
and the credit-spread payoff."""
import datetime as dt
import time

from optionlab import credit_spread, live_feed, nifty_orb, phone, pick_alerts


def test_excursion():
    assert nifty_orb.excursion(100, [104, 120], [97, 85]) == (20.0, -15.0)
    assert nifty_orb.excursion(80, [], []) == (0.0, 0.0)
    assert nifty_orb.excursion(0, [1], [1]) == (None, None)


def test_what_if_restores_settings_even_on_error(monkeypatch):
    before = (nifty_orb.PICKS, nifty_orb.WIDTHS, nifty_orb.EARLY_FROM, nifty_orb.NIFTY_SKIP_FROM, nifty_orb.LIVE_PRICE)
    seen = {}

    def boom(day, log=None, index=None):
        seen["early"] = nifty_orb.EARLY_FROM
        raise OSError("network")
    monkeypatch.setattr(nifty_orb, "run", boom)
    try:
        nifty_orb.what_if(dt.date(2026, 12, 17), "PNB", "early")
    except OSError:
        pass
    assert seen["early"] == dt.date.max
    assert (nifty_orb.PICKS, nifty_orb.WIDTHS, nifty_orb.EARLY_FROM, nifty_orb.NIFTY_SKIP_FROM, nifty_orb.LIVE_PRICE) == before


def test_review_waits_for_the_close_and_runs_once(monkeypatch, tmp_path):
    monkeypatch.setattr(nifty_orb, "PICKS", str(tmp_path))
    monkeypatch.setattr(nifty_orb, "what_if", lambda day, index, rule: {"net": 900.0, "why": "Target T3", "exit": 1, "exit_at": "11:00"})
    d = {"day": "2026-12-17", "index": "PNB", "status": "closed", "net": -300.0, "why": "5-min exit: option below entry"}
    s = {"day": "2026-12-17", "index": "ABB", "status": "no trade", "skipped": "nifty"}
    plain = {"day": "2026-12-17", "index": "DLF", "status": "closed", "net": 50.0, "why": "15:15 exit"}
    assert nifty_orb.review([d, s, plain], dt.datetime(2026, 12, 17, 14, 0)) == 0
    assert nifty_orb.review([d, s, plain], dt.datetime(2026, 12, 17, 15, 20)) == 2
    assert d["regret"]["better"] == 1200.0 and s["regret"]["better"] == 900.0 and "regret" not in plain
    assert nifty_orb.review([d, s, plain], dt.datetime(2026, 12, 17, 15, 21)) == 0


def test_day_review_text():
    t = pick_alerts.day_review([{"index": "A", "side": "CE", "status": "closed", "net": -100.0, "gross": -50.0, "charges": 50.0,
                                 "why": "SL: x", "mfe_pct": 5.0, "mae_pct": -20.0}], "Fri 18 Dec")
    assert "Gross −₹50 · charges ₹50 (100% of gross) · net −₹100" in t and "5-min check" not in t
    assert pick_alerts.day_review([{"status": "no trade"}], "x") is None


def test_stale_reason():
    assert phone.stale_reason(0, None) is None and phone.stale_reason(1, 89) is None
    assert phone.stale_reason(2, 10).startswith("Upstox")
    assert "reconnecting" in phone.stale_reason(0, 91)


def test_watcher_quiet_and_reconnect_flag():
    w = live_feed.Watcher("t", lambda k, p: None)
    assert w.quiet("K") is None                        # not connected
    w.opened_at = time.time() - 100
    assert w.quiet("K") >= 99                          # connected, never ticked
    w._message({"feeds": {"K": {"ltpc": {"ltp": 10.5}}}})
    assert w.quiet("K") <= 1 and w.last["K"] == 10.5
    w.reconnect()
    assert w.reset is True


def test_credit_spread_payoff_is_capped():
    legs = [("CE", 100, -1, 6), ("PE", 100, -1, 6), ("CE", 110, 1, 2), ("PE", 90, 1, 2)]
    assert credit_spread.payoff(legs, 100) == 8
    assert credit_spread.payoff(legs, 150) == credit_spread.payoff(legs, 200) == -2
