"""research/institution.py on a made-up warehouse: hand-checked trades, no look-ahead, finds a planted edge, rejects noise."""
import datetime as dt

import duckdb
import numpy as np
import pandas as pd
import pytest

from research import institution as ins


def make(ndays=40, nsym=12, plant=0.0, seed=0, start="2024-10-01"):
    rng = np.random.default_rng(seed)
    days = [d.date() for d in pd.bdate_range(start, periods=ndays)]
    syms = ["S%02d" % i for i in range(nsym)]
    mins = pd.date_range("2000-01-01 09:15", periods=375, freq="min").time
    bars, eq, fu, dl, poi, close, oi = [], [], [], [], [], dict.fromkeys(syms, 100.0), dict.fromkeys(syms, 1000.0)
    prev = {}
    for d in days:
        for s in syms + ["NIFTY 50"]:
            drift = plant * prev.get(s, 0)
            step = rng.normal(0, .0006, 375)
            step[31:] += drift / 344
            c = 100 * np.exp(np.cumsum(step))
            o = np.concatenate([[100], c[:-1]])
            bars.append(pd.DataFrame({"date": d, "symbol": s, "ts": [dt.datetime.combine(d, m) for m in mins], "open": o,
                                      "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c, "volume": 100.0}))
        for s in syms:
            r, up = rng.normal(0, .02), rng.random() < .6
            close[s] *= 1 + r
            oi[s] *= 1.05 if up else .95
            prev[s] = np.sign(r) if up else 0
            eq.append((d, s, s, close[s], 1.0))
            fu += [(d, s, "FUTSTK", d + dt.timedelta(30), oi[s] * .7), (d, s, "FUTSTK", d + dt.timedelta(60), oi[s] * .3)]
            dl.append((d, s, "EQ", 40 + rng.normal(0, 5)))
        poi.append((d, "FII", *rng.integers(1000, 2000, 4).astype(float)))
    con = duckdb.connect()
    for name, df in {"minute_bars": pd.concat(bars), "eq_daily": pd.DataFrame(eq, columns=["date", "sym_id", "symbol", "adj_close", "adj_factor"]),
                     "fo_futures": pd.DataFrame(fu, columns=["date", "symbol", "instrument", "expiry", "oi"]),
                     "delivery": pd.DataFrame(dl, columns=["date", "symbol", "series", "deliv_pct"]),
                     "participant_oi": pd.DataFrame(poi, columns=["date", "participant", "fut_idx_long", "fut_idx_short", "fut_stk_long", "fut_stk_short"])}.items():
        con.register("x", df)
        con.execute("CREATE TABLE %s AS SELECT * FROM x" % name)
        con.unregister("x")
    con.execute("CREATE TABLE calendar AS SELECT DISTINCT date FROM eq_daily")
    con.execute("CREATE TABLE fo_universe AS SELECT DISTINCT date, symbol, symbol AS fo_symbol FROM fo_futures")
    return con, days


def run(con, days):
    return ins.score(ins.load(con, days[0], days[-1], log=lambda *_: None), .001)


def test_trades_match_a_plain_loop():
    con, days = make(ndays=12, nsym=4)
    ev = run(con, days)
    assert len(ev) > 20 and not ev.duplicated(["date", "symbol"]).any()
    for r in ev.itertuples():
        b = con.execute("SELECT ts, open, high, low, close FROM minute_bars WHERE symbol = ? AND date = ? ORDER BY ts", [r.symbol, r.date.date()]).fetchall()
        rng = [x for x in b if x[0].time() < dt.time(9, 45)]
        hi, lo = max(x[2] for x in rng), min(x[3] for x in rng)
        i = next(k for k, x in enumerate(b) if x[0].time() >= dt.time(9, 45) and (x[4] > hi or x[4] < lo))
        side = 1 if b[i][4] > hi else -1
        out = None
        for x in b[i + 1:]:
            if x[0].time() >= dt.time(15, 15):
                break
            out = x[4]
            if side > 0 and x[3] <= lo:
                out = min(lo, x[1])
                break
            if side < 0 and x[2] >= hi:
                out = max(hi, x[1])
                break
        assert r.side == side and r.entry == b[i + 1][1]
        assert r.net == pytest.approx(100 * side * (out / b[i + 1][1] - 1) - .1)


def test_same_day_flows_are_never_used():
    """Changing a day's own end-of-day data must not change that day's scores (only later days')."""
    con, days = make(ndays=15, nsym=6)
    a = run(con, days)
    d = days[-1]
    con.execute("UPDATE fo_futures SET oi = oi * 9 WHERE date = ?", [d])
    con.execute("UPDATE delivery SET deliv_pct = 99 WHERE date = ?", [d])
    con.execute("UPDATE participant_oi SET fut_idx_long = 9e9, fut_stk_long = 9e9 WHERE date = ?", [d])
    con.execute("UPDATE eq_daily SET adj_close = adj_close * 2 WHERE date = ?", [d])
    pd.testing.assert_frame_equal(a[ins.INPUTS + ["net"]], run(con, days)[ins.INPUTS + ["net"]])


def test_crowd_ignores_the_same_minute():
    t = pd.Timestamp("2025-01-01 09:50")
    ev = pd.DataFrame({"date": [t.normalize()] * 7, "sig": [t] * 5 + [t + pd.Timedelta(minutes=1)] * 2, "side": [1, 1, 1, 1, 1, 1, -1]})
    assert list(ins.crowd(ev)) == [0, 0, 0, 0, 0, 1, -1]


def test_finds_a_planted_edge_and_rejects_noise():
    con, days = make(ndays=130, nsym=25, plant=.012, seed=1)
    _, rows = ins.report(run(con, days), .001)
    v = rows.set_index("input")["verdict"]
    assert v["oi"] != "NO EDGE SHOWN" and v["fii_idx"] == "NO EDGE SHOWN"
    con, days = make(ndays=130, nsym=25, plant=0, seed=2)
    text, rows = ins.report(run(con, days), .001)
    assert (rows["verdict"] == "NO EDGE SHOWN").all() and "| score 2+" in text
