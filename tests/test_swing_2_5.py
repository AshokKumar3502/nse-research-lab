"""Signals of the 2-5 day ideas: nothing from the future, renames, skips, and a period that runs only once."""
import numpy as np
import pandas as pd
import pytest

from lab import honest as H
from research import swing_2_5 as S

duckdb = pytest.importorskip("duckdb")


def _con(n, last_close=110.0, future=1.0):
    con, d = duckdb.connect(), pd.bdate_range("2024-01-01", periods=n)
    e = pd.DataFrame({"date": d, "sym_id": "NEW", "symbol": ["OLD" if i < 15 else "NEW" for i in range(n)], "series": "EQ",
                      "adj_high": 101.0, "adj_low": 99.0, "adj_close": 100.0, "adj_volume": 1000.0})
    v = pd.DataFrame({"date": d, "symbol": e.symbol, "series": "EQ", "deliv_pct": 40.0})
    e.loc[25, ["adj_high", "adj_close", "adj_volume"]] = [111.0, last_close, 2000.0]      # the breakout day
    v.loc[25, "deliv_pct"] = 50.0
    e.loc[26:, ["adj_high", "adj_close", "adj_volume"]] *= future
    v.loc[26:, "deliv_pct"] *= future
    con.register("eq_daily", e)
    con.register("delivery", v)
    return con


def _hits(con):
    x = S.volume_delivery(con).assign(nifty_above_ma200=1)
    return sorted(x[S.breakout(x)].date)


def test_breakout_fires_and_follows_a_rename():
    assert _hits(_con(26)) == [pd.bdate_range("2024-01-01", periods=26)[25]]
    assert _hits(_con(26, last_close=100.5)) == []                    # not above the old high


def test_breakout_has_no_look_ahead():
    day = pd.bdate_range("2024-01-01", periods=26)[25]
    for future in (0.01, 1.0, 50.0):
        assert day in _hits(_con(32, future=future))
    a, b = (S.volume_delivery(c) for c in (_con(26), _con(32, future=50.0)))
    m = b[b.date <= day].reset_index(drop=True)
    pd.testing.assert_frame_equal(a.sort_values("date").reset_index(drop=True), m.sort_values("date").reset_index(drop=True))


def test_net_buys_drops_two_sided_clients():
    cr = 1e7
    rows = {("2024-01-01", "AAA", "FUND", 1, 9 * cr), ("2024-01-01", "AAA", "SELLER", -1, 3 * cr), ("2024-01-01", "BBB", "HFT", 1, 90 * cr),
            ("2024-01-01", "BBB", "HFT", -1, 10 * cr), ("2024-01-01", "CCC", "FUND", 1, 9 * cr), ("2024-01-01", "CCC", "SELLER", -1, 5 * cr)}
    s = S.net_buys(rows)
    assert s.symbol.tolist() == ["AAA"] and s.net.iloc[0] == pytest.approx(6 * cr)


def test_skips():
    z = np.full((10, 1), 100.0)
    d = pd.bdate_range("2024-01-01", periods=10)
    p = H.Prices(d, ["A"], z, z, z, z[:, 0], z[:, 0])
    s = pd.DataFrame({"date": [d[2]], "sym_id": ["A"]})
    assert len(S.skip(p, s, 3, {(d[2], "A")})) == 1 and len(S.skip(p, s, 3, {(d[3], "A")})) == 0      # banned on the entry day
    for t, kept in ((2, 1), (3, 0), (5, 0), (6, 1)):                                              # held over sessions 3 to 5
        assert len(S.skip(p, s, 3, set(), {"A": np.array([t])})) == kept


def test_a_period_runs_only_once(tmp_path, monkeypatch):
    f = tmp_path / "test.json"
    f.write_text("{}")
    monkeypatch.setattr(S, "TEST", str(f))
    with pytest.raises(SystemExit, match="run once"):
        S.main("test")
    assert f.read_text() == "{}"
