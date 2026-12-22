"""Risk limits on the paper book (research/risk_desk.apply)."""
import copy

import duckdb
import pytest

from papertrade import book
from research import risk_desk as rd

L = dict(rd.limits(), capital=1000000, proven=[], peak_from=None)


def _con():
    con = duckdb.connect()
    con.execute("CREATE TABLE eq_daily AS SELECT DATE '2026-12-01' AS date, 'A' AS sym_id, 1.0 AS adj_close")
    con.execute("CREATE TABLE industries AS SELECT 'A' AS symbol, 'Bank' AS industry")
    return con


def _t(sym, day="2026-12-23", kind="swing", entry=100.0, sl=95.0, qty=500, pnl=1000.0, **k):
    t = {"id": "S-%s-%s" % (day, sym), "kind": kind, "symbol": sym, "industry": sym, "signal_date": day, "entry_date": day,
         "entry_at": day + " 09:30", "entry": entry, "sl": sl, "qty": qty, "status": "open", "exit_date": None, "exit": None,
         "exit_reason": None, "gross": pnl, "charges": 0.0, "net": pnl, "rank": 1,
         "marks": [{"date": day, "day_pnl": pnl, "total_pnl": pnl}]}
    return dict(t, **k)


def test_old_trades_and_options_are_untouched():
    old, opt = _t("OLD", "2026-12-22"), _t("NIFTY 1 CE", kind="option")
    before = copy.deepcopy([old, opt])
    assert rd.apply([old, opt], _con(), {}, L) == before


def test_new_trade_is_resized_and_keeps_the_full_size_record():
    t = rd.apply([_t("A", sl=90.0)], _con(), {}, L)[0]
    assert t["qty"] == 250 and t["gross"] == 500.0 and t["marks"][0]["total_pnl"] == 500.0    # Rs 2,500 / Rs 10
    assert t["paper"]["qty"] == 500 and t["paper"]["gross"] == 1000.0
    assert t["net"] == pytest.approx(500.0 - round(book._fee("swing", 25000.0) / 2, 2))


def test_open_loss_stops_new_trades_until_peak_from_is_set():
    old = _t("OLD", "2026-12-22", sl=99.9, qty=10, pnl=-120000.0)          # only an OPEN loss: 12% below the peak
    t = rd.apply([old, _t("A")], _con(), {}, L)[1]
    assert t["status"] == "skipped" and t["qty"] == 0 and "12.0% below its peak" in t["exit_reason"]
    assert t["paper"]["status"] == "open" and book.summary([old])["all"]["trades"] == 1
    t = rd.apply([old, _t("A")], _con(), {}, dict(L, peak_from="2026-12-22"))[1]
    assert t["status"] == "open" and t["qty"] > 0


def test_decision_is_kept_on_a_rebuild():
    first = rd.apply([_t("A", sl=90.0)], _con(), {}, L)[0]
    again = rd.apply([_t("A", sl=90.0, pnl=3000.0)], _con(), {first["id"]: first}, dict(L, capital=1))[0]
    assert again["qty"] == 250 and again["gross"] == 1500.0


def test_same_stock_shares_one_budget_and_stock_of_the_day_goes_first():
    a, b = _t("A", sl=95.0, rank=1), _t("A", sl=95.0, rank=2, top3=1)
    b["id"] = "S-2"
    rd.apply([a, b], _con(), {}, L)
    assert b["qty"] == 500 and a["status"] == "skipped"


def test_three_correlated_stocks_share_one_budget(monkeypatch):
    monkeypatch.setattr(rd, "corr_fn", lambda con, lim: lambda a, b, d: 0.9)
    ts = [_t(s, sl=95.0, rank=i) for i, s in enumerate("ABC", 1)]
    ts[0]["sl"] = ts[1]["sl"] = 87.5                     # A takes the whole Rs 2,500
    rd.apply(ts, _con(), {}, L)
    assert [t["qty"] for t in ts] == [200, 0, 0]
    ts = [_t(s, sl=95.0, rank=i) for i, s in enumerate("ABC", 1)]
    first = dict(copy.deepcopy(ts[0]), qty=100)          # A at Rs 500 risk, held since the day before
    first.update(id="old", entry_date="2026-12-22", entry_at="2026-12-22 09:30", gross=0.0, net=0.0, marks=[])
    out = rd.apply([first, ts[1], ts[2]], _con(), {}, L)
    assert sum(t["qty"] * 5 for t in out) <= 2500 and out[1]["desk"]["cluster"] == "A"
