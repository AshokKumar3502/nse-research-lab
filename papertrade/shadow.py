"""Shadow record of the two Step 4 SHADOW ideas (research/step4_results.md): NO Telegram, NOT in the paper book.

  A  results_jump  lab/ideas/results_jump.json exactly (results-day jump, hold 20 sessions, no stop)
  E  promoter_buy  promoters / promoter group buying their own shares in the open market, >= Rs 1 crore summed
                   per stock per NSE broadcast day (SEBI PIT), lab universe, hold 20 sessions, no stop

Each evening `run` writes that session's matches -> data/picks/shadow-YYYY-MM-DD.json (cloud persist() keeps them).
`report` settles every recorded pick on adjusted daily prices exactly like the backtest: buy at the next session's
open, sell at the close of the 20th session, CNC charges + 0.1% slippage a side.
Run: python -m papertrade.shadow [report]
"""
import glob
import json
import os
import sys

import pandas as pd

from lab import backtest, paper as lab_paper, spec as lab_spec
from swing import charges, labels as swing_labels
from warehouse import config

PICKS = os.path.join(config.DATA, "picks")
HOLD = 20
MIN_CR = 1.0
PIT_URL = "https://www.nseindia.com/api/corporates-pit?index=equities&from_date=%s&to_date=%s"


def promoter_buys(rows):
    """SEBI PIT rows -> DataFrame (bdate, sym_id, cr): promoter open-market equity BUYS summed per symbol per broadcast day."""
    out = []
    for r in rows:
        if (r.get("personCategory") in ("Promoters", "Promoter Group") and r.get("acqMode") == "Market Purchase"
                and r.get("tdpTransactionType") == "Buy" and r.get("secType") == "Equity Shares"):
            try:
                out.append((pd.to_datetime(r["date"], format="%d-%b-%Y %H:%M").normalize(), r["symbol"], float(r["secVal"] or 0)))
            except (KeyError, ValueError, TypeError):
                continue
    df = pd.DataFrame(out, columns=["bdate", "sym_id", "val"])
    return df.groupby(["bdate", "sym_id"], as_index=False).val.sum().assign(cr=lambda d: d.val / 1e7).drop(columns="val")


def _pit(last, prev):
    """Broadcasts after the previous session up to tonight's session date (entry is tomorrow's open)."""
    from warehouse.loaders.results import Session
    rows = Session(1.2).json(PIT_URL % (prev.strftime("%d-%m-%Y"), last.strftime("%d-%m-%Y"))).get("data") or []
    ev = promoter_buys(rows)
    ev = ev[(ev.bdate > pd.Timestamp(prev)) & (ev.bdate <= pd.Timestamp(last)) & (ev.cr >= MIN_CR)]
    return ev.groupby("sym_id").cr.sum(), len(rows)


def run(con, log=print):
    last, day = lab_paper.today_rows(con)
    prev = con.execute("SELECT max(date) FROM calendar WHERE date < ?", [last]).fetchone()[0]
    sp = next(s for s in lab_spec.load_ideas()[0] if s["id"] == "results_jump")
    a = backtest.select(day, sp)
    picks = [{"idea": "A", "symbol": r.sym_id, "ref_close": round(float(r.adj_close), 2),
              "result_ret": round(float(r.result_ret), 4)} for r in a.itertuples()]
    try:
        cr, n_rows = _pit(last, prev)
        uni = set(day.sym_id)
        picks += [{"idea": "E", "symbol": s, "ref_close": round(float(day.loc[day.sym_id == s, "adj_close"].iloc[0]), 2),
                   "buy_cr": round(float(v), 2)} for s, v in cr.items() if s in uni]
        pit = "%d PIT rows" % n_rows
    except Exception as e:     # noqa: BLE001  the feed being down must not stop the evening job
        pit = "PIT feed error %s" % type(e).__name__
    doc = {"session": str(last), "hold_sessions": HOLD, "alerts": False, "pit": pit, "picks": picks}
    os.makedirs(PICKS, exist_ok=True)
    p = os.path.join(PICKS, "shadow-%s.json" % last)
    with open(p + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(p + ".tmp", p)
    log("shadow (no alerts): A %d, E %d pick(s) on %s (%s)" % (
        sum(x["idea"] == "A" for x in picks), sum(x["idea"] == "E" for x in picks), last, pit))
    return doc


def report(con, log=print):
    rows = []
    for f in sorted(glob.glob(os.path.join(PICKS, "shadow-*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        rows += [dict(x, date=pd.Timestamp(d["session"])) for x in d["picks"]]
    if not rows:
        log("shadow: nothing recorded yet")
        return pd.DataFrame()
    t = pd.DataFrame(rows).rename(columns={"symbol": "sym_id"}).assign(atr_pct=0.0, adj_close=lambda x: x.ref_close)
    lab = swing_labels.build(con, t.drop_duplicates(["date", "sym_id"]))
    lab["date"] = pd.to_datetime(lab.date)
    t = t.merge(lab[["date", "sym_id", "fwd_%d" % HOLD]], on=["date", "sym_id"], how="left")
    t["net"] = t["fwd_%d" % HOLD] - charges.cnc_round_trip()
    for idea, g in t.groupby("idea"):
        done = g.net.dropna()
        log("shadow %s: %d picks, %d settled, mean net %s" % (idea, len(g), len(done),
                                                              "%+.2f%%" % (done.mean() * 100) if len(done) else "-"))
    return t


if __name__ == "__main__":
    from warehouse import db
    c = db.connect(read_only=True)
    report(c) if sys.argv[1:] == ["report"] else run(c)
