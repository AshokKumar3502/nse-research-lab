"""Step 6 risk desk (paper only): sizes each trade and checks every limit in research/risk_limits.json.

decide() takes one candidate trade and the desk's open book and returns PASS / RESIZE / BLOCK with every check.
replay() walks the paper book (docs/paper.json) in entry order through the desk on Rs 10 lakh and reports what
it would have taken, resized or blocked. apply() puts the limits on the live paper book (papertrade/book.py).

Rules (from the user's Step 6 brief):
  risk a trade   0.5% of capital, 0.25% while the strategy is unproven (every strategy today); x0.5 at 5% drawdown
  risk           shares: (entry - stop) x qty + charges.  options: premium to the premium stop, or the WHOLE premium
                 when the stop is on the index (the option's price at that stop is not known in advance)
  no stop        size on the pick's suggested stop when the book does not enforce one (user's choice, 22 Dec 2026:
                 the real loss can be larger, the trade is still held to its planned exit); no stop at all -> BLOCK
  F&O lot        whole lots only; BLOCK if one lot risks more than the budget (never round down)
  position cap   one share position at most 20% of capital (Rs 2 lakh), so a tight stop cannot make it huge
  open risk      all open positions together at most 4%; a new trade is cut to fit
  sector         at most 3 open positions per sector; a correlated cluster counts as one
  correlation    60-session return correlation > 0.7 with an open position = same position: their risks share ONE
                 trade budget. Index options (NIFTY, SENSEX, BANKNIFTY ...) are one cluster.
  drawdown       measured on open + closed trades; stop new trades at 10% below the equity peak. To start again, the
                 user sets "peak_from" (a date) in risk_limits.json: the peak is then measured from that day
  pause          a strategy whose last 20 closed trades average below the 5th percentile of its backtest's rolling
                 20-trade means is paused (shown, not enforced on the live alerts)
Run: .venv/Scripts/python -m research.risk_desk
"""
import json
import math
import os

import numpy as np
import pandas as pd

from warehouse import config, db

HERE = os.path.dirname(__file__)
SHARES = ("swing", "intraday", "momentum", "oneaday")
OPTIONS = ("option", "optbuy")


def limits(path=os.path.join(HERE, "risk_limits.json")):
    return json.load(open(path, encoding="utf-8"))


def multiplier(peak, equity, L):
    dd = 1 - equity / peak if peak > 0 else 0.0
    return (0.0 if dd >= L["dd_stop"] else 0.5 if dd >= L["dd_halve"] else 1.0), dd


def unit_risk(c):
    """Rupees lost per unit at the stop (charges added per unit for shares). None = no stop."""
    if c["kind"] in OPTIONS:
        sl = c.get("sl_price")
        return float(c["entry"] - sl) if sl else float(c["entry"])
    sl = c.get("sl") if c.get("sl") is not None else c.get("plan_stop")
    if sl is None:
        return None
    per_unit_cost = (c.get("charges") or 0) / max(1, c.get("qty") or 1)
    return abs(float(c["entry"]) - float(sl)) + per_unit_cost


def decide(c, book, L, mult, corr=lambda a, b, d: 0.0, sector=lambda s: None):
    """c: candidate (paper.json trade shape). book: list of open desk positions (dicts with symbol, kind, risk,
    notional, sector, cluster). -> dict(action, qty, risk, checks)."""
    checks = []
    proven = c["kind"] in L["proven"]
    budget = L["capital"] * (L["risk_per_trade_proven"] if proven else L["risk_per_trade_unproven"]) * mult
    if mult == 0:
        return dict(action="BLOCK", qty=0, risk=0.0, checks=["drawdown >= %.0f%%: no new trades" % (100 * L["dd_stop"])])
    u = unit_risk(c)
    if u is None or u <= 0:
        return dict(action="BLOCK", qty=0, risk=0.0, checks=["no stop: cannot size"])
    is_opt = c["kind"] in OPTIONS
    if not is_opt and c.get("sl") is None:
        checks.append("sized on the pick's suggested stop %s (not enforced by the book)" % c["plan_stop"])
    lot = int(c["qty"]) if is_opt else 1               # the paper book trades one lot of an option
    cluster = "INDEX-OPTIONS" if is_opt else c["symbol"]
    sec = "Index options" if is_opt else (sector(c["symbol"]) or c.get("industry") or "?")
    for p in book:                                      # correlated with an open share position -> same cluster
        if not is_opt and p["kind"] in SHARES and corr(c["symbol"], p["symbol"], c["entry_date"]) > L["corr_limit"]:
            cluster = p["cluster"]
            checks.append("corr > %.1f with open %s: shares its trade budget" % (L["corr_limit"], p["symbol"]))
            break
    room = budget - sum(p["risk"] for p in book if p["cluster"] == cluster)
    room = min(room, L["capital"] * L["max_open_risk"] - sum(p["risk"] for p in book))
    clusters_in_sector = {p["cluster"] for p in book if p["sector"] == sec}
    if cluster not in clusters_in_sector and len(clusters_in_sector) >= L["max_per_sector"]:
        return dict(action="BLOCK", qty=0, risk=0.0, checks=checks + ["sector %s already has %d positions" % (sec, len(clusters_in_sector))])
    if is_opt:
        if u * lot > budget:
            return dict(action="BLOCK", qty=0, risk=0.0, checks=checks + [
                "one lot risks Rs %s > budget Rs %s" % (format(round(u * lot), ","), format(round(budget), ","))])
        qty = int(max(0, room) // (u * lot)) * lot
    else:
        cash = L["capital"] - sum(p["notional"] for p in book)
        cap = min(max(0, cash), L.get("max_position", 1.0) * L["capital"])
        qty = int(min(max(0, room) // u, cap // float(c["entry"])))
    if qty <= 0:
        return dict(action="BLOCK", qty=0, risk=0.0, checks=checks + ["no room: open risk / cluster budget / cash used up"])
    checks.append("risk Rs %s (%.2f%% of capital), budget Rs %s" % (format(round(qty * u), ","), 100 * qty * u / L["capital"],
                                                                   format(round(budget), ",")))
    return dict(action="PASS" if qty == c["qty"] else "RESIZE", qty=qty, risk=qty * u, checks=checks,
                cluster=cluster, sector=sec)


# ---------------------------------------------------------------- pause bands from the backtests
def bands(L):
    """strategy kind -> 5th percentile of rolling 20-trade mean net return in its backtest."""
    w, out = L["pause_window"], {}
    from intraday import charges as mis
    from swing import charges as cnc
    p = os.path.join(config.DATA, "research", "step4_oos_control.parquet")
    if os.path.exists(p):
        o = pd.read_parquet(p)
        d = sorted(o.date.unique())[::10]
        top = o[o.date.isin(d)].sort_values(["date", "pred"], ascending=[True, False]).groupby("date").head(10)
        out["swing"] = float((top.fwd_stop_10 - cnc.cnc_round_trip()).rolling(w).mean().quantile(0.05))
    p = os.path.join(config.DATA, "models", "intraday", "oos-0930.parquet")
    if os.path.exists(p):
        o = pd.read_parquet(p).sort_values(["date", "pred"], ascending=[True, False])
        top = o.groupby("date").head(5)
        out["intraday"] = float((top.ret_long_stop - mis.round_trip()).rolling(w).mean().quantile(0.05))
    return out


def paused(closed, L, band):
    """closed: list of net returns (fraction of notional) in exit order."""
    w = L["pause_window"]
    return band is not None and len(closed) >= w and float(np.mean(closed[-w:])) < band


# ---------------------------------------------------------------- replay of the paper book
def _returns(con):
    r = con.execute("SELECT date, sym_id, adj_close FROM eq_daily WHERE date >= '2026-01-01'").df()
    r["date"] = pd.to_datetime(r.date)
    return r.pivot_table(index="date", columns="sym_id", values="adj_close").pct_change(fill_method=None)


def corr_fn(con, L):
    """corr(a, b, day): return correlation over the corr_window sessions before `day` (0.0 when there is too little data)."""
    ret = _returns(con)

    def corr(a, b, day):
        if a == b:
            return 1.0
        if a not in ret or b not in ret:
            return 0.0
        x = ret.loc[ret.index < pd.Timestamp(day), [a, b]].tail(L["corr_window"]).dropna()
        return float(x[a].corr(x[b])) if len(x) >= 20 else 0.0
    return corr


def pnl_at(t, day):
    """A trade's P&L in Rs at the close of `day` (YYYY-MM-DD): net once sold, marked to the close while open."""
    if t["status"] == "closed" and t["exit_date"] <= day:
        return t["net"]
    return next((m["total_pnl"] for m in reversed(t["marks"]) if m["date"] <= day), 0.0)


# ---------------------------------------------------------------- the live paper book
FROM = "2026-12-23"            # trades entered from this day on are sized by the desk (user's choice, 22 Dec 2026)
LATER = ("option",)            # one-lot option alerts are not sized here: they stay as the alerts show them


def _held(trades, day, secs):
    """Desk positions held at the entry time of `day`. No stop (momentum) = the whole amount counts as risk."""
    out = []
    for t in trades:
        if t["status"] not in ("open", "closed") or not t["qty"] or t["entry_date"] > day or t["kind"] in LATER:
            continue
        if (t["exit_date"] and t["exit_date"] < day) or (t.get("expiry") and t["expiry"] < day):
            continue
        n = float(t["entry"]) * t["qty"]
        u = unit_risk(t)
        opt = t["kind"] in OPTIONS
        out.append(dict(symbol=t["symbol"], kind=t["kind"], risk=n if u is None else max(0.0, u * t["qty"]), notional=n,
                        sector="Index options" if opt else (secs.get(t["symbol"]) or t.get("industry") or "?"),
                        cluster="INDEX-OPTIONS" if opt else (t.get("desk") or {}).get("cluster") or t["symbol"]))
    return out


def book_state(trades, day, L):
    """(size multiplier, drawdown) from every close before `day`, open trades included."""
    from papertrade.book import daily
    start = L.get("peak_from") or ""
    eq = [(r["date"], L["capital"] + r["cumulative"]) for r in daily(trades) if r["date"] < day]
    seen = [e for d, e in eq if d >= start]
    if not seen:
        return 1.0, 0.0
    return multiplier(max(seen + ([] if start else [L["capital"]])), seen[-1], L)


def _resize(t, qty, why, cluster=None):
    """Put the desk's quantity on a paper trade. The Rs 50,000 version stays in t["paper"], so the picks can still be judged."""
    from papertrade.book import _fee
    t["desk"] = {"qty": qty, "why": why, "cluster": cluster}
    if qty == t["qty"]:
        return
    keys = ("status", "qty", "exit_date", "exit", "exit_reason", "gross", "charges", "net", "marks")
    t["paper"] = {k: t[k] for k in keys}
    if qty == 0:
        t.update(status="skipped", qty=0, exit_date=None, exit=None, exit_reason="Not taken: " + why, gross=0.0,
                 charges=0.0, net=0.0, marks=[])
        return
    f = qty / t["qty"]
    fee = _fee("intraday" if t["kind"] == "intraday" else "swing", t["entry"] * qty)
    t.update(qty=qty, gross=round(t["gross"] * f, 2),
             charges=fee if t["status"] == "closed" else 0.0 if t["kind"] == "intraday" else round(fee / 2, 2),
             marks=[dict(m, day_pnl=round(m["day_pnl"] * f, 2), total_pnl=round(m["total_pnl"] * f, 2)) for m in t["marks"]])
    t["net"] = round(t["gross"] - t["charges"], 2)


def apply(trades, con, prev, L=None, start=FROM):
    """Size or skip every trade entered from `start` on, in entry order (each day the stock of the day first). A decision is
    made once and kept: prev = the last published trades by id. Older trades keep their size and count in every limit."""
    new = [t for t in trades if t["kind"] not in LATER and t.get("entry") and t["entry_date"] >= start]
    todo = []
    for t in new:
        d = (prev.get(t["id"]) or {}).get("desk")
        if d:
            _resize(t, d["qty"], d["why"], d.get("cluster"))
        else:
            todo.append(t)
    if not todo:
        return trades
    L = L or limits()
    corr, secs = corr_fn(con, L), dict(con.execute("SELECT symbol, industry FROM industries").fetchall())
    waiting = {t["id"] for t in todo}
    for t in sorted(todo, key=lambda t: (t["entry_at"], t.get("top3") != 1, t.get("rank") or 0)):
        rest = [x for x in trades if x["id"] not in waiting]
        mult, dd = book_state(rest, t["entry_date"], L)
        d = decide(t, _held(rest, t["entry_date"], secs), L, mult, corr, secs.get)
        why = "account %.1f%% below its peak (limit %.0f%%)" % (100 * dd, 100 * L["dd_stop"]) if mult == 0 else d["checks"][-1]
        _resize(t, d["qty"], why, d.get("cluster"))
        waiting.discard(t["id"])
    return trades


PLAN_FILES = {"swing": "swing", "momentum": "mom", "oneaday": "oneaday"}


def plan_stops():
    """(kind, signal_date, symbol) -> the stop the pick file suggested."""
    import glob
    out = {}
    for kind, pre in PLAN_FILES.items():
        for f in glob.glob(os.path.join(config.ROOT, "state", "picks", "%s-20*.json" % pre)):
            d = json.load(open(f, encoding="utf-8"))
            for p in d.get("picks") or []:
                if p.get("stop") is not None:
                    out[(kind, d.get("session") or os.path.basename(f)[len(pre) + 1:-5], p["symbol"])] = float(p["stop"])
    return out


def replay(log=print):
    L = limits()
    con = db.connect(read_only=True)
    corr, secs = corr_fn(con, L), dict(con.execute("SELECT symbol, industry FROM industries").fetchall())

    band = bands(L)
    tr = [t for t in json.load(open(os.path.join(config.ROOT, "docs", "paper.json"), encoding="utf-8"))["trades"]
          if t.get("entry") and t.get("entry_at")]
    ps = plan_stops()
    for t in tr:
        t["plan_stop"] = ps.get((t["kind"], t.get("signal_date"), t["symbol"]))
    tr.sort(key=lambda t: t["entry_at"])
    book, rows, equity, peak, closed = [], [], float(L["capital"]), float(L["capital"]), {}
    pend = []                                            # (exit_key, net_rs, kind, ret, position)
    days, taken, worst = sorted({m["date"] for t in tr for m in t["marks"]}), [], 0.0

    def settle(before):                                  # equity at each close before this day, open trades included
        nonlocal equity, peak, worst
        while days and days[0] < before:
            x = days.pop(0)
            equity = L["capital"] + sum(s * pnl_at(k, x) for k, s in taken)
            peak = max(peak, equity)
            worst = max(worst, 1 - equity / peak)
    for t in tr:
        key = t["entry_at"]
        for x in sorted([p for p in pend if p[0] <= key], key=lambda p: p[0]):     # settle exits before this entry
            closed.setdefault(x[2], []).append(x[3])
            book.remove(x[4])
            pend.remove(x)
        settle(t["entry_date"])
        mult, dd = multiplier(peak, equity, L)
        if paused(closed.get(t["kind"], []), L, band.get(t["kind"])):
            d = dict(action="BLOCK", qty=0, risk=0.0, checks=["strategy paused: last 20 trades below its backtest band"])
        else:
            d = decide(t, book, L, mult, corr, secs.get)
        scale = d["qty"] / t["qty"] if t["qty"] else 0
        net = (t.get("net") or 0) * scale
        rows.append(dict(id=t["id"], kind=t["kind"], symbol=t["symbol"], entry_at=key, status=t["status"],
                         book_qty=t["qty"], desk_qty=d["qty"], action=d["action"], why="; ".join(d["checks"]),
                         book_net=t.get("net") or 0, desk_net=net, risk=d["risk"], dd=round(100 * dd, 2)))
        if d["qty"] > 0:
            pos = dict(symbol=t["symbol"], kind=t["kind"], risk=d["risk"], notional=d["qty"] * float(t["entry"]),
                       sector=d["sector"], cluster=d["cluster"])
            book.append(pos)
            taken.append((t, scale))
            if t["status"] == "closed":
                ex = "%s %s" % (t["exit_date"], t.get("exit_time") or "15:30")
                pend.append((ex, net, t["kind"], (t.get("net") or 0) / (t["entry"] * t["qty"]), pos))
    settle("9999")
    df = pd.DataFrame(rows)
    open_risk = sum(p["risk"] for p in book)
    state = dict(equity=round(equity), peak=round(peak), drawdown_pct=round(100 * (1 - equity / peak), 2),
                 worst_drawdown_pct=round(100 * worst, 2),
                 open_positions=len(book), open_risk_rs=round(open_risk), open_risk_pct=round(100 * open_risk / L["capital"], 2),
                 sectors=pd.Series([p["sector"] for p in book]).value_counts().to_dict() if book else {},
                 bands={k: round(100 * v, 3) for k, v in band.items()})
    return df, state


def _selftest():
    L = dict(limits(), capital=1000000, proven=[])
    c = dict(kind="swing", symbol="X", entry=100.0, sl=95.0, qty=500, charges=0.0, entry_date="2026-01-05")
    d = decide(c, [], L, 1.0)
    assert d["qty"] == 500 and d["action"] == "PASS"                       # 2,500 / 5 = 500 shares
    assert decide(c, [], L, 0.5)["qty"] == 250                              # halved at 5% drawdown
    assert decide(c, [], L, 0.0)["action"] == "BLOCK"
    assert decide(dict(c, sl=None), [], L, 1.0)["action"] == "BLOCK"
    assert decide(dict(c, sl=None, plan_stop=95.0), [], L, 1.0)["qty"] == 500          # the pick's suggested stop
    o = dict(kind="option", symbol="NIFTY 25500 CE", entry=124.4, qty=65, entry_date="2026-01-05")
    assert decide(o, [], L, 1.0)["action"] == "BLOCK"                       # 65 x 124.4 = 8,086 > 2,500
    assert decide(dict(o, entry=30.0), [], L, 1.0)["qty"] == 65             # 1,950 fits one lot
    full = [dict(symbol="S%d" % i, kind="swing", risk=10, notional=1, sector="Bank", cluster="S%d" % i) for i in range(3)]
    assert decide(c, full, L, 1.0, sector=lambda s: "Bank")["action"] == "BLOCK"
    same = [dict(symbol="Y", kind="swing", risk=2000.0, notional=1, sector="IT", cluster="Y")]
    assert decide(c, same, L, 1.0, corr=lambda a, b, d: 0.9)["qty"] == 100   # 500 left in the shared budget / 5
    big = [dict(symbol="Z%d" % i, kind="swing", risk=7000.0, notional=1, sector="s%d" % i, cluster="Z%d" % i) for i in range(6)]
    assert decide(c, big, L, 1.0)["action"] == "BLOCK"                       # 42,000 open > the 40,000 cap
    assert decide(dict(c, sl=99.9), [], L, 1.0)["qty"] == 2000                  # 2,500 / 0.1 = 25,000 shares, capped at Rs 2 lakh
    assert paused([-0.01] * 20, L, -0.005) and not paused([-0.01] * 19, L, -0.005)


if __name__ == "__main__":
    _selftest()
    df, st = replay()
    out = os.path.join(config.DATA, "research", "risk_replay.csv")
    df.to_csv(out, index=False)
    print(json.dumps(st, default=str))
    g = df.groupby(["kind", "action"]).agg(n=("id", "size"), book_net=("book_net", "sum"), desk_net=("desk_net", "sum")).round(0)
    print(g.to_string())
    print(df[df.action == "BLOCK"].groupby("kind").why.agg(lambda s: s.str.split(";").str[-1].str.strip()
                                                         .str.replace(r"\d[\d,]*", "#", regex=True).value_counts().to_dict()).to_string())
