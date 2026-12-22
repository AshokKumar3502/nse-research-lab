"""Look-ahead and fill tests for research/stocks_in_play.py."""
import datetime as dt

import duckdb
import numpy as np
import pandas as pd

from research import stocks_in_play as sip

N = sip.N_COLS


def bars(price=100.0):
    O = np.full((1, N), price)
    return O.copy(), O.copy() + 0.1, O.copy() - 0.1, O.copy()


def test_long_fill_at_trigger_then_stop_gap_exits_at_open():
    O, H, L, C = bars()
    H[0, 3] = 101.0                                   # trigger 100.5 reached inside bar 3
    O[0, 10], L[0, 10] = 98.0, 97.9                   # bar 10 opens below the stop 99.5
    r = sip.simulate(O, H, L, C, np.array([100.5]), 1, stop_dist=np.array([1.0]))
    assert r["entered"][0] and r["e"][0] == 3 and r["fill"][0] == 100.5
    assert r["stopped"][0] and r["x"][0] == 10 and r["exit"][0] == 98.0


def test_gap_through_trigger_fills_at_open():
    O, H, L, C = bars()
    O[0, 2], H[0, 2], L[0, 2] = 102.0, 102.2, 101.9
    r = sip.simulate(O, H, L, C, np.array([100.5]), 1, stop_dist=np.array([1.0]))
    assert r["e"][0] == 2 and r["fill"][0] == 102.0 and r["stop"][0] == 101.0


def test_same_bar_entry_and_stop_is_a_loss_at_the_stop():
    O, H, L, C = bars()
    H[0, 5], L[0, 5] = 101.0, 99.0
    r = sip.simulate(O, H, L, C, np.array([100.5]), 1, stop_level=np.array([99.6]))
    assert r["stopped"][0] and r["x"][0] == 5 and r["exit"][0] == 99.6


def test_no_stop_exits_at_1509_close_and_ignores_later_bars():
    O, H, L, C = bars()
    H[0, 0] = 100.6
    C[0, N - 1] = 103.0
    r = sip.simulate(O, H, L, C, np.array([100.5]), 1, stop_dist=np.array([5.0]))
    assert not r["stopped"][0] and r["exit"][0] == 103.0 and r["x"][0] == N - 1


def test_short_side_and_entry_window_closes_at_1100():
    O, H, L, C = bars()
    L[0, sip.ENTRY_COLS] = 99.0                        # 11:00 bar: too late
    r = sip.simulate(O, H, L, C, np.array([99.5]), -1, stop_dist=np.array([1.0]))
    assert not r["entered"][0]
    L[0, 7] = 99.4
    H[0, 20] = 100.6                                   # stop 100.5
    r = sip.simulate(O, H, L, C, np.array([99.5]), -1, stop_dist=np.array([1.0]))
    assert r["e"][0] == 7 and r["fill"][0] == 99.5 and r["stopped"][0] and r["exit"][0] == 100.5


def test_missing_late_bars_means_no_trade():
    O, H, L, C = bars()
    H[0, 0] = 100.6
    for M in (O, H, L, C):
        M[0, 200:] = np.nan                            # data stops at 12:40
    r = sip.simulate(O, H, L, C, np.array([100.5]), 1, stop_dist=np.array([5.0]))
    assert not r["entered"][0]


def _con(vol_day16_late=10, vol_day17=10):
    con = duckdb.connect()
    days = pd.bdate_range("2022-01-03", periods=17)
    rows = []
    for i, d in enumerate(days):
        for m in range(10):                                         # 09:15 .. 09:24
            ts = pd.Timestamp(d) + pd.Timedelta(hours=9, minutes=15 + m)
            v = 100 if m < 5 else 10
            if i == 15:
                v = 300 if m < 5 else vol_day16_late                  # day 16 opening volume 3x
            if i == 16:
                v = vol_day17
            rows.append((d.date(), "X", ts, 10.0, 10.5, 9.5, 10.2, v, 0.0, "upstox"))
    con.execute("CREATE TABLE minute_bars (date DATE, symbol VARCHAR, ts TIMESTAMP, open DOUBLE, high DOUBLE, "
                "low DOUBLE, close DOUBLE, volume BIGINT, oi DOUBLE, source VARCHAR)")
    con.executemany("INSERT INTO minute_bars VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    con.execute("CREATE TABLE calendar AS SELECT DISTINCT date FROM minute_bars")
    con.execute("CREATE TABLE fo_universe AS SELECT DISTINCT date, 'X' AS symbol, 'X' AS fo_symbol FROM minute_bars")
    con.execute("CREATE TABLE eq_daily AS SELECT 'X' AS sym_id, date, 10.0 adj_close, 10.5 adj_high, 9.5 adj_low "
                "FROM (SELECT DISTINCT date FROM minute_bars)")
    return con, days


def test_rvol_uses_only_prior_sessions_and_opening_minutes():
    con, days = _con()
    f = sip.day_facts(con).set_index("date")
    d16 = pd.Timestamp(days[15])
    assert abs(f.at[d16, "rvol"] - 3.0) < 1e-9 and f.at[d16, "v5_n"] == 14
    con2, _ = _con(vol_day16_late=99999, vol_day17=99999)             # later minutes / next day change
    f2 = sip.day_facts(con2).set_index("date")
    assert abs(f2.at[d16, "rvol"] - 3.0) < 1e-9
    assert days[0] not in set(f.index.date)                            # first day: no previous-session universe


def test_daily_loss_limit_blocks_entries_after_closed_losses():
    d = pd.DataFrame({"date": [pd.Timestamp("2024-01-02")] * 5, "symbol": list("abcde"),
                      "fc_open": 100.0, "fc_close": 101.0})
    for c, v in dict(entered=True, fill=100.0, stop=98.0, stopped=True).items():
        d["%s_LB" % c] = v
    d["e_LB"] = [0, 10, 20, 30, 40]
    d["x_LB"] = [5, 15, 25, 35, 45]
    d["exit_LB"] = 97.0                                                # each loses about Rs 800 (gap through)
    for c in ("entered", "e", "fill", "stop", "exit", "x", "stopped"):
        d["%s_SB" % c] = d["%s_LB" % c]
    t, n_skip = sip.trades(d, d.index, "B", 0.0005, pd.DataFrame())
    assert len(t) == 2 and n_skip == 0                                 # two losers reach -1,500; rest blocked
