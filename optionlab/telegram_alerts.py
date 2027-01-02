"""Telegram messages for the NIFTY option paper trade (optionlab/nifty_orb.py), sent from the 10-minute live job.

Messages (1 lot, paper trade, nothing here places an order):
  range    once after 9:45: today's 9:15-9:45 range, watching for a breakout
  entry    once, when the trade is taken: strike, entry price and time, stop-loss
  near     once per side, 9:45-13:00 while waiting: the index is within NEAR (0.1%) of its range high or low
           ("get ready": a 1-minute close beyond it takes the trade); checked every minute
  status   every live cycle (10 minutes) while the trade is open: last price, P&L for 1 lot
  exit     once, when it closes: exit price, reason, net P&L after charges
  no trade once, when there is no breakout by 13:00
Needs the TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables (GitHub secrets); without them it does
nothing. The chat id can be a channel (@name or -100...), with the bot added to the channel as an admin.
What was already sent is kept in state/picks/telegram-nifty-YYYY-MM-DD.json so a restarted job does not repeat it.
"""
import json
import os
import urllib.parse
import urllib.request
import uuid

from warehouse import config

STATE = os.path.join(config.ROOT, "state", "picks")
FOOT = "Paper trade, 1 lot. Not investment advice."
NEAR = 0.001          # "get ready" when the index is within 0.1% of the range edge (NIFTY ~26 pts, SENSEX ~85 pts)


# User's choice (10 Dec 2026): Telegram carries ONLY the pick-of-the-day feed (optionlab/pick_alerts.py, pick=True).
# Every other message (other instruments, the live board, the reel, swing/crude alerts) is muted here and reported as
# sent, so callers neither retry nor log failures. False brings them back.
PICK_ONLY = True
# User's choice (28 Dec 2026): Telegram carries ONLY the 3-minute confirm trade (optionlab/plain_bo.py, pick=C3). Everything
# else (READY, pick of the day, fake breakout, plain breakout, swing, bulk sell, monitor) is still recorded for the app but
# muted here. TELEGRAM_ALL=1 (the manual test job) lets the other samples through.
C3 = "c3"
SP = "sp"             # user's choice (2 Jan 2027): the seller point-of-view trades (optionlab/seller_pov.py) go out too
C3_ONLY = os.environ.get("TELEGRAM_ALL") != "1"


def muted(pick):
    return pick not in (C3, SP) and (C3_ONLY or (PICK_ONLY and not pick))


# User's choice (17 Dec 2026): every alert rings (updates, waits, summary and review included). False = the quiet ones
# (open-trade P&L, no pick yet, summary, review, skips) arrive silently again.
SOUND_ALL = True


def send(text, pick=False, silent=False):
    if muted(pick):
        return True
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not (tok and chat):
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true",
                                   "disable_notification": "true" if silent and not SOUND_ALL else "false"}).encode()
    try:
        urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % tok, data, timeout=20).read()
        return True
    except OSError:
        return False


def send_video(path, caption, pick=False):
    """Send an mp4 (the daily reel) with a caption. False if it could not be sent."""
    if muted(pick):
        return True
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not (tok and chat) or not os.path.exists(path):
        return False
    bnd = "----reel%s" % uuid.uuid4().hex
    with open(path, "rb") as fh:
        blob = fh.read()
    parts = [("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (bnd, k, v)).encode("utf-8")
             for k, v in (("chat_id", chat), ("caption", caption), ("supports_streaming", "true"), ("width", "1080"), ("height", "1920"))]
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"video\"; filename=\"%s\"\r\nContent-Type: video/mp4\r\n\r\n"
                  % (bnd, os.path.basename(path))).encode() + blob + b"\r\n")
    cov = path[:-4] + "-cover.jpg"                 # the reel's cover as the video thumbnail (Telegram: at most 320 px)
    if os.path.exists(cov):
        try:
            import io
            from PIL import Image
            im = Image.open(cov).convert("RGB")
            im.thumbnail((320, 320))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=85)
            parts.append(("--%s\r\nContent-Disposition: form-data; name=\"thumbnail\"; filename=\"thumb.jpg\"\r\n"
                          "Content-Type: image/jpeg\r\n\r\n" % bnd).encode() + b.getvalue() + b"\r\n")
        except Exception:      # noqa: BLE001
            pass
    parts.append(("--%s--\r\n" % bnd).encode())
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendVideo" % tok, b"".join(parts),
                                 {"Content-Type": "multipart/form-data; boundary=%s" % bnd})
    try:
        urllib.request.urlopen(req, timeout=120).read()
        return True
    except OSError:
        return False


def send_reel(day, docs, log=print, force=False, note=""):
    """Make the day's reel and send it to the channel once (state/picks/telegram-reel-DATE.json)."""
    import tempfile
    from . import reel
    p = os.path.join(STATE, "telegram-reel-%s.json" % day)
    if os.path.exists(p) and not force:
        return False
    out = os.path.join(tempfile.mkdtemp(), "option-lab-%s.mp4" % day)
    rows = reel.watchlist_rows(day)
    try:                                         # the animated video; the simple slideshow if that fails
        from . import motion
        made = motion.make(day, [reel.public(d) for d in docs], out, watch_rows=rows)
    except Exception as e:     # noqa: BLE001
        log("reel (animated): %s, using the slideshow" % e)
        made = None
    if not made:
        try:
            made = reel.make(day, docs, out, watch_rows=rows)
        except Exception as e:     # noqa: BLE001
            log("reel: %s" % e)
            return False
    if not made:
        log("reel: nothing to make (or no ffmpeg)")
        return False
    _rows, _lines, total = board_rows([reel.public(d) for d in docs])
    cap = "🎬 Daily reel · %s · total %s\n%sReady for Instagram (9:16). %s" % (day.strftime("%d %b %Y"), _rs(total), note, FOOT)
    ok = send_video(made, cap)
    try:                                         # Reels tab upload: off, reels.PUBLISH (Telegram only)
        from . import reels
        tr = [d for d in docs if d.get("status") in ("open", "closed")]
        reels.publish(day, made, total, len(tr), sum(1 for d in tr if (d.get("net") or 0) > 0 and d.get("status") == "closed"),
                      sum(1 for d in tr if (d.get("net") or 0) <= 0 and d.get("status") == "closed"), log=log)
    except Exception as e:     # noqa: BLE001
        log("reels: %s" % e)
    if ok and not force:
        os.makedirs(STATE, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump({"sent": True}, fh)
    log("reel: %s (%d KB)" % ("sent" if ok else "NOT sent", os.path.getsize(made) // 1024))
    return ok


def send_photo(png, caption, pick=False, silent=False):
    """Send a PNG card with a short caption (multipart upload); silent = no sound on the phone. False if not sent."""
    if muted(pick):
        return True
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not (tok and chat):
        return False
    bnd = "----nifty%s" % uuid.uuid4().hex
    parts = []
    for k, v in (("chat_id", chat), ("caption", caption), ("disable_notification", "true" if silent and not SOUND_ALL else "false")):
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (bnd, k, v)).encode("utf-8"))
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"alert.png\"\r\n"
                  "Content-Type: image/png\r\n\r\n" % bnd).encode() + png + b"\r\n")
    parts.append(("--%s--\r\n" % bnd).encode())
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendPhoto" % tok, b"".join(parts),
                                 {"Content-Type": "multipart/form-data; boundary=%s" % bnd})
    try:
        urllib.request.urlopen(req, timeout=30).read()
        return True
    except OSError:
        return False


CAPTION = {"t1": "🎯 T1 HIT: {sym}", "t2": "🎯🎯 T2 HIT: {sym}", "t3": "🎯🎯🎯 T3 HIT: {sym}", "near_high": "🟡 BE READY: {ix} near its range HIGH (call side), not entered yet", "near_low": "🟡 BE READY: {ix} near its range LOW (put side), not entered yet",
           "range": "🔵 {ix} 9:45 range set: waiting for a breakout", "no trade": "⚪ {ix}: no trade today",
           "status": "🔵 Live update", "entry": "{dot} ENTRY TAKEN: BUY {sym}", "exit": "{dot} CLOSED {sym}: {res}"}


def deliver(event, text, doc):
    """The colour card with a short caption; plain text if the card cannot be drawn or sent."""
    try:
        from .telegram_cards import card
        dot = "🟢" if (doc.get("side") == "CE" if event == "entry" else (doc.get("net") or 0) > 0) else "🔴"
        cap = CAPTION[event].format(ix=doc.get("index", "NIFTY"), dot=dot, sym=doc.get("symbol", ""), res="PROFIT" if (doc.get("net") or 0) > 0 else "LOSS")
        if doc.get("priority") and event in ("range", "near_high", "near_low", "entry"):
            cap = "⭐ PRIORITY · " + cap
        if event == "entry" and "take" in doc and not (doc.get("pick") and not doc["take"]):
            cap = ("✅ TAKE · " if doc["take"] else "⛔ SKIP (low volume) · " if doc.get("vol_ok") is False
                   else "⛔ SKIP (3 trades already taken today) · ") + cap
        if event == "entry" and doc.get("pick"):
            cap = "🎯 PICK OF THE DAY · " + cap
        if event == "entry" and doc.get("vol_ratio"):
            cap += " · VOL %s %.1fx normal" % ("✓" if doc.get("vol_ok") else "✗", doc["vol_ratio"])
        if event == "status":
            cap = "%s %s · P&L %s" % (cap, doc["symbol"], _rs(doc["gross"]))
        if send_photo(card(event, doc), cap + "\n" + FOOT):
            return True
    except Exception:      # noqa: BLE001  (no Pillow, bad data): fall back to text
        pass
    return send(text)


_RATES = {}


def hit_rates(index):
    """Share of past backtest trades that reached T1/T2/T3 before the stop (from docs/data/backtest*.json)."""
    if index in _RATES:
        return _RATES[index]
    name = {"NIFTY": "backtest.json"}.get(index, "backtest-%s.json" % index.lower())
    out = None
    try:
        with open(os.path.join(config.ROOT, "docs", "data", name), encoding="utf-8") as fh:
            days = [d for d in json.load(fh)["days"] if d.get("status") == "closed" and d.get("high") is not None
                    and d.get("sl_option") is not None and d["sl_option"] < d["entry"]]
        if days:
            out = [round(sum(1 for d in days if d["high"] >= d["entry"] + k * (d["entry"] - d["sl_option"])) / len(days) * 100)
                   for k in __import__("optionlab.nifty_orb", fromlist=["TARGET_R"]).TARGET_R]
    except (OSError, ValueError, KeyError):
        pass
    _RATES[index] = out
    return out


def _tline(doc):
    tg, got = doc.get("targets") or [], {h["t"] for h in doc.get("target_hits") or []}
    return " · ".join("T%d Rs %s%s" % (i + 1, format(v, ",.2f"), " ✓" if i + 1 in got else "") for i, v in enumerate(tg))


def _rs(x):
    return ("+" if x > 0 else "-" if x < 0 else "") + "Rs " + format(abs(round(x)), ",")


def _ticks(doc):
    """Info only (they do not change the pick): NIFTY with the trade, entry before 10:00."""
    m = doc.get("nifty_move")
    if m is None and "early" not in doc:
        return ""
    from .nifty_orb import NIFTY_WARN
    nm = ("⚠️ NIFTY against the trade (%+.2f%%)" if m < NIFTY_WARN else "NIFTY ok (%+.2f%%)") % m if m is not None else "NIFTY move unknown"
    return "Info: %s · before 10:00 %s\n" % (nm, "✓" if doc.get("early") else "✗")


def messages(doc, sent):
    """The messages due for this trade document, given the event names already sent. Returns [(event, text)]."""
    out = _messages(doc, sent)
    if "take" in doc and not (doc.get("pick") and not doc["take"]):    # the pick never reads SKIP
        out = [(e, ("✅ TAKE (one of today's first 3)\n" if doc["take"] else "⛔ SKIP: low volume on the breakout\n"
                    if doc.get("vol_ok") is False else "⛔ SKIP: 3 trades already taken today\n") + t)
               if e == "entry" else (e, t) for e, t in out]
    if doc.get("pick"):
        out = [(e, "🎯 PICK OF THE DAY\n" + _ticks(doc) + t) if e == "entry" else (e, t) for e, t in out]   # never the rule
    if doc.get("warn"):
        out = [(e, "⚠️ CAUTION: " + " · ".join(doc["warn"]) + "\n" + t) if e in ("near_high", "near_low", "entry") else (e, t) for e, t in out]
    if doc.get("priority"):
        out = [(e, "⭐ PRIORITY today\n" + t) if e in ("range", "near_high", "near_low", "entry") else (e, t) for e, t in out]
    return out


def _messages(doc, sent):
    out = []
    st = doc.get("status")
    ix = doc.get("index", "NIFTY")
    if doc.get("range_high") and "range" not in sent and st in ("waiting", "open", "closed", "no trade"):
        out.append(("range", ix + " 9:15-9:45 range: high %s, low %s.\nWatching for a 1-minute close outside it until 13:00.\n%s"
                    % (format(doc["range_high"], ",.2f"), format(doc["range_low"], ",.2f"), FOOT)))
    last, at = doc.get("index_last"), doc.get("index_last_at") or ""
    if st == "waiting" and last and doc.get("range_high") and "09:45" <= at < "13:00":
        step = doc.get("step") or 50
        for ev, edge, side, gap in (("near_high", doc["range_high"], "CE", doc["range_high"] - last),
                                    ("near_low", doc["range_low"], "PE", last - doc["range_low"])):
            if ev not in sent and 0 <= gap <= last * NEAR:
                out.append((ev, "🟡 BE READY: %s %s at %s, %s pts from the range %s %s.\nA 1-minute close %s it buys the %d %s (about).\n%s"
                            % (ix, format(last, ",.2f"), at, format(gap, ",.2f"), "high" if side == "CE" else "low",
                               format(edge, ",.2f"), "above" if side == "CE" else "below", round(edge / step) * step, side, FOOT)))
    if st == "no trade" and "no trade" not in sent:
        out.append(("no trade", "%s option: no trade today. %s.\n%s" % (ix, doc.get("note") or "No breakout by 13:00", FOOT)))
    if st not in ("open", "closed"):
        return out
    sym, lot = doc["symbol"], doc.get("lot") or 0
    sl = ("option below Rs %s" % doc["sl_option"]) if doc.get("sl_option") else \
        "%s %s %s" % (ix, "below" if doc["side"] == "CE" else "above", format(doc["sl_index"], ",.2f"))
    if "entry" not in sent:
        hr = hit_rates(ix)
        out.append(("entry", "BUY %s (expiry %s)\nEntry Rs %s at %s, 1 lot (%d qty)\nCapital about Rs %s\nStop-loss: %s\nTargets: %s%s\n"
                    "Exit: sell all at T3, else the stop-loss or 15:15\n%s"
                    % (sym, doc["expiry"], doc["entry"], doc["entry_at"][11:], lot, format(round(doc["entry"] * lot), ","), sl,
                       _tline(doc), ("\nReached in past trades: T1 %d%% · T2 %d%% · T3 %d%%" % tuple(hr)) if hr else "", FOOT)))
    for h in doc.get("target_hits") or []:
        if "t%d" % h["t"] not in sent:
            out.append(("t%d" % h["t"], "TARGET %d HIT: %s at %s\nTarget Rs %s (entry Rs %s): %s for 1 lot before charges\n%s\n"
                        "The paper trade sells everything at T3, else at the stop-loss or 15:15.\n%s"
                        % (h["t"], sym, h["at"], format(h["price"], ",.2f"), doc["entry"], _rs((h["price"] - doc["entry"]) * lot),
                           _tline(doc), FOOT)))
    if st == "open":
        out.append(("status", "%s %s\nEntry Rs %s, now Rs %s\nP&L %s (1 lot, before charges)\nStop-loss: %s\nTargets: %s\n%s"
                    % (doc["last_at"][11:], sym, doc["entry"], doc["last"], _rs(doc["gross"]), sl, _tline(doc), FOOT)))
    elif "exit" not in sent:
        out.append(("exit", "%s %s\nEntry Rs %s at %s, exit Rs %s at %s\nReason: %s\nNet P&L %s (1 lot, after Rs %s charges)\n%s"
                    % ("PROFIT" if doc["net"] > 0 else "LOSS", sym, doc["entry"], doc["entry_at"][11:], doc["exit"],
                       doc["exit_at"][11:], doc.get("why"), _rs(doc["net"]), format(doc["charges"], ",.0f"), FOOT)))
    return out


NAMES = {"NIFTY": "NIFTY 50", "SENSEX": "SENSEX", "BANKNIFTY": "BANKNIFTY", "GODREJPROP": "Godrej Prop", "BSE": "BSE Ltd", "RECLTD": "REC Ltd",
         "PNB": "PNB", "ABB": "ABB", "DLF": "DLF", "INDHOTEL": "Indian Hotels", "LAURUSLABS": "Laurus Labs",
         "ADANIENT": "Adani Ent", "DIXON": "Dixon"}


def board_rows(docs):
    """One row per instrument from today's trade documents (skips instruments that have not started)."""
    from .telegram_cards import AMBER, BLUE, GREEN, GREY, RED
    rows, lines, total = [], [], 0.0
    for doc in docs:
        st = doc.get("status")
        if st in (None, "not started", "no market"):
            continue
        ix = doc.get("index", "NIFTY")
        name = NAMES.get(ix, ix)
        r = {"name": name, "pnl": None, "targets": [], "priority": bool(doc.get("priority")) and st in ("waiting", "open", "closed")}
        if st == "waiting":
            last, hi, lo = doc.get("index_last"), doc.get("range_high"), doc.get("range_low")
            near = None
            if last and hi and lo:
                near = "NEAR HIGH" if 0 <= hi - last <= last * NEAR else "NEAR LOW" if 0 <= last - lo <= last * NEAR else None
            r.update(tag=near or "WATCHING", tag_colour=AMBER if near else BLUE,
                     line=("Range %s – %s · now %s" % (format(lo, ",.2f"), format(hi, ",.2f"), format(last, ",.2f"))) if hi else
                     (doc.get("note") or "Range builds 9:15–9:45"))
        elif st == "no trade":
            r.update(tag="NO TRADE", tag_colour=GREY, line="No trade today" if doc.get("public") else (doc.get("note") or "No breakout by 13:00"))
        elif st in ("open", "closed"):
            side = doc["symbol"].split(" ", 1)[1] if " " in doc["symbol"] else doc["symbol"]
            v = doc["gross"] if st == "open" else doc["net"]
            total += v
            if st == "open":
                tag, colour = "OPEN", AMBER
                line = "%s · in %s @ %s → now %s · SL %s · T3 %s" % (side, doc["entry"], doc["entry_at"][11:], doc["last"],
                                                                   doc.get("sl_option") or doc.get("sl_index"), (doc.get("targets") or ["–"] * 3)[2])
            else:
                tag, colour = ("WON" if v > 0 else "LOST"), (GREEN if v > 0 else RED)
                line = "%s · in %s @ %s → out %s @ %s · %s" % (side, doc["entry"], doc["entry_at"][11:], doc["exit"],
                                                             doc["exit_at"][11:], "SL" if str(doc.get("why", "")).startswith("SL") else ("time exit" if doc.get("public") else "15:15"))
            got = {h["t"]: h["at"] for h in doc.get("target_hits") or []}
            r.update(tag=tag, tag_colour=colour, line=line, pnl=v,
                     targets=[("T%d %s%s" % (i + 1, format(p, ",.2f"), " HIT " + got[i + 1] if i + 1 in got else ""), i + 1 in got)
                              for i, p in enumerate(doc.get("targets") or [])])
        else:
            r.update(tag=str(st).upper(), tag_colour=GREY, line=doc.get("note") or "")
        rows.append(r)
        if st in ("open", "closed") and doc.get("lot"):
            r["line"] += " · cap Rs %s" % format(round(doc["entry"] * doc["lot"]), ",")
        if doc.get("take") is False and st in ("open", "closed"):
            r["line"] = "SKIP · " + r["line"]
        lines.append("%s%s: %s%s" % ("⭐ " if r["priority"] else "", name, r["tag"], (" " + _rs(r["pnl"])) if r["pnl"] is not None else ""))
    return rows, lines, total


def board(docs, log=print, force=False, every_min=10):
    """One Telegram card for all instruments, at most once every 10 minutes from 9:45 (state in state/picks)."""
    if PICK_ONLY:
        return False
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        return False
    import datetime as _dt
    now = _dt.datetime.now(config.IST)
    day = next((d["day"] for d in docs if d.get("day")), now.date().isoformat())
    p = os.path.join(STATE, "telegram-board-%s.json" % day)
    last = None
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            last = json.load(fh).get("last")
    if not force:
        if now.time() < _dt.time(9, 45):
            return False
        if last and (now - _dt.datetime.fromisoformat(last)).total_seconds() < (every_min - 0.5) * 60:
            return False
    rows, lines, total = board_rows(docs)
    if not rows:
        return False
    from .telegram_cards import board_card
    used = sum(d["entry"] * d["lot"] for d in docs if d.get("status") in ("open", "closed") and d.get("lot") and d.get("take") is not False)
    stamp = now.strftime("%d %b %Y · %H:%M") + (" · capital Rs %s" % format(round(used), ",") if used else "")
    cap = "📊 Live board %s · total %s · capital used Rs %s (TAKE trades)\n%s\n%s" % (
        now.strftime("%H:%M"), _rs(total), format(round(used), ","), "\n".join(lines), FOOT)
    try:
        ok = send_photo(board_card(rows, stamp, total), cap[:1000])
    except Exception:      # noqa: BLE001
        ok = False
    ok = ok or send(cap)
    if ok:
        os.makedirs(STATE, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump({"last": now.isoformat(timespec="seconds")}, fh)
        log("telegram: live board sent (%d instruments, total %s)" % (len(rows), _rs(total)))
    else:
        log("telegram: could not send the live board")
    return ok


def notify(doc, log=print, status=True, only=None, text_only=()):
    """Send what is due for today's trade document and remember it. Safe to call every cycle.
    status=False: everything except the 10-minute P&L status card. only: send just these events (the 1-minute watcher
    sends only GET READY and the entry; everything else is on the 10-minute live board). text_only: as plain text."""
    if PICK_ONLY:
        return 0
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")) or not doc or not doc.get("day"):
        return 0
    p = os.path.join(STATE, "telegram-%s-%s.json" % (doc.get("index", "NIFTY").lower(), doc["day"]))
    sent = []
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            sent = json.load(fh).get("sent", [])
    n = 0
    for event, text in messages(doc, set(sent)):
        if (event == "status" and not status) or (only is not None and event not in only):
            continue
        if (send(text) if event in text_only else deliver(event, text, doc)):
            n += 1
            if event != "status":
                sent.append(event)
        else:
            log("telegram: could not send the %s message" % event)
    os.makedirs(STATE, exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"sent": sent}, fh)
    if n:
        log("telegram: %d message(s) sent" % n)
    return n


if __name__ == "__main__":       # python -m optionlab.telegram_alerts --test  (GitHub: the "Telegram test" workflow)
    import sys
    if "--test" in sys.argv:
        ok = send("Connected: NIFTY Option Lab bot is linked to this chat.\nYou will get the NIFTY option paper trade here "
                  "on trading days: the 9:45 range, the entry, a status every 10 minutes and the exit P&L.\n" + FOOT)
        print("sent" if ok else "NOT sent (check TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID, and press Start in the bot first)")
        sys.exit(0 if ok else 1)
    if "--watchlist" in sys.argv:     # one card: every instrument the live job trades next session
        import datetime as _dt
        from warehouse import config as _cfg
        from . import nifty_orb
        from .telegram_cards import watchlist_card
        today = _cfg.today_ist()
        nxt = today + _dt.timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += _dt.timedelta(days=1)
        names = {"NIFTY": "NIFTY 50", "BSE": "BSE Ltd", "ADANIENT": "Adani Ent", "DIXON": "Dixon"}
        rows, lines = [], []
        for ix, c in nifty_orb.INDEXES.items():
            bars = nifty_orb.candles(c["key"], today)
            cs = [x for x in nifty_orb.contracts(today, ix) if x["expiry"] > str(today)]
            if not bars or not cs:
                continue
            e = min(x["expiry"] for x in cs)
            lot = [x["lot"] for x in cs if x["expiry"] == e][0]
            status = "FIRST DAY" if c.get("start") == nxt else "LIVE"
            rows.append((names.get(ix, ix), bars[-1][4], lot, e, status))
            lines.append("%s %s · lot %s · expiry %s · %s" % (names.get(ix, ix), format(bars[-1][4], ",.2f"), lot, e, status))
        cap = "🔵 Watchlist for %s: %d to watch, alerts from 9:45\n%s" % (nxt.strftime("%a %d %b"), len(rows), FOOT)
        ok = send_photo(watchlist_card(rows, nxt.strftime("%a %d %b %Y")), cap) or send(cap + "\n" + "\n".join(lines))
        print("\n".join(lines))
        print("sent" if ok else "NOT sent")
        sys.exit(0 if ok else 1)
    if "--sample-priority" in sys.argv:  # the PRIORITY mark on range, BE READY, entry and the live board (made-up numbers)
        w = {"day": "SAMPLE", "index": "NIFTY", "status": "waiting", "range_high": 25978.0, "range_low": 25890.0, "step": 50,
             "index_last": 25960.5, "index_last_at": "10:12", "priority": True}
        e = dict(w, status="open", symbol="NIFTY 26000 CE", side="CE", strike=26000, expiry="2026-12-01", lot=65, entry=210.0,
                 entry_at="2026-11-30 10:19", sl_option=165.0, sl_index=25890.0, last=228.0, last_at="2026-11-30 10:30", gross=1170.0,
                 targets=[243.75, 277.5, 311.25], target_hits=[])
        send("SAMPLE (made-up numbers): the gold ⭐ PRIORITY mark. From Monday it appears on the instruments to give "
             "priority to when you can take only 2-3 trades. Take the starred ones in the order they trigger.")
        msgs = dict(messages(w, set()))
        ok = deliver("range", msgs.get("range", ""), w) + deliver("near_high", msgs.get("near_high", ""), w) +             deliver("entry", dict(messages(e, set())).get("entry", ""), e)
        from .telegram_cards import board_card
        rows, lines, total = board_rows([e, dict(w, index="SENSEX", priority=False, range_high=85420.0, range_low=85105.0, index_last=85250.0),
                                         dict(w, index="DLF", priority=True, range_high=815.4, range_low=796.0, index_last=814.1, step=10)])
        ok += send_photo(board_card(rows, "SAMPLE · 10:30", total), "📊 SAMPLE live board" + chr(10) + chr(10).join(lines) + chr(10) + FOOT)
        print("sent %d of 4 priority samples" % ok)
        sys.exit(0 if ok == 4 else 1)
    if "--sample-pick" in sys.argv:      # the 9:45 entry alert of the day's pick (made-up numbers)
        d = {"day": "SAMPLE", "index": "PNB", "range_high": 100.4, "range_low": 98.9, "symbol": "PNB 101 CE", "side": "CE",
             "strike": 101, "expiry": "2026-12-29", "lot": 8000, "entry": 3.2, "entry_at": "2026-12-11 09:49",
             "sl_option": 2.55, "sl_index": 98.9, "status": "open", "take": True, "pick": True, "pick_ok": True,
             "or_rvol": 3.32, "flow": 0.26, "nifty_move": 0.21, "early": True, "targets": [3.52, 3.84, 4.16], "target_hits": [], "last": 3.2,
             "last_at": "2026-12-11 09:49", "gross": 0.0}
        send("SAMPLE (made-up numbers): how the PICK OF THE DAY entry alert looks from 10 Dec. Of the 6 stocks, the first "
             "entry with opening volume above normal and order flow its way. A paper-test marker, not advice.")
        ok = deliver("entry", dict(messages(d, set())).get("entry", ""), d)
        print("sent" if ok else "NOT sent")
        sys.exit(0 if ok else 1)
    if "--sample-instant" in sys.argv:   # the two instant alerts: GET READY (text) and the entry card (made-up numbers)
        w = {"day": "SAMPLE", "index": "NIFTY", "status": "waiting", "range_high": 25978.0, "range_low": 25890.0, "step": 50,
             "index_last": 25960.5, "index_last_at": "10:12"}
        e = dict(w, status="open", symbol="NIFTY 26000 CE", side="CE", strike=26000, expiry="2026-12-01", lot=65, entry=210.0,
                 entry_at="2026-11-27 10:19", sl_option=165.0, sl_index=25890.0, last=210.0, last_at="2026-11-27 10:19", gross=0.0,
                 targets=[243.75, 277.5, 311.25], target_hits=[])
        send("SAMPLE INSTANT ALERTS (made-up numbers): these two come at once; everything else is on the 10-minute live board.")
        m1 = dict(messages(w, set())).get("near_high", "")
        ok = deliver("near_high", m1, w) + deliver("entry", dict(messages(e, set())).get("entry", ""), e)
        print("sent %d of 2 instant samples" % ok)
        sys.exit(0 if ok == 2 else 1)
    if "--board" in sys.argv:          # today's live board for every instrument, computed now from real prices
        import datetime as _dt
        import tempfile
        from . import nifty_orb
        nifty_orb.PICKS = tempfile.mkdtemp()           # compute fresh, do not touch the saved trades
        day = config.today_ist()
        while day.weekday() >= 5:
            day -= _dt.timedelta(days=1)
        docs = []
        if "--preview" in sys.argv:                    # include instruments that have not started yet
            for c in nifty_orb.INDEXES.values():
                c.pop("start", None)
                c["sl_from"] = min(c["sl_from"], day)
            send("PREVIEW: the single live-board card you will get every 10 minutes from 9:50 to 15:20, here with %s's "
                 "real prices for all six (BSE Ltd, Adani Ent, Dixon and PNB start paper trading on 27 Nov)." % day.strftime("%d %b"))
        for ix, c in nifty_orb.INDEXES.items():
            saved = os.path.join(STATE, "option-%s-%s.json" % (c["file"], day))    # the day's real trades, as the live job saved them
            try:
                if os.path.exists(saved):
                    with open(saved, encoding="utf-8") as fh:
                        docs.append(json.load(fh))
                else:
                    docs.append(nifty_orb.run(day, log=lambda *a: None, index=ix))
            except Exception as e:     # noqa: BLE001
                print(ix, e)
        ok = board(docs, force=True)
        print("board", "sent" if ok else "NOT sent", [(d.get("index"), d.get("status")) for d in docs])
        sys.exit(0 if ok else 1)
    if "--reel" in sys.argv:           # the daily reel for the last trading day, computed now from real prices
        import datetime as _dt
        import tempfile
        from . import nifty_orb
        nifty_orb.PICKS = tempfile.mkdtemp()
        day = config.today_ist()
        if _dt.datetime.now(config.IST).time() < _dt.time(15, 20):
            day -= _dt.timedelta(days=1)
        while day.weekday() >= 5:
            day -= _dt.timedelta(days=1)
        note = ""
        if "--preview" in sys.argv:
            for c in nifty_orb.INDEXES.values():
                c.pop("start", None)
                c["sl_from"] = min(c["sl_from"], day)
            note = "PREVIEW with real prices. "
        docs = [nifty_orb.run(day, log=lambda *a: None, index=ix) for ix in nifty_orb.INDEXES]
        if "--no-send" in sys.argv:             # store in the app's Reels list only, no Telegram post
            from . import motion, reel, reels
            out = os.path.join(tempfile.mkdtemp(), "reel-%s.mp4" % day)
            made = motion.make(day, [reel.public(d) for d in docs], out, watch_rows=reel.watchlist_rows(day))
            _r, _l, tot = board_rows([reel.public(d) for d in docs])
            tr = [d for d in docs if d.get("status") in ("open", "closed")]
            ok = reels.publish(day, made, tot, len(tr), sum(1 for d in tr if (d.get("net") or 0) > 0), sum(1 for d in tr if (d.get("net") or 0) <= 0))
            print("reel stored" if ok else "reel NOT stored")
            sys.exit(0 if ok else 1)
        ok = send_reel(day, docs, force=True, note=note)
        print("reel", "sent" if ok else "NOT sent")
        sys.exit(0 if ok else 1)
    if "--sample-targets" in sys.argv:   # entry with T1/T2/T3, the three target-hit cards, a status card (made-up numbers)
        tg = [274.63, 307.25, 339.88]
        hits = [{"t": 1, "at": "10:48", "price": tg[0]}, {"t": 2, "at": "11:52", "price": tg[1]}, {"t": 3, "at": "13:40", "price": tg[2]}]
        b = {"day": "SAMPLE", "index": "NIFTY", "range_high": 25850.5, "range_low": 25760.2, "symbol": "NIFTY 25800 CE",
             "side": "CE", "strike": 25800, "expiry": "2026-12-01", "lot": 65, "entry": 242.0, "entry_at": "2026-11-27 10:19",
             "sl_option": 198.5, "sl_index": 25760.2, "status": "open", "targets": tg}
        docs = [("entry", dict(b, target_hits=[], last=242.0, last_at="2026-11-27 10:19", gross=0.0))]
        docs += [("t%d" % k, dict(b, target_hits=hits[:k], last=tg[k - 1], last_at="2026-11-27 " + hits[k - 1]["at"],
                                  gross=(tg[k - 1] - 242) * 65)) for k in (1, 2, 3)]
        docs.append(("status", dict(b, target_hits=hits[:2], last=318.0, last_at="2026-11-27 12:30", gross=(318 - 242) * 65)))
        send("SAMPLE TARGET ALERTS (made-up numbers): entry with T1/T2/T3, a card when each target is reached, and the "
             "10-minute status with targets marked HIT. The paper trade sells everything at T3, else at the "
             "stop-loss or 15:15.")
        ok = 0
        for ev, d in docs:
            ok += deliver(ev, dict(messages(d, set())).get(ev, ""), d)
        print("sent %d of %d sample target cards" % (ok, len(docs)))
        sys.exit(0 if ok == len(docs) else 1)
    if "--sample" in sys.argv:        # the five alert cards with made-up numbers, marked SAMPLE
        b = {"day": "SAMPLE", "range_high": 25850.5, "range_low": 25760.2, "symbol": "NIFTY 25800 CE", "side": "CE",
             "strike": 25800, "expiry": "2026-12-01", "lot": 65, "entry": 242.0, "entry_at": "2026-11-27 10:19",
             "sl_option": 198.5, "sl_index": 25760.2, "priority": True, "take": True, "vol_ok": True, "vol_ratio": 1.8,
             "targets": [266.2, 290.4, 314.6], "target_hits": []}
        docs = [("range", dict(b, status="waiting")), ("entry", dict(b, status="open", last=242.0, last_at="2026-11-27 10:19", gross=0.0)),
                ("status", dict(b, status="open", last=301.4, last_at="2026-11-27 12:30", gross=(301.4 - 242) * 65,
                                target_hits=[{"t": 1, "at": "11:42", "price": 266.2}, {"t": 2, "at": "12:20", "price": 290.4}])),
                ("exit", dict(b, status="closed", exit=314.6, exit_at="2026-11-27 12:48", why="Target T3", net=4633.6,
                              charges=85.4, last=314.6, last_at="2026-11-27 12:48", gross=4719.0,
                              target_hits=[{"t": 1, "at": "11:42", "price": 266.2}, {"t": 2, "at": "12:20", "price": 290.4},
                                           {"t": 3, "at": "12:48", "price": 314.6}])),
                ("no trade", dict(b, status="no trade", note="No breakout of the 9:15-9:45 range by 13:00"))]
        send("SAMPLE ALERTS (made-up numbers): how each option message looks now. Targets T1 +10%, T2 +20%, T3 +30% "
             "on every instrument; the whole lot is sold at T3, else the stop-loss or 15:15. TAKE = one of the day's first 3 entries.")
        ok = 0
        for ev, d in docs:
            msg = dict(messages(d, set())).get(ev, "")
            ok += deliver(ev, msg, d)
        print("sent %d of %d sample cards" % (ok, len(docs)))
        sys.exit(0 if ok == len(docs) else 1)
