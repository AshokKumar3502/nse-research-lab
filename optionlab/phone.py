"""Real-time Telegram alerts from an Android phone (Termux): the cloud live job's rules, checked 2 seconds after
every minute starts (or as soon as Upstox has the candle, up to second 30), over the phone's own internet (Upstox blocks GitHub's servers since 15 Dec 2026).

  python -m optionlab.phone            send the alerts (pick of the day + fake breakout), 9:15-15:21 IST
  python -m optionlab.phone --shadow   send nothing: log each alert it WOULD send, with the time (test day)
  python -m optionlab.phone --force    run on a weekend too (a quick test: only the start-up and one check)

Needs NSEWH_DATA set to a folder outside this repo (its own trades and alerts-sent lists live there), and
TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID in the phone's environment (not for --shadow). With UPSTOX_ANALYTICS_TOKEN
too, an open trade's stop-loss / target touch is alerted within a second from Upstox's live feed (optionlab/live_feed.py)
instead of after the minute (needs upstox-python-sdk). Otherwise standard library + Pillow only. Paper trading only: it never places an order.
"""
import datetime as dt
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

from warehouse import config

from . import extra_checks, fake_bo, nifty_orb, pick_alerts, plain_bo, seller_pov, telegram_alerts as tg

STOP = dt.time(15, 21)


def log(msg):
    print("[%s] %s" % (dt.datetime.now(config.IST).strftime("%H:%M:%S"), msg), flush=True)


def seed(day):
    """The cloud's saved trades (range-width history, this month's picks) from the repo's state/ into the phone's
    data folder, and today's contract lists, so the first entry is not slowed by the download."""
    os.makedirs(nifty_orb.PICKS, exist_ok=True)
    for p in glob.glob(os.path.join(config.ROOT, "state", "picks", "*.json")):
        n = os.path.basename(p)
        if str(day) not in n and not n.startswith("telegram"):      # today's trades are the phone's own
            shutil.copy2(p, os.path.join(nifty_orb.PICKS, n))
    for ix in nifty_orb.INDEXES:
        try:
            nifty_orb.contracts(day, ix)
        except Exception as e:     # noqa: BLE001
            log("contracts %s: %s" % (ix, e))
    threading.Thread(target=warm, args=(day,), daemon=True).start()
    on = {ix for ix, c in {**nifty_orb.C3_EXTRA, **nifty_orb.INDEXES}.items() if ix not in plain_bo.C3_SKIP and "end" not in c}
    threading.Thread(target=extra_checks.load_oi, args=(day, on, log), daemon=True).start()       # its own thread: it retries for 10 minutes


def warm(day):
    """In the background: the extra stocks' contract lists and every Telegram stock's 3-month history, so a breakout does not wait for them."""
    extra_checks.warm(day, {ix: c["key"] for ix, c in {**nifty_orb.C3_EXTRA, **nifty_orb.INDEXES}.items()
                            if ix not in plain_bo.C3_SKIP and "end" not in c}, log)
    for ix, c in {**nifty_orb.C3_EXTRA, **nifty_orb.INDEXES}.items():
        try:
            if ix in nifty_orb.C3_EXTRA:
                nifty_orb.contracts(day, ix)
            if ix not in plain_bo.C3_SKIP and "end" not in c and len(plain_bo.history(c["key"], day)) < 40:
                plain_bo._HIST.pop((c["key"], day), None)          # a call failed: load it again at the breakout
        except Exception as e:     # noqa: BLE001
            log("warm-up %s: %s" % (ix, e))
    log("warm-up done")


def shadow():
    """Log what would go to Telegram instead of sending it (the same pick-only filter as tg.send)."""
    def send(text, pick=False, silent=False):
        if not tg.muted(pick):
            log("WOULD SEND: " + text.splitlines()[0])
        return True

    def send_photo(png, caption, pick=False, silent=False):
        if not tg.muted(pick):
            log("WOULD SEND card: " + caption.splitlines()[0])
        return True
    tg.send, tg.send_photo = send, send_photo
    os.environ["TELEGRAM_BOT_TOKEN"] = os.environ["TELEGRAM_CHAT_ID"] = "shadow"     # so the alert code runs


def fresh(now):
    """True when Upstox already has the minute that just ended (NIFTY as the sample; stocks can skip quiet minutes)."""
    want = now.replace(second=0, microsecond=0, tzinfo=None) - dt.timedelta(minutes=1)
    try:
        return any(b[0] == want for b in nifty_orb.candles(nifty_orb.INDEX_KEY, now.date()))
    except Exception:     # noqa: BLE001  (network blip: check anyway)
        return True


def candle_delay(now):
    """Seconds after the minute's end until Upstox has its candle, looking every 2 s up to second 30 (None: still
    missing; the check then runs on what there is)."""
    while not fresh(now):
        if dt.datetime.now(config.IST).second >= 30:
            return None
        time.sleep(2)
    return dt.datetime.now(config.IST).second


def check(now, follow=lambda docs: None):
    """One pass: the 3-minute confirm trades first (the only Telegram alerts), then the fake breakout on 5-minute marks, every
    instrument's breakout rule and the pick-of-the-day feed. follow(docs): point the live feed at the open trades' levels."""
    def plain(docs, fast):
        try:
            return plain_bo.check(docs, log=log, fast=fast)
        except Exception as e:     # noqa: BLE001
            log("plain breakout: %s" % e)
            return {}
        finally:
            follow(docs)

    def seller():                                # the seller point-of-view trades; True: a candle it needs is not in yet
        try:
            late = seller_pov.check(dt.datetime.now(config.IST).replace(tzinfo=None), log)
            if seller_pov.open_now(now.date()):
                follow([])                       # the live feed watches its stop from now on
            return late
        except Exception as e:     # noqa: BLE001
            log("seller pov: %s" % e)
            return False
    plain([], True)
    again = seller()
    if now.minute % 5 == 0:
        for ix in fake_bo.SET:
            try:
                fake_bo.alerts(fake_bo.run(index=ix, log=log), log=log)
            except Exception as e:     # noqa: BLE001
                log("fake breakout %s: %s" % (ix, e))
    docs = []
    for ix in nifty_orb.INDEXES:
        try:
            docs.append(nifty_orb.run(log=lambda *a: None, index=ix))
        except Exception as e:     # noqa: BLE001  (one instrument or a network blip must not stop the rest)
            log("%s: %s" % (ix, e))
    publish(docs)
    # 17 Dec: GODREJPROP confirmed at the 9:53 close but its BUY went at 9:56:18 - a stock's own candle (or the option's
    # first trade) can reach Upstox after NIFTY's. Look again every 3 s until second 45 instead of a whole minute later.
    pdoc = plain(docs, False)
    late = lagging(docs, now)
    while (late or plain_bo.lagging(pdoc, now.replace(tzinfo=None))) and dt.datetime.now(config.IST).second < 45:
        time.sleep(3)
        pdoc = plain(docs, True)
        moved = []
        for i, d in enumerate(docs):
            if d.get("index") in late:
                try:
                    docs[i] = nifty_orb.run(log=lambda *a: None, index=d["index"])
                except Exception as e:     # noqa: BLE001
                    log("%s: %s" % (d["index"], e))
                if docs[i].get("status") != "waiting":
                    moved.append("%s %s" % (d["index"], docs[i].get("status")))
        if moved:
            log("late candle: %s at :%02d" % (", ".join(moved), dt.datetime.now(config.IST).second))
            publish(docs)
        late = lagging(docs, now)
        if moved:
            plain(docs, False)
    if again:
        seller()
    return docs


def publish(docs):
    nifty_orb.mark_pick(docs)
    try:
        nifty_orb.review(docs)                    # after 15:16: what the 5-min exits / NIFTY skips would have done
    except Exception as e:     # noqa: BLE001
        log("review: %s" % e)
    try:
        pick_alerts.update(docs, log=log)
    except Exception as e:     # noqa: BLE001
        log("pick feed: %s" % e)


def lagging(docs, now):
    """Instruments still waiting whose own candle for the minute that just ended is not in yet, or whose breakout waits
    on the option's first trade. (index_last_at is set from 9:45, so the range minutes never retry.)"""
    hhmm = now.strftime("%H:%M")
    return {d["index"] for d in docs if d.get("status") == "waiting" and d.get("index_last_at")
            and (d["index_last_at"] < hhmm or d.get("note") == "No option trade yet after the signal")}


assert lagging([{"index": "A", "status": "waiting", "index_last_at": "09:53"}, {"index": "B", "status": "waiting", "index_last_at": "09:54"},
                {"index": "C", "status": "open", "index_last_at": "09:53"}, {"index": "D", "status": "waiting"},
                {"index": "E", "status": "waiting", "index_last_at": "09:54", "note": "No option trade yet after the signal"}],
               dt.datetime(2026, 12, 17, 9, 54, 10)) == {"A", "E"}


# STALE-FEED WATCHDOG (user's choice, 17 Dec 2026): a "FEED STALE" Telegram alert when Upstox's 1-minute candles miss
# STALE_MISSES minutes in a row (not in by second 30), or the live feed (while connected) has had no NIFTY tick for
# STALE_FEED_SEC seconds - then the feed reconnects. At most one alert per STALE_COOLDOWN seconds.
STALE_MISSES, STALE_FEED_SEC, STALE_COOLDOWN, SLOW_CHECK = 2, 90, 900, 45


def online():
    """False when the phone cannot even look up Upstox (18 Dec 12:02-13:31: "[Errno 7] No address associated with
    hostname" on every call = no internet / DNS on the phone, not Upstox)."""
    try:
        socket.getaddrinfo("api.upstox.com", 443)
        return True
    except OSError:
        return False


def offline_note(since, now):
    """The message for when the internet comes back after a gap of 2+ minutes (None: too short to matter)."""
    if since is None or (now - since).total_seconds() < 120:
        return None
    return ("⚠️ PHONE WAS OFFLINE %s–%s · no internet or DNS on the phone\n"
            "Alerts in that window were missed or are late. Check the app for what happened.\n%s"
            % (since.strftime("%H:%M"), now.strftime("%H:%M"), pick_alerts.FOOT))


_t = dt.datetime(2026, 12, 18, 12, 2)
assert offline_note(None, _t) is None and offline_note(_t, _t + dt.timedelta(minutes=1)) is None
assert "12:02–13:31" in offline_note(_t, _t.replace(hour=13, minute=31))


def stale_reason(misses, feed_quiet, took=0.0):
    """Why the data looks stale now (None: fine). misses = candles missed in a row; feed_quiet = s since NIFTY's last tick."""
    if took > SLOW_CHECK:
        return "the last check took %d s (slow internet or Upstox)" % took
    if misses >= STALE_MISSES:
        return "Upstox 1-minute candles: the last %d minutes did not arrive by second 30" % misses
    if feed_quiet is not None and feed_quiet > STALE_FEED_SEC:
        return "live feed: no NIFTY tick for %d s, reconnecting" % feed_quiet
    return None


assert stale_reason(1, 30) is None and "took 60" in stale_reason(0, None, 60) and stale_reason(2, None).startswith("Upstox") and "reconnecting" in stale_reason(0, 120)


def delay_note(delays):
    got = sorted(d for d in delays if d is not None)
    if not got:
        return ""
    return " · candle in after %ds median, %ds slowest, %d missing by :30" % (got[len(got) // 2], got[-1], len(delays) - len(got))


assert delay_note([2, 4, None, 6]) == " · candle in after 4s median, 6s slowest, 1 missing by :30"


class Exits:
    """Instant exit alerts from the live feed: the moment an open pick's option touches its stop-loss or T3, or the
    index touches an open fake-breakout trade's stop or target, or an open plain-breakout position hits its SL or T3. One Telegram text each; the CLOSED card still follows
    after the minute, and the trade's record does not change."""

    def __init__(self, day):
        self.day, self.p = day, os.path.join(tg.STATE, "telegram-fast-%s.json" % day)
        try:
            with open(self.p, encoding="utf-8") as fh:
                self.sent = set(json.load(fh))
        except (OSError, ValueError):
            self.sent = set()
        self.levels, self.lock = [], threading.Lock()

    def update(self, docs):
        """The levels to watch after a minute check -> the instrument keys the feed must follow."""
        lv = []
        for pk, _ in pick_alerts._picks(docs):
            if pk.get("status") != "open" or not pk.get("key"):
                continue
            k = "%s:%s" % (pk["index"], pk["entry_at"])
            if pk.get("sl_option"):
                lv.append(("sl:" + k, pk["key"], "below", pk["sl_option"],
                           "🔴 STOP-LOSS HIT NOW · %s at ₹{px:.2f} (stop ₹%s)" % (pk["symbol"], pk["sl_option"])))
            if pk.get("targets"):
                lv.append(("t3:" + k, pk["key"], "above", pk["targets"][-1],
                           "🎯 T3 TARGET HIT NOW · %s at ₹{px:.2f} (target ₹%s)" % (pk["symbol"], pk["targets"][-1])))
        for ix in fake_bo.SET:
            try:
                with open(fake_bo._path(ix, self.day), encoding="utf-8") as fh:
                    d = json.load(fh)
            except (OSError, ValueError):
                continue
            for t in d.get("trades", []):
                if t.get("status") != "open":
                    continue
                up, k = t["side"] == "CE", "%s:%s:%s" % (ix, t["entry_at"], t["side"])
                ixkey = nifty_orb.INDEXES[ix]["key"]
                lv.append(("fbsl:" + k, ixkey, "below" if up else "above", t["stop"],
                           "🔴 FAKE BREAKOUT STOP HIT NOW · %s at {px:,.2f} (stop %s) · %s" % (ix, t["stop"], t["symbol"])))
                lv.append(("fbtg:" + k, ixkey, "above" if up else "below", t["target"],
                           "🎯 FAKE BREAKOUT TARGET HIT NOW · %s at {px:,.2f} (target %s) · %s" % (ix, t["target"], t["symbol"])))
        try:                                     # plain breakout positions (optionlab/plain_bo.py): option SL / T3, or the
            with open(plain_bo._path(self.day), encoding="utf-8") as fh:            # underlying stop when there is no option SL
                pdoc = json.load(fh)
        except (OSError, ValueError):
            pdoc = {}
        for ix, sg in pdoc.items():
            p = sg.get("pos") or {}
            if p.get("status") != "open" or not p.get("key"):
                continue
            k = "%s:%s" % (ix, p["entry_at"])
            if p.get("sl") is not None:
                lv.append(("pbsl:" + k, p["key"], "below", p["sl"],
                           "🔴 PLAIN BREAKOUT STOP HIT NOW · %s at ₹{px:.2f} (stop ₹%s)" % (p["symbol"], p["sl"])))
            elif ix in nifty_orb.INDEXES:
                up = sg.get("side") == "CE"
                lv.append(("pbsl:" + k, nifty_orb.INDEXES[ix]["key"], "below" if up else "above", p["sl_under"],
                           "🔴 PLAIN BREAKOUT STOP HIT NOW · %s at {px:,.2f} (back past %s) · %s" % (ix, p["sl_under"], p["symbol"])))
            lv.append(("pbt3:" + k, p["key"], "above", p["targets"][-1],
                       "🎯 PLAIN BREAKOUT T3 HIT NOW · %s at ₹{px:.2f} (target ₹%s)" % (p["symbol"], p["targets"][-1])))
        if tg.muted(True):
            lv = []                              # those alerts are off: only the 3-minute confirm trade below
        for ix, sg in pdoc.items():
            c = sg.get("c3") or {}
            p = c.get("pos") or {}
            if p.get("status") == "open" and not c.get("quiet"):
                k = "%s:%s" % (ix, p["entry_at"])
                lv.append(("c3sl:" + k, p["key"], "below", p["sl"], "🔴 STOP-LOSS HIT NOW · SELL %s at ₹{px:.2f} (stop ₹%s)" % (p["symbol"], p["sl"])))
                lv.append(("c3t1:" + k, p["key"], "above", p["targets"][0], "🟢 TARGET 1 HIT NOW · SELL ALL %s at ₹{px:.2f} (target ₹%s)" % (p["symbol"], p["targets"][0])))
        lv += seller_pov.levels(self.day)
        with self.lock:
            self.levels = [x for x in lv if x[0] not in self.sent]
            return {x[1] for x in self.levels}

    def on_price(self, key, px):
        with self.lock:
            hit = [x for x in self.levels if x[1] == key and (px <= x[3] if x[2] == "below" else px >= x[3])]
            if not hit:
                return
            self.levels = [x for x in self.levels if x not in hit]
            self.sent |= {x[0] for x in hit}
            os.makedirs(os.path.dirname(self.p), exist_ok=True)
            with open(self.p, "w", encoding="utf-8") as fh:
                json.dump(sorted(self.sent), fh)
        at = dt.datetime.now(config.IST).strftime("%H:%M:%S")
        for x in hit:
            tg.send("%s · %s\nThe CLOSED card follows after the minute.\n%s" % (x[4].format(px=px), at, pick_alerts.FOOT),
                    pick=tg.C3 if x[0].startswith("c3") else tg.SP if x[0].startswith("sp:") else True)
            log("instant exit alert: %s at %s" % (x[0], px))


class Entries:
    """Instant BUY (user's choice, 29 Dec 2026): while a 3-minute confirm waits, the live feed follows the instrument, and the first
    price past the 3 candles' high / low decides at once instead of after the minute. The third candle is followed from the live
    prices, Upstox publishes it 5-30 s late. The minute check stays the backup."""
    GAP, MARGIN = 10, 0.0002       # own third candle: no silence over GAP s; price must pass its level by MARGIN (a tick can be missed)

    def __init__(self, day, feed, bought):
        self.day, self.feed, self.bought = day, feed, bought
        self.soon, self.own = {}, set()      # key -> (index, record) with 2 of the 3 candles in; keys whose third was judged here
        self.armed, self.keys, self.busy, self.ticks, self.lock = {}, set(), set(), {}, threading.Lock()

    def update(self):
        """After a minute check: what to follow -> the instrument keys the feed needs."""
        doc = plain_bo.load(self.day)
        armed, soon, keys, ixs = {}, {}, set(), {**nifty_orb.C3_EXTRA, **nifty_orb.INDEXES}
        if self._now().time() < nifty_orb.LAST_ENTRY:
            for ix, s in doc.items():
                c = s.get("c3") or {}
                if c.get("state") == "wait" and c.get("opt") and not c.get("quiet") and ix in ixs:
                    k = ixs[ix]["key"]
                    keys |= {k, c["opt"]["key"]}
                    if "hi" in c:
                        armed[k] = (ix, s)
                    elif "two" in c and ix not in self.busy:
                        soon[k] = (ix, s)
        with self.lock:
            armed.update({k: self.armed[k] for k in soon if k in self.own and k in self.armed})     # its candle is still not published
            self.soon = {k: v for k, v in soon.items() if k not in self.own}
            self.armed, self.keys = {k: v for k, v in armed.items() if v[0] not in self.busy}, keys
            for k, (ix, s) in [x for x in self.armed.items() if x[0] not in soon]:      # prices since the last candle seen, before the levels were known
                since = plain_bo._at(self.day, s["c3"]["seen"]).replace(tzinfo=config.IST).timestamp() + 60
                for t, px in self.ticks.get(k, []):
                    if t >= since and self._price(k, px):
                        break
        return keys

    def _now(self):
        return dt.datetime.now(config.IST)

    def on_price(self, key, px):
        with self.lock:
            if key not in self.keys:
                return
            t, traded = self._now().timestamp(), self.feed.trade_at.get(key, 0)
            t = traded if 0 <= t - traded < 5 else t          # the exchange's own time decides which candle a price belongs to
            self.ticks[key] = [x for x in self.ticks.get(key, []) if x[0] > t - 150] + [(t, px)]
            if key in self.soon:
                self._third(key, t)
            self._price(key, px)

    def _third(self, key, t):
        """The third candle has ended but is not published yet: its high / low from the live prices, if none can be missing."""
        ix, s = self.soon[key]
        a = plain_bo._at(self.day, s["at"]).replace(tzinfo=config.IST).timestamp() + 180
        if t < a + 60:
            return
        del self.soon[key]
        self.own.add(key)
        x = self.ticks[key]
        ts = [a] + [u for u, _ in x if a < u < a + 60] + [a + 60]
        px = [p for u, p in x if a <= u < a + 60]
        if not px or x[0][0] > a or max(v - u for u, v in zip(ts, ts[1:])) > self.GAP:
            return                                # not followed without a break: wait for the candle
        hi, lo = max(px + [s["c3"]["two"][0]]), min(px + [s["c3"]["two"][1]])
        self.armed[key] = (ix, dict(s, c3=dict(s["c3"], hi=hi * (1 + self.MARGIN), lo=lo * (1 - self.MARGIN))))

    def _price(self, key, px):
        if key not in self.armed:
            return False
        ix, s = self.armed[key]
        up, dn = px > s["c3"]["hi"], px < s["c3"]["lo"]
        if not (up or dn):
            return False
        del self.armed[key]                       # re-armed by the next minute check if its candle does not agree
        if up == (s["side"] == "CE") and self._now().time() < nifty_orb.LAST_ENTRY:
            self.busy.add(ix)
            threading.Thread(target=self._buy, args=(ix, s, px), daemon=True).start()      # never block the feed's own thread
        return True

    def _buy(self, ix, s, px):
        try:
            k, t = s["c3"]["opt"]["key"], time.time()
            while time.time() < t + 2 and self.feed.trade_at.get(k, 0) < t - 1:            # a trade after the break, if one comes
                time.sleep(0.1)
            opx = self.feed.last.get(k)
            if opx is None or time.time() - self.feed.trade_at.get(k, 0) > 60:
                return log("instant BUY %s: its option has no trade in the last minute, left to the minute check" % ix)
            log("live break %s at %s" % (ix, px))
            f = plain_bo.c3_instant(self.day, ix, s, opx, px, self._now(), log)
            if f:
                self.bought()
                if f["sent"]:
                    plain_bo.c3_card(ix, s, f)
        except Exception as e:     # noqa: BLE001 - the minute check is the backup
            log("instant BUY %s: %s" % (ix, e))
        finally:
            with self.lock:
                self.busy.discard(ix)


def record_flow(day):
    """Start the order flow recorder (optionlab/flow_recorder.py) as its own process; it never stops or slows the alerts."""
    try:
        with open(os.path.join(config.DATA, "flow-%s.log" % day), "a") as fh:
            subprocess.Popen([sys.executable, "-m", "optionlab.flow_recorder"], stdout=fh, stderr=fh, cwd=config.ROOT)
        log("order flow recorder started")
    except Exception as e:     # noqa: BLE001
        log("order flow recorder: %s" % e)


def running_note(now, prices):
    """The one daily "phone is running" message (user's choice, 29 Dec 2026): 9:16, or at a later start. Once a day, also
    after a restart; not delivered = tried again next minute."""
    p = os.path.join(tg.STATE, "telegram-running-%s" % now.date())
    if os.path.exists(p):
        return
    text = ("✅ PHONE IS RUNNING · %s · prices arriving\n" if prices else
            "⚠️ PHONE IS RUNNING · %s · but no new prices yet (holiday, internet or Upstox)\n") % now.strftime("%H:%M")
    if tg.send(text + "Every BUY that passes the checks is sent, 9:50 to about 13:00: about 3 a week, some days several.\n"
               "Also SELLER POV on NIFTY and SENSEX, 9:50 to 14:30, one trade a day each at most. No alert = no trade.", pick=tg.C3):
        os.makedirs(tg.STATE, exist_ok=True)
        open(p, "w").close()


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if os.path.abspath(config.DATA).startswith(os.path.abspath(config.ROOT)):
        sys.exit("Set NSEWH_DATA to a folder outside the repo first (see docs/PHONE.md)")
    is_shadow = "--shadow" in argv
    if is_shadow:
        shadow()
    elif not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        sys.exit("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are not set (or run with --shadow)")
    tg.STATE = os.path.join(config.DATA, "telegram-shadow" if is_shadow else "telegram")     # alerts already sent
    day = config.today_ist()
    if day.weekday() >= 5 and "--force" not in argv:
        return log("weekend: nothing to do")
    log("phone alerts %sfor %s: getting ready" % ("(SHADOW: nothing is sent) " if is_shadow else "", day))
    seed(day)
    exits, feed, entries = Exits(day), None, None
    if os.environ.get("UPSTOX_ANALYTICS_TOKEN"):
        from .live_feed import Watcher
        feed = Watcher(os.environ["UPSTOX_ANALYTICS_TOKEN"], lambda k, px: (exits.on_price(k, px), entries.on_price(k, px)), log)

        def bought():                            # record the instant BUY, then follow its stop and target
            plain_bo.check([], log=log, fast=True)
            follow([])
        entries = Entries(day, feed, bought)
        feed.start()
        nifty_orb.LIVE_PRICE = feed.ltp          # BUY at the confirm, at the option's live price
        if not is_shadow and "--force" not in argv:
            record_flow(day)
    else:
        log("no UPSTOX_ANALYTICS_TOKEN: exit alerts come after the minute")
    seen = []

    def follow(docs):
        if docs:
            seen[:] = docs
        if feed:
            keys = exits.update(seen) | entries.update()
            feed.watch(keys | {nifty_orb.INDEX_KEY} if keys else keys)     # connects only while a trade is open; NIFTY = heartbeat

    def warn(text):                              # feed / internet warnings: on Telegram only while a confirm trade is open
        tg.send(text, pick=tg.C3 if plain_bo.c3_open(day) or seller_pov.open_now(day) else True)

    last_alive, delays, misses, alerted, offline_since = None, [], 0, 0.0, None
    while True:
        now = dt.datetime.now(config.IST)
        if now.time() >= STOP or "--force" in argv and last_alive:
            return log("done for today")
        nxt = (now + dt.timedelta(minutes=1)).replace(second=2, microsecond=0)
        if now.time() >= dt.time(9, 15) and not online():   # no internet: every call would fail, and so would a warning
            if offline_since is None:
                offline_since = now
                log("OFFLINE: the phone cannot reach the internet; waiting")
            time.sleep(max(0.5, (nxt - dt.datetime.now(config.IST)).total_seconds()))
            continue
        if offline_since is not None:
            note, offline_since = offline_note(offline_since, now), None
            log("back online" + (": sending the offline notice" if note else ""))
            if note:
                try:
                    warn(note)
                except Exception as e:     # noqa: BLE001
                    log("offline notice: %s" % e)
        if now.time() >= dt.time(9, 15) or "--force" in argv:
            if now.time() >= dt.time(9, 16):          # wait (up to second 30) for Upstox to publish the minute that just ended
                delays.append(candle_delay(now))
                misses = misses + 1 if delays[-1] is None else 0
                try:
                    running_note(now, delays[-1] is not None)
                except Exception as e:     # noqa: BLE001 - never stop the loop for this message
                    log("running note: %s" % e)
            t0 = time.time()
            docs = check(now, follow)
            why = stale_reason(misses, feed.quiet(nifty_orb.INDEX_KEY) if feed else None, time.time() - t0) if now.time() < dt.time(15, 30) else None
            if why and time.time() - alerted >= STALE_COOLDOWN:
                alerted = time.time()
                log("FEED STALE: " + why)
                try:
                    warn("⚠️ FEED STALE · %s · %s\nAlerts may be late until it recovers.\n%s" % (now.strftime("%H:%M"), why, pick_alerts.FOOT))
                except Exception as e:     # noqa: BLE001
                    log("stale alert: %s" % e)
                if feed and "live feed" in why:
                    feed.reconnect()
            if last_alive is None or (now - last_alive).total_seconds() >= 600:
                last_alive = now
                log("alive · %s · check took %.1fs" % (", ".join("%s %s" % (d.get("index"), d.get("status")) for d in docs
                                                                if d.get("status") not in ("waiting", "not started")) or "all waiting",
                                                       time.time() - t0) + delay_note(delays))
        time.sleep(max(0.5, (nxt - dt.datetime.now(config.IST)).total_seconds()))


if __name__ == "__main__":
    main(sys.argv[1:])
