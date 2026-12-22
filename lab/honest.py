"""Honest trade-by-trade tester for every swing rule (hold 2 to 20 sessions).

A signal known at session t's close is bought at session t+1's open plus slippage and sold at the close of its last
hold session less slippage, or at its stop (at the open when it gaps through). Limit entries fill only when the low
reaches the limit, at the open when it opens below. A stock with no bar on the entry day is not traded; one with no
bar on the exit day is sold at its next open, or marked at its last close if it never trades again.
Each result carries NIFTY 50 over the same days and random stocks from the same day's top 500 under the same exits.
The book is one Rs 10 lakh account: 5 slots, 1% risk to a 2-ATR distance, at most Rs 2 lakh a stock.
"""
import math

import numpy as np
import pandas as pd

from swing import charges

CAPITAL, SLOTS, RISK, MAX_STOCK = 1_000_000.0, 5, 0.01, 200_000.0
STOP_ATR = 2.0
NOTIONAL = 100_000.0       # trade size behind the per-trade % (the flat DP charge needs one)
TEST_FROM = 2023           # 2017-2022 develop, 2023 on test


class Prices:
    """Adjusted prices as [session, stock] arrays on the market calendar."""

    def __init__(self, dates, syms, o, l, c, nifty_open, nifty_close):
        self.dates, self.syms = pd.DatetimeIndex(dates), list(syms)
        self.o, self.l, self.c = o, l, c
        self.no, self.nc = np.asarray(nifty_open, float), np.asarray(nifty_close, float)
        self.di = {d: i for i, d in enumerate(self.dates)}
        self.si = {s: i for i, s in enumerate(self.syms)}
        self.last = pd.DataFrame(c).ffill().to_numpy()
        T = len(self.dates)
        nxt = np.full((T + 1, len(self.syms)), T, dtype=np.int32)      # next session with a bar, T = never
        for i in range(T - 1, -1, -1):
            nxt[i] = np.where(np.isfinite(o[i]) & np.isfinite(c[i]), i, nxt[i + 1])
        self.nxt = nxt


def load_prices(con, syms):
    cal = [r[0] for r in con.execute("SELECT date FROM calendar ORDER BY date").fetchall()]
    df = con.execute("SELECT date, sym_id, adj_open o, adj_low l, adj_close c FROM eq_daily "
                     "WHERE sym_id IN (SELECT unnest(?)) AND adj_open > 0", [sorted(syms)]).df()
    if df.duplicated(["date", "sym_id"]).any():
        raise ValueError("eq_daily has more than one bar for a stock on one day")
    idx, cols = pd.DatetimeIndex(cal), sorted(syms)
    df["date"] = pd.to_datetime(df.date)
    m = [df.pivot(index="date", columns="sym_id", values=k).reindex(index=idx, columns=cols).to_numpy(float) for k in "olc"]
    n = con.execute("SELECT date, open, close FROM idx_daily WHERE index_key = 'nifty 50'").df()
    n = n.assign(date=pd.to_datetime(n.date)).set_index("date").reindex(idx)
    return Prices(idx, cols, *m, n.open, n.close)


def universe(con, top_n=500):
    """The stocks tradable on each past day: the top `top_n` by 60-session turnover THAT day, price Rs 20 or more."""
    u = con.execute("SELECT date, sym_id FROM liquidity_universe WHERE liq_rank <= ? AND close >= 20", [top_n]).df()
    return u.assign(date=pd.to_datetime(u.date))


def forward(px, sig, hold, stop=None, slip=0.001, limit=None):
    """sig: DataFrame with date, sym_id (and atr_abs for an ATR stop). stop: None | "atr" | a fraction below the buy.
    limit: None or an array of limit prices. -> sig's rows with the outcome; status is
    done | open (hold not finished) | no_bar | missed (limit never reached)."""
    T = len(px.dates)
    t = sig.date.map(px.di).to_numpy(int)
    s = sig.sym_id.map(px.si).to_numpy(int)
    e, x = t + 1, t + hold
    st = np.full(len(sig), "done", dtype=object)
    late = x >= T
    st[late] = "open"
    ei, xi = np.minimum(e, T - 1), np.minimum(x, T - 1)
    o = px.o[ei, s]
    st[~late & ~np.isfinite(o)] = "no_bar"
    if limit is None:
        entry = o * (1 + slip)
    else:
        limit = np.asarray(limit, float)
        st[(st == "done") & ~(px.l[ei, s] <= limit)] = "missed"
        entry = np.minimum(o, limit)          # a resting limit order never pays more than its limit
    dist = (np.full(len(sig), np.nan) if stop is None else
            sig.atr_abs.to_numpy(float) * STOP_ATR if stop == "atr" else entry * float(stop))
    lvl = entry - dist
    out, out_i = np.full(len(sig), np.nan), np.full(len(sig), -1)
    for k in range(hold):
        i = np.minimum(e + k, T - 1)
        hit = (out_i < 0) & (px.l[i, s] <= lvl)
        fill = lvl if k == 0 else np.minimum(px.o[i, s], lvl)
        out[hit], out_i[hit] = fill[hit], i[hit]
    stopped = out_i >= 0
    rest = ~stopped
    has = rest & np.isfinite(px.c[xi, s])
    out[has], out_i[has] = px.c[xi, s][has], xi[has]
    j = px.nxt[xi, s]
    later = rest & ~has & (j < T)
    jj = np.minimum(j, T - 1)
    out[later], out_i[later] = px.o[jj, s][later], jj[later]
    gone = rest & ~has & (j >= T)
    out[gone], out_i[gone] = px.last[T - 1, s][gone], T - 1
    exit_px = out * (1 - slip)
    ok = st == "done"
    net = np.where(ok, exit_px / entry - 1 - charges.cnc_round_trip(NOTIONAL, 0), np.nan)
    nifty = np.where(ok, px.nc[np.maximum(out_i, 0)] / px.no[ei] - 1, np.nan)
    return sig.assign(status=st, t=t, s=s, entry=entry, exit=exit_px, exit_t=out_i, stopped=stopped & ok, gone=gone & ok,
                      net=net, nifty=nifty)


def missed_report(px, sig, hold, stop, slip, limit):
    """What a limit entry skipped, and what those trades would have made bought at the open instead."""
    r = forward(px, sig, hold, stop, slip, limit)
    miss = (r.status == "missed").to_numpy()
    alt = forward(px, sig[miss], hold, stop, slip)
    return {"signals": len(sig), "filled": int((r.status == "done").sum()), "missed": int(miss.sum()),
            "filled_net_pct": _pct(r.net.mean()), "missed_would_have_pct": _pct(alt.net.mean())}


def book(px, trades, capital=CAPITAL, slots=SLOTS):
    """Walk the finished trades through one account in date order; `priority` (high first) decides who gets a free slot.
    -> (trades taken with qty and pnl, daily equity). Sizes use the fixed starting capital, so results do not compound."""
    tr = trades[trades.status == "done"].sort_values(["t", "priority", "sym_id"], ascending=[True, False, True])
    taken, live, cash = [], [], float(capital)
    pnl_day = np.zeros(len(px.dates))
    for r in tr.itertuples():
        for p in [p for p in live if p[0] <= r.t]:           # sold by tonight: slot and money are free for the next open
            live.remove(p)
            cash += p[2]
        if len(live) >= slots or any(p[1] == r.sym_id for p in live) or not r.atr_abs > 0:
            continue
        qty = int(min(RISK * capital / (STOP_ATR * r.atr_abs), MAX_STOCK / r.entry, cash / r.entry))
        if qty <= 0:
            continue
        cost = qty * r.entry
        back = qty * r.exit - charges.cnc_round_trip(cost, 0) * cost
        cash -= cost
        live.append((r.exit_t, r.sym_id, back))
        path = np.append(qty * px.last[r.t + 1:r.exit_t, r.s], back)       # closes while held, then the money back
        pnl_day[r.t + 1:r.exit_t + 1] += np.diff(np.append(cost, path))
        taken.append((r.Index, qty, back - cost))
    k = pd.DataFrame(taken, columns=["i", "qty", "pnl"]).set_index("i")
    return trades.loc[k.index].assign(qty=k.qty, pnl=k.pnl), pd.Series(capital + np.cumsum(pnl_day), index=px.dates)


def random_control(pool, trades, n_iter=300, seed=7):
    """Mean net of the same number of random top-500 stocks on the same days, n_iter times."""
    rng, tot, n = np.random.default_rng(seed), np.zeros(n_iter), 0
    for d, c in trades.groupby("date").size().items():
        a = pool.get(d)
        if a is None:
            continue
        tot += a[rng.integers(0, len(a), (n_iter, c))].sum(axis=1)
        n += c
    return tot / max(n, 1)


def pool_by_day(px, uni, hold, stop, slip):
    r = forward(px, uni, hold, stop, slip)
    r = r[r.net.notna()]
    return {d: g.to_numpy() for d, g in r.groupby("date").net}


def _pct(v):
    return None if v is None or not np.isfinite(v) else round(float(v) * 100, 3)


def tstat(s):
    s = pd.Series(s).dropna()
    return float(s.mean() / (s.std(ddof=1) / math.sqrt(len(s)))) if len(s) > 2 and s.std(ddof=1) > 0 else 0.0


def losing_streak(x):
    best = cur = 0
    for v in x:
        cur = cur + 1 if v <= 0 else 0
        best = max(best, cur)
    return best


def measure(tr, pool, n_trials):
    """Per-trade numbers. t and the deflated Sharpe count each signal day once (the mean of that day's trades)."""
    from research.step4_tests import dsr
    d = tr[tr.status == "done"].sort_values(["date", "sym_id"])
    if d.empty:
        return {"trades": 0}
    day = d.groupby("date").net.mean()
    win, loss = d.net[d.net > 0], d.net[d.net <= 0]
    null = random_control(pool, d)
    yrs = d.groupby(d.date.dt.year).net.mean()
    best = d.net.sort_values(ascending=False)
    return {"trades": len(d), "signal_days": len(day), "win_pct": round(float((d.net > 0).mean()) * 100, 1),
            "avg_win_pct": _pct(win.mean()), "avg_loss_pct": _pct(loss.mean()), "net_pct": _pct(d.net.mean()),
            "sd_pct": _pct(d.net.std(ddof=1)) if len(d) > 1 else None,
            "profit_factor": round(float(win.sum() / -loss.sum()), 2) if loss.sum() < 0 else None,
            "nifty_pct": _pct(d.nifty.mean()), "random_pct": _pct(null.mean()),
            "random_p": round(float((null >= d.net.mean()).mean()), 3), "t": round(tstat(day), 2), "dsr": round(dsr(day, n_trials), 3),
            "losing_streak": losing_streak(d.net), "years_up": int((yrs > 0).sum()), "years": len(yrs),
            "day_net_pct": _pct(day.mean()), "day_sd_pct": _pct(day.std(ddof=1)) if len(day) > 1 else None,
            "without_best5_pct": _pct(best.iloc[max(1, len(best) // 20):].mean()), "worst_pct": _pct(d.net.min()),
            "stopped_pct": round(float(d.stopped.mean()) * 100, 1), "gone": int(d.gone.sum())}


def on_capital(px, trades, start, end):
    """The Rs 10 lakh account over [start, end], against NIFTY held over the same dates."""
    tk, eq = book(px, trades[(trades.date >= start) & (trades.date <= end)])
    eq = eq[(eq.index >= start) & (eq.index <= end)]
    n = pd.Series(px.nc, index=px.dates).reindex(eq.index)
    return {"trades": len(tk), "return_pct": _pct(eq.iloc[-1] / CAPITAL - 1), "pnl_rs": round(float(tk.pnl.sum())),
            "max_drawdown_pct": _pct((eq / eq.cummax().clip(lower=CAPITAL) - 1).min()), "nifty_return_pct": _pct(n.iloc[-1] / n.iloc[0] - 1),
            "nifty_max_drawdown_pct": _pct((n / n.cummax() - 1).min())}
