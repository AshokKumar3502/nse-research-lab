"""Picture cards for the PICK OF THE DAY Telegram feed (optionlab/pick_alerts.py): one clean card per alert type,
same layout every time, readable on a phone. PNG bytes, about 50 KB, rendered in ~0.1 s (as fast as a text message).

  ready(rows, stamp)          9:16  system OK + the 8 pick stocks' opening prices
  waiting(stamp)              every 15 min 10:00-12:45, no pick yet
  buy(doc)                    the pick's entry
  holding(doc)                passed the 5-minute check
  check_failed(doc)           failed the 5-minute check: position closed
  update(doc)                 open position, every 10 minutes
  result(doc)                 closed: profit / loss
  no_trade(stamp)             13:00 nothing confirmed
  summary(day, rows)         15:20 each level's pick today and its month so far
Never shows the rule. Needs Pillow; the caller falls back to text.
"""
import datetime as dt
import io

from PIL import Image, ImageDraw

from .telegram_cards import font
from .nifty_orb import NIFTY_WARN

W = 1080
BG, PANEL, LINE = (15, 23, 42), (30, 41, 59), (51, 65, 85)
TEXT, MUTED = (241, 245, 249), (148, 163, 184)
GREEN, RED, BLUE, AMBER, GREY, VIOLET = (22, 163, 74), (220, 38, 38), (37, 99, 235), (217, 119, 6), (71, 85, 105), (124, 58, 237)
LGREEN, LRED, LAMBER = (74, 222, 128), (248, 113, 113), (251, 191, 36)
# Card identities (21 Dec 2026): pick of the day = GOLD (BUY green/red, CLOSED win/loss), plain 9:45 = BLUE,
# fake breakout = PINK, swing = TEAL, bulk sell = VIOLET.
GOLD, PINK = (161, 98, 7), (190, 24, 93)
FOOT = "Paper trade · 1 lot · Not investment advice"


def _rs(x, sign=False):
    s = "₹" + format(abs(round(x)), ",")
    return ("+" if x > 0 else "−" if x < 0 else "") + s if sign else s


def _px(x):
    return "₹" + format(x, ",.2f")


def _pct(a, b):
    return (b / a - 1) * 100 if a else 0.0


class _C:
    def __init__(self, colour, label, stamp, h=None, kicker="PICK OF THE DAY"):
        self.im = Image.new("RGB", (W, max(h or 0, 1600)), BG)        # cropped to the content in png()
        self.d = ImageDraw.Draw(self.im)
        self.d.rectangle([0, 0, W, 132], fill=colour)
        self.d.text((52, 22), kicker, font=font(26, True), fill=(255, 255, 255, 200))
        self.d.text((52, 54), label, font=font(56, True), fill=(255, 255, 255))
        tw = self.d.textlength(stamp, font=font(34, True))
        self.d.text((W - 52 - tw, 70), stamp, font=font(34, True), fill=(255, 255, 255))
        self.y = 160

    def title(self, text, sub=None, colour=TEXT):
        self.d.text((52, self.y), text, font=font(58, True), fill=colour)
        self.y += 76
        if sub:
            self.d.text((52, self.y), sub, font=font(30), fill=MUTED)
            self.y += 48
        self.y += 10

    def big(self, label, value, colour):
        self.d.rounded_rectangle([40, self.y, W - 40, self.y + 150], 22, fill=PANEL)
        self.d.text((70, self.y + 20), label, font=font(28), fill=MUTED)
        self.d.text((70, self.y + 56), value, font=font(70, True), fill=colour)
        self.y += 172

    def boxes(self, items, cols=None):
        cols = cols or len(items)
        gap, bw, bh = 18, (W - 80 - 18 * (cols - 1)) // cols, 118
        for i, (k, v, c) in enumerate(items):
            r, q = divmod(i, cols)
            x, y = 40 + q * (bw + gap), self.y + r * (bh + gap)
            self.d.rounded_rectangle([x, y, x + bw, y + bh], 18, fill=PANEL)
            self.d.text((x + 24, y + 16), k, font=font(26), fill=MUTED)
            self.d.text((x + 24, y + 52), v, font=font(44, True), fill=c)
        self.y += ((len(items) + cols - 1) // cols) * (bh + gap) + 6

    def ladder(self, stop, entry, now, target):
        """Stop ---- entry ---- target bar with a marker at the current price."""
        x0, x1, y = 90, W - 90, self.y + 70
        lo, hi = min(stop, now, entry), max(target, now, entry)
        X = lambda v: x0 + (x1 - x0) * ((v - lo) / (hi - lo) if hi > lo else 0.5)
        self.d.rounded_rectangle([40, self.y, W - 40, self.y + 170], 22, fill=PANEL)
        self.d.rounded_rectangle([X(stop), y - 7, X(entry), y + 7], 7, fill=(127, 29, 29))
        self.d.rounded_rectangle([X(entry), y - 7, X(target), y + 7], 7, fill=(20, 83, 45))
        for v, lab, c in ((stop, "Stop", LRED), (entry, "Buy", TEXT), (target, "Target", LGREEN)):
            self.d.line([X(v), y - 20, X(v), y + 20], fill=c, width=4)
            t = "%s %s" % (lab, _px(v))
            tw = self.d.textlength(t, font=font(24, True))
            self.d.text((min(max(X(v) - tw / 2, 50), W - 50 - tw), y + 30), t, font=font(24, True), fill=c)
        c = LGREEN if now >= entry else LRED
        self.d.ellipse([X(now) - 16, y - 16, X(now) + 16, y + 16], fill=c, outline=BG, width=4)
        t = "Now %s" % _px(now)
        tw = self.d.textlength(t, font=font(26, True))
        self.d.text((min(max(X(now) - tw / 2, 50), W - 50 - tw), y - 58), t, font=font(26, True), fill=c)
        self.y += 190

    def banner(self, head, text, colour, fill):
        """A highlighted strip: bold head on the left, explanation under it."""
        self.d.rounded_rectangle([40, self.y, W - 40, self.y + 118], 18, fill=fill, outline=colour, width=3)
        self.d.text((70, self.y + 16), head, font=font(36, True), fill=colour)
        self.d.text((70, self.y + 66), text, font=font(28), fill=TEXT)
        self.y += 136

    def row(self, text, colour=MUTED, size=30, bold=False):
        self.d.text((52, self.y), text, font=font(size, bold), fill=colour)
        self.y += size + 18

    def png(self, foot=FOOT):
        y = self.y + 14
        self.d.line([40, y, W - 40, y], fill=LINE, width=2)
        self.d.text((52, y + 16), foot, font=font(26), fill=MUTED)
        b = io.BytesIO()
        self.im.crop((0, 0, W, y + 70)).save(b, "PNG", optimize=True)
        return b.getvalue()


def check_time(doc):
    """When the 5-minute check's answer is known: the entry minute + 5, closed one minute later."""
    try:
        return (dt.datetime.fromisoformat(doc["entry_at"][:16]) + dt.timedelta(minutes=6)).strftime("%H:%M")
    except (KeyError, ValueError):
        return "+6 min"


def _opt(doc):
    call = doc.get("side") == "CE"
    try:
        e = dt.date.fromisoformat(doc.get("expiry", "")).strftime("%d %b %Y")
    except ValueError:
        e = doc.get("expiry", "")
    lv = (" · level %s" % doc["levels"]) if doc.get("levels") else ""
    return "%s option · expiry %s%s" % ("Call" if call else "Put", e, lv)


def ready(rows, stamp):
    """rows: [(name, open price or None)]"""
    n = (len(rows) + 1) // 2
    c = _C(GOLD, "READY", stamp, 300 + 62 * n + 110)
    c.row("System OK · prices live · %d stocks watched" % sum(v is not None for _, v in rows), TEXT, 32, True)
    c.y += 6
    for i, (name, v) in enumerate(rows):
        x, y = 52 + (i % 2) * 500, c.y + (i // 2) * 62
        c.d.text((x, y), name, font=font(30), fill=MUTED)
        t = format(v, ",.2f") if v is not None else "—"
        tw = c.d.textlength(t, font=font(30, True))
        c.d.text((x + 440 - tw, y), t, font=font(30, True), fill=TEXT)
    c.y += n * 62 + 10
    c.row("Picks at 1x · 1.5x · 2x opening volume · from 09:45", LAMBER, 30, True)
    return c.png()


def waiting(stamp):
    c = _C(GREY, "NO PICK YET", stamp, 420)
    c.title("Still watching", "No stock has confirmed yet")
    c.row("Last possible entry 13:00", TEXT, 32, True)
    return c.png()


def buy(doc):
    call, lot = doc.get("side") == "CE", doc.get("lot") or 0
    c = _C(GREEN if call else RED, "BUY  %s" % ("▲ CALL" if call else "▼ PUT"), doc["entry_at"][11:16], 900)
    c.title(doc["symbol"], _opt(doc))
    t3 = (doc.get("targets") or [doc["entry"] * 1.3])[-1]
    sl = doc.get("sl_option")
    c.boxes([("Buy price", _px(doc["entry"]), TEXT), ("Lot", "%s qty" % format(lot, ","), TEXT),
             ("Stop-loss · option", _px(sl) if sl else "Range", LRED), ("Target · option (+%.0f%%)" % _pct(doc["entry"], t3), _px(t3), LGREEN)], cols=2)
    c.row("Loss at stop %s  ·  profit at target %s" % (_rs((sl - doc["entry"]) * lot, True) if sl else "—", _rs((t3 - doc["entry"]) * lot, True)), TEXT, 30, True)
    c.row("Capital %s  ·  sell when the OPTION hits stop or target" % _rs(doc["entry"] * lot), MUTED, 28)
    if doc.get("score") is not None:          # the plain 9:45 breakout's confluence score for this stock's breakout
        c.row("Confluence score %d / 8  (checks on the blue PLAIN 9:45 card)" % doc["score"],
              LGREEN if doc["score"] >= 5 else LAMBER if doc["score"] >= 3 else LRED, 32, True)
    m = doc.get("nifty_move")
    if m is not None and m < NIFTY_WARN:      # only before 18 Dec 2026: from then such entries are skipped
        c.banner("NIFTY AGAINST THE TRADE (%+.2f%%)" % m, "NIFTY moved the other way since 9:15 · caution, info only", LRED, (69, 20, 20))
    elif m is not None:
        c.row("NIFTY ok since 9:15 (%+.2f%% the trade's way)" % m, MUTED, 28)
    c.banner("5-MIN CHECK at %s" % check_time(doc), "Stays open only if the option is above %s · otherwise closed at once" % _px(doc["entry"]),
             LAMBER, (66, 46, 12))
    return c.png()


def _live(doc, colour, label, sub):
    lot = doc.get("lot") or 0
    g = (doc["last"] - doc["entry"]) * lot
    col = LGREEN if g > 0 else LRED if g < 0 else TEXT
    c = _C(colour, label, doc["last_at"][11:16], 820)
    c.title(doc["symbol"], sub)
    c.big("P&L now (1 lot, before charges)", "%s   %+.1f%%" % (_rs(g, True), _pct(doc["entry"], doc["last"])), col)
    t3 = (doc.get("targets") or [doc["entry"] * 1.3])[-1]
    c.ladder(doc.get("sl_option") or doc["entry"] * 0.8, doc["entry"], doc["last"], t3)
    return c.png()


def holding(doc):
    return _live(doc, GOLD, "5-MIN CHECK PASSED", "Option above the buy price · trade stays open")


def check_failed(doc):
    c = _C(RED, "5-MIN CHECK FAILED", doc["exit_at"][11:16])
    c.title(doc["symbol"], "Position closed at %s" % doc["exit_at"][11:16])
    c.banner("POSITION CLOSED", "Reason: the option was below the buy price 5 minutes after entry", LRED, (69, 10, 10))
    c.big("Net P&L (1 lot, after %s charges)" % _rs(doc.get("charges") or 0), _rs(doc["net"], True), LGREEN if doc["net"] > 0 else LRED)
    c.boxes([("Bought · %s" % doc["entry_at"][11:16], _px(doc["entry"]), TEXT),
             ("Sold · %s" % doc["exit_at"][11:16], _px(doc["exit"]), LRED),
             ("Move", "%+.1f%%" % _pct(doc["entry"], doc["exit"]), LRED)])
    c.row("Small loss taken early · no more alerts for this trade", MUTED, 28)
    return c.png()


def update(doc):
    return _live(doc, GOLD, "OPEN TRADE", "Bought %s at %s" % (_px(doc["entry"]), doc["entry_at"][11:16]))


def result(doc):
    win = doc["net"] > 0
    c = _C(GREEN if win else RED, "CLOSED · %s" % ("PROFIT" if win else "LOSS"), doc["exit_at"][11:16], 820)
    c.title(doc["symbol"], "Exit: %s" % doc.get("reason", ""))
    c.big("Net P&L (1 lot, after %s charges)" % _rs(doc.get("charges") or 0), _rs(doc["net"], True), LGREEN if win else LRED)
    c.boxes([("Bought · %s" % doc["entry_at"][11:16], _px(doc["entry"]), TEXT),
             ("Sold · %s" % doc["exit_at"][11:16], _px(doc["exit"]), LGREEN if win else LRED),
             ("Move", "%+.1f%%" % _pct(doc["entry"], doc["exit"]), LGREEN if win else LRED)])
    return c.png()


def no_trade(stamp):
    c = _C(GREY, "NO TRADE TODAY", stamp, 420)
    c.title("No pick by 13:00", "No stock confirmed at any level · nothing to do")
    return c.png()


def summary(day, rows):
    """rows: [(level name, None or (symbol, net, reason), (month trades, wins, net))] for 1x, 1.5x, 2x."""
    c = _C(GOLD, "DAY SUMMARY", day, 900)
    c.row("Today", TEXT, 34, True)
    for nm, pick, _ in rows:
        if pick:
            c.row("%-5s %s  %s  (%s)" % (nm, pick[0], _rs(pick[1], True), pick[2]), LGREEN if pick[1] > 0 else LRED, 32, True)
        else:
            c.row("%-5s no trade" % nm, MUTED, 32)
    c.y += 10
    c.row("Month so far", TEXT, 34, True)
    c.boxes([("%s · %d trades, %d wins" % (nm, m[0], m[1]), _rs(m[2], True), LGREEN if m[2] > 0 else LRED if m[2] < 0 else TEXT)
             for nm, _, m in rows])
    return c.png()


# ---- fake-breakout paper trial (optionlab/fake_bo.py): t = one trade dict, index = "NIFTY" / "SENSEX"
FB_WHY = {"stop": "Stop-loss · index back past the fake-break high/low", "2R target": "Target reached (2R on the index)",
          "15:15": "Time exit 15:15"}


def fb_buy(t, index):
    call, lot = t["side"] == "CE", t.get("lot") or 0
    c = _C(PINK, "BUY  %s" % ("▲ CALL" if call else "▼ PUT"), t["entry_at"], kicker="FAKE BREAKOUT · %s" % index)
    c.title(t["symbol"], _opt(t))
    up = t["side"] == "PE"
    os_, ot = t.get("opt_stop"), t.get("opt_target")
    c.boxes([("Buy price", _px(t["entry"]), TEXT), ("Lot", "%s qty" % format(lot, ","), TEXT),
             ("Stop-loss · option ≈", _px(os_) if os_ else "—", LRED), ("Target · option ≈", _px(ot) if ot else "—", LGREEN),
             ("Stop · index %s" % ("above" if up else "below"), format(t["stop"], ",.0f"), LRED),
             ("Target · index %s" % ("at/below" if up else "at/above"), format(t["target"], ",.0f"), LGREEN)], cols=2)
    if os_ and ot:
        c.row("Loss at stop ≈ %s  ·  profit at target ≈ %s" % (_rs((os_ - t["entry"]) * lot, True), _rs((ot - t["entry"]) * lot, True)), TEXT, 30, True)
    c.row("%s %s · hit %d times" % ("Resistance" if up else "Support", format(t["level"], ",.2f"), t["touches"]), TEXT, 30, True)
    c.row("Broke %s by %.2f%%, closed back on the %s candle" % ("above" if up else "below", t["run_pct"], t["signal_at"]), MUTED, 28)
    c.row("Capital %s  ·  index %s at entry" % (_rs(t["entry"] * lot), format(t["index_entry"], ",.2f")), MUTED, 28)
    c.banner("EXIT", "Exit on the INDEX level · option ≈ if hit soon, lower later in the day", LAMBER, (66, 46, 12))
    return c.png("Unproven paper trial · 1 lot · Not investment advice")


def fb_result(t, index):
    win = t["net"] > 0
    c = _C(PINK, "CLOSED · %s" % ("PROFIT" if win else "LOSS"), t["exit_at"], kicker="FAKE BREAKOUT · %s" % index)
    c.title(t["symbol"], "Exit: %s" % FB_WHY.get(t.get("why"), t.get("why", "")))
    c.big("Net P&L (1 lot, after %s charges)" % _rs(t.get("charges") or 0), _rs(t["net"], True), LGREEN if win else LRED)
    c.boxes([("Bought · %s" % t["entry_at"], _px(t["entry"]), TEXT),
             ("Sold · %s" % t["exit_at"], _px(t["exit"]), LGREEN if win else LRED),
             ("Move", "%+.1f%%" % _pct(t["entry"], t["exit"]), LGREEN if win else LRED)])
    return c.png("Unproven paper trial · 1 lot · Not investment advice")


TEAL, LTEAL = (13, 148, 136), (45, 212, 191)     # swing's own colour: never used by the option cards


def swing(p, session, low20, test=False):
    """The evening SWING STOCK OF THE DAY card (swing/scan.py alert): teal header so it never looks like an option alert."""
    close, cap = p["ref_close"], 50000
    qty, hold = int(cap // close) if close else 0, p.get("hold_sessions", 10)
    c = _C(TEAL, "BUY · SWING %d DAYS" % hold, dt.date.fromisoformat(session).strftime("%d %b"),
           kicker="%sSWING · STOCK OF THE DAY" % ("TEST · " if test else ""))
    c.title(p["symbol"], p.get("industry") or None)
    c.boxes([("Close %s" % dt.date.fromisoformat(session).strftime("%d %b"), _px(close), TEXT), ("Qty for ₹50,000", format(qty, ","), TEXT),
             ("Exit if a day closes below", _px(low20) if low20 else "—", LRED), ("Hold", "%d sessions" % hold, LTEAL)], cols=2)
    if low20:
        c.row("Loss at that level ≈ %s (%.1f%%)  ·  sold at the next open" % (_rs((low20 - close) * qty, True), _pct(close, low20)), TEXT, 30, True)
    c.banner("WHEN", "Buy 9:30 next session  ·  sell at the %dth session's close" % hold, LTEAL, (14, 54, 52))
    c.row("Why this one: %s" % ("#1 star (distribution days + past results)" if p.get("top3") == 1 else "the model's top score"), MUTED, 28)
    return c.png("Paper trade · ₹50,000 · Not investment advice")


def swing_status(rows, day, others=None):
    """EOD card: every stock-of-the-day swing pick still held (or sold today), its day number and P&L. rows from
    swing.scan.status_rows; others = (count, P&L) of the rest of the swing book, shown as one line."""
    tot = sum(r["pnl"] for r in rows)
    c = _C(TEAL, "DAY-WISE P&L", dt.date.fromisoformat(day).strftime("%d %b"), h=560 + 132 * len(rows), kicker="SWING · EOD STATUS")
    c.big("Total · %d stock%s (open: before sell charges · sold: after)" % (len(rows), "" if len(rows) == 1 else "s"),
          _rs(tot, True), LGREEN if tot > 0 else LRED if tot < 0 else TEXT)
    for r in rows:
        col = LGREEN if r["pnl"] > 0 else LRED if r["pnl"] < 0 else TEXT
        y = c.y
        c.d.rounded_rectangle([40, y, W - 40, y + 116], 18, fill=PANEL, outline=LTEAL if r["sold"] else None, width=3)
        c.d.text((70, y + 14), r["symbol"], font=font(40, True), fill=TEXT)
        c.d.text((70, y + 68), r["sub"], font=font(26), fill=LAMBER if r["sold"] else MUTED)
        for txt, f, yy, cc in ((_rs(r["pnl"], True), font(42, True), y + 12, col),
                               ("%+.1f%%  ·  %s → %s" % (r["pct"], _px(r["entry"]), _px(r["last"])), font(26), y + 70, MUTED)):
            c.d.text((W - 70 - c.d.textlength(txt, font=f), yy), txt, font=f, fill=cc)
        c.y += 132
    if others:
        c.row("All %d swing stocks held in the paper book: %s" % (others[0], _rs(others[1], True)), MUTED, 28)
    return c.png("Paper trade · ₹50,000 each · Not investment advice")


def bulk_sell(t, test=False):
    """BIG-PLAYER BULK SELL paper card (papertrade/bulk_sell.py): violet header, its own colour; t = a signal with
    symbol, day, sold_cr and optionally close (the deal day's close)."""
    day = dt.date.fromisoformat(t["day"]).strftime("%d %b")
    c = _C(VIOLET, "PAPER BUY · 5 DAYS", day, h=1000, kicker="%sBIG-PLAYER BULK SELL · UNPROVEN" % ("TEST · " if test else ""))
    c.title(t["symbol"], "₹%s cr net sold in bulk deals on %s" % (format(t["sold_cr"], ",g"), day))
    close = t.get("close")
    qty = int(50000 // close) if close else None
    c.boxes([("Close %s" % day, _px(close) if close else "—", TEXT), ("Qty for ₹50,000", format(qty, ",") if qty else "—", TEXT),
             ("Buy", "Next open", LGREEN), ("Sell", "5th close", LAMBER),
             ("Stop-loss · 10% below buy", "≈ " + _px(round(close * 0.9)) if close else "−10%", LRED),
             ("Max loss ≈", _rs(-5000, True), LRED)], cols=2)
    c.banner("IDEA", "Big sellers done → stock may bounce (contrarian)", (196, 181, 253), (46, 16, 101))
    c.row("Backtest 2018-26 with the stop: +1.12% a trade vs F&O average", TEXT, 28)
    c.row("Borderline: most gains came from a few distressed bounces", MUTED, 26)
    return c.png("Paper only · ₹50,000 · Not investment advice")

def plain_bo(index, s):
    """PLAIN 9:45 BREAKOUT card (optionlab/plain_bo.py): blue header, never the filtered pick's green/red; the 8 checks and how
    the score band did 2022-26."""
    from .plain_bo import CHECKS, BANDS, band
    up = s["side"] == "CE"
    c = _C(BLUE, "%s  %s side" % ("▲ UP" if up else "▼ DOWN", s["side"]), s["at"], h=1700, kicker="PLAIN 9:45 BREAKOUT · NO FILTERS")
    c.title(index, "Broke %s %s at %s · range %s – %s" % ("above" if up else "below", _px(s["range_high"] if up else s["range_low"]),
                                                       _px(s["price"]), _px(s["range_low"]), _px(s["range_high"])))
    lab, b = band(s["score"])
    col = LGREEN if s["score"] >= 5 else LAMBER if s["score"] >= 3 else LRED
    c.big("Confluence score · %s %s %s" % (s.get("strike_label", "ATM"), format(s["strike"], ","), s["side"]), "%d / 8" % s["score"], col)
    for name, ok in zip(CHECKS, s["checks"]):
        y = c.y
        c.d.rounded_rectangle([40, y, 148, y + 44], 12, fill=(20, 83, 45) if ok else (69, 20, 20))
        c.d.text((58, y + 6), "YES" if ok else "NO", font=font(26, True), fill=LGREEN if ok else LRED)
        c.d.text((170, y + 4), name, font=font(30), fill=TEXT if ok else MUTED)
        c.y += 56
    c.y += 8
    c.banner("SCORE %s · %s-%s" % (lab, BANDS["from"][:4], BANDS["to"][:4]),
             "%s trades · %s%% won · avg %+.2f%% to 15:15 after costs" % (format(b["trades"], ","), b["win_pct"], b["avg_pct"]),
             BLUE if b["avg_pct"] >= 0 else LRED, (23, 37, 84))
    if s.get("pos"):                                    # the paper position on this option (entry, SL, targets)
        from .plain_bo import pos_lines
        buy, rest = pos_lines(s["pos"])
        for line in [buy] + rest.replace(" · T1", "\nT1").split("\n"):       # one level per row: fits the card width
            c.row(line, TEXT, 26)
    c.row("Stop idea: other side of the range · underlying backtest, flattered (instruments chosen on it)", MUTED, 24)
    return c.png("No filters · info only · Paper · Not investment advice")


def c3_buy(index, s):
    """BUY card of the 3-minute confirm trade (optionlab/plain_bo.py), the only strategy on Telegram since 28 Dec 2026."""
    from .plain_bo import C3_SL
    p = s["c3"]["pos"]
    up = s["side"] == "CE"
    c = _C(BLUE, "BUY NOW · %s" % ("CALL" if up else "PUT"), p["entry_at"], kicker="9:45 BREAKOUT · 3-MINUTE CONFIRM · SCORE %d / 8" % s["score"])
    c.title(p["symbol"], "Exp %s · lot %d · cost ₹%s" % (p["expiry"], p["lot"], format(round(p["entry"] * p["lot"]), ",")))
    c.big("Buy price (%s)" % s.get("strike_label", "ITM-2"), _px(p["entry"]), TEXT)
    c.boxes([("Stop-loss −%d%%" % round(100 * C3_SL), _px(p["sl"]), LRED), ("SELL ALL at Target 1 +10%", _px(p["targets"][0]), LGREEN)])
    c.boxes([("Loss at stop", _rs((p["sl"] - p["entry"]) * p["lot"], True), LRED),
             ("Gain at Target 1", _rs((p["targets"][0] - p["entry"]) * p["lot"], True), LGREEN)])
    if p["expires_today"]:
        c.banner("THIS OPTION EXPIRES TODAY", "Its price can fall very fast; the test had no expiry-day trades.", LAMBER, (69, 26, 3))
    c.row("%s broke %s its range at %s, confirmed at %s" % (index, "above" if up else "below", s["at"], s["c3"]["at"]), TEXT, 28)
    c.row("Neither level hit: sell at 15:15", TEXT, 28)
    return c.png("Paper · about break-even in 5 years of tests · Not investment advice")


def plain_pos(index, p, head):
    """PLAIN BREAKOUT position card (blue, like its breakout card): BOUGHT / OPEN TRADE every 10 min / CLOSED."""
    k = "%s · %s" % ("3-MINUTE CONFIRM" if p.get("c3") else "PLAIN BREAKOUT", index)
    foot = "Paper · unproven · 1 lot · Not investment advice" if p.get("c3") else "Plain breakout · paper · 1 lot · Not investment advice"
    sub = "Exp %s · lot %d · bought %s at %s" % (p["expiry"], p["lot"], _px(p["entry"]), p["entry_at"])
    if p["status"] == "closed":
        win = p["net"] > 0
        c = _C(BLUE, "CLOSED · %s" % ("PROFIT" if win else "LOSS"), p["exit_at"], kicker=k)
        c.title(p["symbol"], "Exit: %s" % p.get("why", ""))
        c.big("Net P&L (1 lot, after charges)", _rs(p["net"], True), LGREEN if win else LRED)
        c.boxes([("Bought · %s" % p["entry_at"], _px(p["entry"]), TEXT),
                 ("Sold · %s" % p["exit_at"], _px(p["exit"]), LGREEN if win else LRED),
                 ("Move", "%+.1f%%" % _pct(p["entry"], p["exit"]), LGREEN if win else LRED)])
        return c.png(foot)
    g = (p["last"] - p["entry"]) * p["lot"]
    c = _C(BLUE, head, p["last_at"], kicker=k)
    c.title(p["symbol"], sub)
    c.big("P&L now (1 lot, before charges)", "%s   %+.1f%%" % (_rs(g, True), _pct(p["entry"], p["last"])),
          LGREEN if g > 0 else LRED if g < 0 else TEXT)
    c.ladder(p["sl"] if p["sl"] is not None else p["entry"] * 0.8, p["entry"], p["last"], p["targets"][-1])
    c.boxes([("T%d" % (i + 1), _px(t), LGREEN if p["last"] >= t else TEXT) for i, t in enumerate(p["targets"])])
    if p.get("c3"):
        c.row("SL %s · sell all at Target 1 %s, else 15:15" % (_px(p["sl"]), _px(p["targets"][0])), MUTED, 26)
        return c.png(foot)
    c.row(("SL %s = the option's 9:15-9:44 low" % _px(p["sl"])) if p["sl"] is not None else
          "SL: the underlying back past %s (no option stop below the entry)" % format(p["sl_under"], ",.2f"), MUTED, 26)
    c.row("Sells the whole lot at T3, else at the SL or 15:15", MUTED, 26)
    return c.png(foot)
