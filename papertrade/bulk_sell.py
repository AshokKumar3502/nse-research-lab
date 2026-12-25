"""Paper tracker for the BULK-SELL contrarian lead (user's choice, 20 Dec 2026). UNPROVEN, paper only, no alerts.
Backtest 2018-26 on F&O stocks: 5-day +0.95% a trade vs the F&O average, t 2.2, but driven by distressed-stock bounces.
A violet Telegram card goes out for each new signal (user's choice, 20 Dec 2026).
Rule: an F&O stock whose net bulk-deal selling that day (clients who bought AND sold it that day dropped) is >= Rs 5 cr;
buy the next session's open, sell at the close of the 5th session, Rs 50,000, 0.25% round trip.
Stop-loss 10% below the buy (user's choice, 20 Dec 2026): a day's low touching it sells at the stop; an open below it sells
at that open. Backtest 2018-26: +1.12% a trade vs F&O average (t 1.8, no stop +1.34%), worst trade -10.2% (no stop -25.4%).
Benchmark: the average F&O stock (members on the deal day) over the same open -> close window.
Each evening: read NSE's bulk.csv (latest day), add new signals to data/picks/bulksell.json, settle every signal from eq_daily."""
import csv, datetime, io, json, os

from lab import scoreboard
from warehouse import config, net

PATH = os.path.join(config.DATA, "picks", "bulksell.json")
HOLD, MIN_CR, COST, STAKE, CR, STOP = 5, 5.0, 0.0025, 50000, 1e7, 0.10


def parse(text):
    """bulk.csv -> [(day, symbol, client, +1 buy / -1 sell, value in Rs)]."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        try:
            day = datetime.datetime.strptime(r["Date"], "%d-%b-%Y").date().isoformat()
            q, p = float(r["Quantity Traded"].replace(",", "")), float(r["Trade Price / Wght. Avg. Price"].replace(",", ""))
        except (KeyError, ValueError):
            continue
        out.append((day, r["Symbol"], r["Client Name"].upper(), 1 if r["Buy/Sell"].upper().startswith("B") else -1, q * p))
    return out


def signals(rows, fo):
    """F&O stocks with net bulk selling >= MIN_CR crore, flippers (same client both sides) dropped."""
    sides = {}
    for d, s, c, g, _ in rows:
        sides.setdefault((d, s, c), set()).add(g)
    net_ = {}
    for d, s, c, g, v in rows:
        if len(sides[(d, s, c)]) == 1:
            net_[(d, s)] = net_.get((d, s), 0.0) + g * v
    return [{"day": d, "symbol": s, "sold_cr": round(-v / CR, 1)} for (d, s), v in sorted(net_.items())
            if s in fo and v <= -MIN_CR * CR]


def stop_exit(bars, entry):
    """bars = [(open, low, close)] from the entry day. (day number, exit price) if the stop hit, else None.
    Daily bars can't order the entry day's low after the open: assume it came after (the backtest did the same)."""
    lvl = entry * (1 - STOP)
    for k, (o, lo, _) in enumerate(bars):
        if k and o <= lvl:
            return k + 1, o
        if lo <= lvl:
            return k + 1, lvl
    return None


def settle(con, sig):
    """Fill entry / exit / result from eq_daily; open trades are marked at the last close."""
    sess = [r[0] for r in con.execute("SELECT DISTINCT date FROM eq_daily WHERE date > ? ORDER BY date LIMIT ?",
                                      [sig["day"], HOLD]).fetchall()]
    if not sess:
        return dict(sig, status="pending")
    bars = con.execute("SELECT date, adj_open, adj_low, adj_close FROM eq_daily WHERE series = 'EQ' AND symbol = ? AND date >= ? "
                       "AND date <= ? ORDER BY date", [sig["symbol"], sess[0], sess[-1]]).fetchall()
    if not bars or bars[0][0] != sess[0] or not bars[0][1]:
        return dict(sig, status="no price")
    o = bars[0][1]
    hit = stop_exit([b[1:] for b in bars], o)
    done = hit is not None or len(sess) == HOLD
    n, c = hit if hit else (len(bars), bars[-1][3])
    end = str(bars[n - 1][0])
    bench = con.execute("""
        SELECT avg(b.adj_close / a.adj_open - 1) FROM eq_daily a JOIN eq_daily b ON b.sym_id = a.sym_id AND b.date = ?
        WHERE a.date = ? AND a.series = 'EQ' AND b.series = 'EQ' AND a.adj_open > 0 AND a.symbol IN
          (SELECT symbol FROM fo_universe WHERE date = (SELECT max(date) FROM fo_universe WHERE date <= ?))""",
                        [end, sess[0], sig["day"]]).fetchone()[0]
    ret = c / o - 1 - (COST if done else COST / 2)       # open trades: buy-side half of the charges only
    return dict(sig, status="closed" if done else "open", exit_reason="stop-loss" if hit else ("5th close" if done else None),
                entry_date=str(sess[0]), entry=round(o, 2), stop=round(o * (1 - STOP), 2), day_n=n, last_date=end, last=round(c, 2),
                ret=round(ret * 100, 2), excess=None if bench is None else round((ret - bench) * 100, 2), pnl=round(ret * STAKE))


def summary(trades):
    done = [t for t in trades if t.get("status") == "closed"]
    ex = [t["excess"] for t in done if t.get("excess") is not None]
    return {"closed": len(done), "open": sum(t.get("status") == "open" for t in trades),
            "pnl": sum(t["pnl"] for t in done), "won": sum(t["ret"] > 0 for t in done),
            "avg_excess": round(sum(ex) / len(ex), 2) if ex else None,
            "judge": scoreboard.judge([(t["day"], t["ret"]) for t in done], scoreboard.expected("bulksell"), {t["day"] for t in trades if t.get("status") == "open"})}


def alert(con, sig, log=print):
    """Violet card for one new signal (text fallback). True if sent."""
    from optionlab import pick_cards
    from optionlab.telegram_alerts import send, send_photo
    r = con.execute("SELECT adj_close FROM eq_daily WHERE series = 'EQ' AND symbol = ? AND date = ?", [sig["symbol"], sig["day"]]).fetchone()
    t = dict(sig, close=r[0] if r else None)
    text = ("BIG-PLAYER BULK SELL (paper, unproven): %s, Rs %g cr net sold in bulk deals on %s. Paper buy at the next open, "
            "stop-loss 10%% below the buy, else sell at the 5th close. Not investment advice." % (t["symbol"], t["sold_cr"], t["day"]))
    try:
        ok = send_photo(pick_cards.bulk_sell(t), text, pick=True)
    except Exception as e:     # noqa: BLE001 - no Pillow / bad card: plain text instead
        log("bulk sells: card failed (%s), sending text" % str(e)[:60])
        ok = False
    return ok or send(text, pick=True)


def run(con, log=print, text=None, send=True):
    try:
        with open(PATH, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        doc = {"signals": []}
    if text is None:
        try:
            text = net.get(config.ARCH + "content/equities/bulk.csv").decode("utf-8", "replace")
        except Exception as e:     # noqa: BLE001 - NSE late or down: settle what we have
            log("bulk sells: bulk.csv not read (%s)" % str(e)[:80])
            text = ""
    rows = parse(text)
    days = sorted({r[0] for r in rows})
    fo = {r[0] for r in con.execute("SELECT symbol FROM fo_universe WHERE date = (SELECT max(date) FROM fo_universe WHERE date <= ?)",
                                    [days[-1] if days else datetime.date.today().isoformat()]).fetchall()}
    have = {(s["day"], s["symbol"]) for s in doc["signals"]}
    new = [s for s in signals(rows, fo) if (s["day"], s["symbol"]) not in have]
    doc["signals"] += new
    fresh = (datetime.date.today() - datetime.timedelta(days=4)).isoformat()      # never card an old list
    for sg in doc["signals"]:
        if send and not sg.get("sent") and sg["day"] >= fresh:
            sg["sent"] = bool(alert(con, sg, log))
    trades = [settle(con, s) for s in doc["signals"]]
    doc.update(trades=trades, summary=summary(trades), deal_day=days[-1] if days else doc.get("deal_day"),
               rule="F&O stock, net bulk sell >= Rs %g cr; buy next open, stop -%d%%, else sell %dth close; Rs 50k; 0.25%% charges" % (MIN_CR, STOP * 100, HOLD))
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, default=str)
    log("bulk sells: %d deal rows for %s, %d new F&O signal(s), %d tracked" % (len(rows), doc["deal_day"], len(new), len(trades)))
    return doc


def _selftest():
    t = ("Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price,Remarks\n"
         "18-DEC-2026,AAA,A,X FUND,SELL,1000000,600.00,-\n"          # Rs 60 cr sold -> signal
         "18-DEC-2026,AAA,A,Y LLP,BUY,100000,600.00,-\n"             # Rs 6 cr bought -> net -54 cr
         "18-DEC-2026,BBB,B,FLIP,SELL,1000000,600.00,-\n18-DEC-2026,BBB,B,FLIP,BUY,1000000,600.00,-\n"   # flipper dropped
         "18-DEC-2026,CCC,C,Z,SELL,1000000,600.00,-\n")               # not F&O
    s = signals(parse(t), {"AAA", "BBB"})
    assert stop_exit([(100, 95, 97), (96, 89, 92)], 100) == (2, 90.0)       # low touches the stop
    assert stop_exit([(100, 95, 97), (85, 80, 82)], 100) == (2, 85)         # gap below: the open
    assert stop_exit([(100, 95, 97), (98, 92, 99)], 100) is None
    assert s == [{"day": "2026-12-18", "symbol": "AAA", "sold_cr": 54.0}], s


_selftest()
