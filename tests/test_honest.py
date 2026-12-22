"""The traps an honest swing test must not fall into: look-ahead, impossible fills, holidays, more than 5 slots."""
import numpy as np
import pandas as pd
import pytest

from lab import honest as H
from swing import charges

FEE = charges.cnc_round_trip(H.NOTIONAL, 0)
nan = np.nan


def px(o, l, c, n=None):
    """One column per stock (A, B, ...), one row per session."""
    o, l, c = (np.array(x, float).reshape(len(x), -1) for x in (o, l, c))
    d = pd.bdate_range("2024-01-01", periods=len(o))
    n = np.full(len(o), 100.0) if n is None else n
    return H.Prices(d, [chr(65 + i) for i in range(o.shape[1])], o, l, c, n, n)


def sig(p, rows, **kw):
    s = pd.DataFrame([{"date": p.dates[t], "sym_id": x} for t, x in rows])
    return s.assign(**dict({"atr_abs": 5.0, "priority": 1.0}, **kw))


def test_buys_next_open_sells_last_close_with_slippage():
    p = px([90, 100, 101, 102], [90, 99, 100, 101], [95, 101, 102, 110])
    r = H.forward(p, sig(p, [(0, "A")]), 3, slip=0.001).iloc[0]
    assert r.entry == pytest.approx(100.1) and r.exit == pytest.approx(110 * 0.999)
    assert r.net == pytest.approx(110 * 0.999 / 100.1 - 1 - FEE)


def test_no_look_ahead():
    """Changing prices after the exit changes nothing; the signal day's own bar is never traded."""
    a = px([90, 100, 101, 102, 103], [1, 99, 100, 101, 102], [95, 101, 102, 110, 111])
    b = px([5, 100, 101, 102, 999], [1, 99, 100, 101, 1], [5, 101, 102, 110, 1])
    ra, rb = (H.forward(p, sig(p, [(0, "A")]), 3, stop=0.5) for p in (a, b))
    assert ra.net.iloc[0] == rb.net.iloc[0]


def test_unfinished_trade_is_left_out_even_if_stopped():
    p = px([90, 100, 50], [90, 99, 40], [95, 101, 45])
    assert H.forward(p, sig(p, [(0, "A")]), 3, stop=0.1).status.tolist() == ["open"]


def test_stop_fills_at_stop_or_at_the_open_on_a_gap():
    p = px([90, 100, 99, 99], [90, 99, 92, 90], [95, 100, 95, 95])
    assert H.forward(p, sig(p, [(0, "A")]), 3, stop=0.07, slip=0).exit.iloc[0] == pytest.approx(93)
    p = px([90, 100, 85, 99], [90, 99, 80, 90], [95, 100, 88, 95])
    r = H.forward(p, sig(p, [(0, "A")]), 3, stop=0.07, slip=0).iloc[0]
    assert r.exit == 85 and r.exit_t == 2 and r.stopped
    p = px([90, 100, 95, 99], [90, 99, 89, 90], [95, 100, 95, 95])       # ATR stop: 100 - 2 x 5
    assert H.forward(p, sig(p, [(0, "A")]), 3, stop="atr", slip=0).exit.iloc[0] == 90


def test_limit_fills():
    p = px([[90, 90, 90], [100, 96, 100], [100, 96, 100]], [[90, 90, 90], [97, 95, 99], [99, 95, 99]], [[95, 95, 95], [101, 97, 110], [102, 98, 120]])
    s, lim = sig(p, [(0, "A"), (0, "B"), (0, "C")]), [98, 98, 98]
    r = H.forward(p, s, 2, slip=0, limit=lim)
    assert r.status.tolist() == ["done", "done", "missed"]
    assert r.entry.tolist()[:2] == [98, 96]                     # touched: the limit; opened below: the open
    m = H.missed_report(p, s, 2, None, 0, lim)
    assert m["filled"] == 2 and m["missed"] == 1 and m["missed_would_have_pct"] == pytest.approx((0.2 - FEE) * 100, abs=1e-3)


def test_suspended_stock():
    p = px([90, nan, 100, 100], [90, nan, 99, 99], [95, nan, 101, 101])
    assert H.forward(p, sig(p, [(0, "A")]), 2).status.iloc[0] == "no_bar"
    p = px([90, 100, nan, 70], [90, 99, nan, 69], [95, 101, nan, 71])
    assert H.forward(p, sig(p, [(0, "A")]), 2, slip=0).exit.iloc[0] == 70          # out at the next open it trades
    p = px([90, 100, nan, nan], [90, 99, nan, nan], [95, 60, nan, nan])
    r = H.forward(p, sig(p, [(0, "A")]), 2, slip=0).iloc[0]
    assert r.exit == 60 and r.gone                                                  # never traded again: kept, not dropped


def test_holidays_hold_counts_sessions(tmp_path):
    """Prices sit on the exchange calendar, so a holiday or weekend is never a hold day."""
    duckdb = pytest.importorskip("duckdb")
    con, days = duckdb.connect(), ["2024-01-24", "2024-01-25", "2024-01-29", "2024-01-30"]     # 26 Jan holiday + weekend
    con.execute("CREATE TABLE calendar (date DATE)")
    con.execute("CREATE TABLE eq_daily (date DATE, sym_id VARCHAR, adj_open DOUBLE, adj_low DOUBLE, adj_close DOUBLE)")
    con.execute("CREATE TABLE idx_daily (date DATE, index_key VARCHAR, open DOUBLE, close DOUBLE)")
    for i, d in enumerate(days):
        con.execute("INSERT INTO calendar VALUES (?)", [d])
        con.execute("INSERT INTO eq_daily VALUES (?, 'A', ?, ?, ?)", [d, 100 + i, 99 + i, 100 + i])
        con.execute("INSERT INTO idx_daily VALUES (?, 'nifty 50', 100, ?)", [d, 100 + i])
    p = H.load_prices(con, ["A"])
    r = H.forward(p, sig(p, [(0, "A")]), 3, slip=0).iloc[0]
    assert p.dates[r.exit_t] == pd.Timestamp("2024-01-30") and r.nifty == pytest.approx(0.03)


def test_universe_is_that_days_list():
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute("CREATE TABLE liquidity_universe (date DATE, sym_id VARCHAR, close DOUBLE, liq_rank INT)")
    con.execute("INSERT INTO liquidity_universe VALUES ('2018-01-01','DEAD',50,3), ('2018-01-01','LATER',50,900), "
                "('2026-01-01','LATER',50,3), ('2018-01-01','PENNY',5,4)")
    u = H.universe(con)
    assert u[u.date == "2018-01-01"].sym_id.tolist() == ["DEAD"]


def _flat(n_stocks, days=12):
    z = np.full((days, n_stocks), 100.0)
    return px(z, z - 1, z)


def test_five_slots_and_priority():
    p = _flat(8)
    s = sig(p, [(0, x) for x in "ABCDEFGH"]).assign(priority=range(8))
    tk, _ = H.book(p, H.forward(p, s, 3))
    assert sorted(tk.sym_id) == list("DEFGH")
    s = sig(p, [(0, x) for x in "ABCDE"] + [(2, "F"), (3, "G"), (3, "A")])      # out at session 3's close: free that night
    tk, _ = H.book(p, H.forward(p, s, 3))
    assert tk.sym_id.tolist() == list("ABCDE") + ["A", "G"]


def test_same_signal_twice_is_one_trade():
    p = _flat(1)
    tk, _ = H.book(p, H.forward(p, sig(p, [(0, "A"), (0, "A"), (1, "A")]), 3))
    assert len(tk) == 1


def test_book_size_and_equity_add_up():
    p = px([90, 100, 101, 102], [90, 99, 100, 101], [95, 101, 90, 110])
    tk, eq = H.book(p, H.forward(p, sig(p, [(0, "A")]), 3, slip=0))
    assert tk.qty.iloc[0] == 1000                       # Rs 10,000 risk / (2 x 5 ATR)
    assert eq.iloc[-1] == pytest.approx(H.CAPITAL + tk.pnl.sum())
    assert eq.iloc[2] == pytest.approx(H.CAPITAL - 10000)                # marked to market while held
    tk, _ = H.book(p, H.forward(p, sig(p, [(0, "A")], atr_abs=0.5), 3, slip=0))
    assert tk.qty.iloc[0] == 2000                       # Rs 2 lakh cap


def test_one_signal_day_is_one_bet():
    p = px(np.tile(np.linspace(100, 130, 30)[:, None], (1, 4)), np.tile(np.linspace(99, 129, 30)[:, None], (1, 4)),
           np.tile((np.linspace(100, 130, 30) + np.sin(np.arange(30)))[:, None], (1, 4)))
    pool = {d: np.zeros(3) for d in p.dates}
    one = H.measure(H.forward(p, sig(p, [(t, "A") for t in range(20)]), 3), pool, 350)
    four = H.measure(H.forward(p, sig(p, [(t, x) for t in range(20) for x in "ABCD"]), 3), pool, 350)
    assert four["trades"] == 80 and four["t"] == one["t"]      # four copies of the same bet add no evidence
