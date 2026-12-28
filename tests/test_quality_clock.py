"""warehouse.quality: the calendar-vs-clock and minute-hole checks catch the 19 Nov - 21 Dec 2026 gaps."""
import datetime as dt

from warehouse.quality import _clock_lag, _holes

D = dt.date
HOL = {"2026-11-24", "2026-12-25"}


def test_clock_lag_sees_a_month_nothing_loaded():
    s, detail = _clock_lag(D(2026, 11, 19), D(2026, 12, 21), 19, HOL)
    assert s == "fail" and ", 21 trading" in detail


def test_clock_lag_ok_and_timing():
    assert _clock_lag(D(2026, 12, 21), D(2026, 12, 21), 19, HOL)[0] == "ok"
    assert _clock_lag(D(2026, 12, 18), D(2026, 12, 21), 10, HOL)[0] == "ok"       # Monday morning: Friday is last
    assert ", 1 trading" in _clock_lag(D(2026, 12, 24), D(2026, 12, 28), 19, HOL)[1]   # 25 Dec is a holiday


def test_holes():
    s, _, bad = _holes([(D(2026, 11, 18), 291), (D(2026, 11, 19), 1), (D(2026, 11, 20), 1), (D(2026, 12, 14), 224)])
    assert s == "warn" and bad == ["2026-11-19", "2026-11-20"]
    assert _holes([(1, 200), (2, 210), (3, 205)])[0] == "ok"
    assert _holes([(1, 0), (2, 0), (3, 210), (4, 205)])[0] == "ok"       # the cloud's window starts at day 3
