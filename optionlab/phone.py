"""Real-time Telegram alerts from an Android phone (Termux): the cloud live job's rules, checked 2 seconds after
every minute starts (or as soon as Upstox has the candle, up to second 30), over the phone's own internet (Upstox blocks GitHub's servers since 15 Dec 2026).

  python -m optionlab.phone            send the alerts (pick of the day + fake breakout), 9:15-15:21 IST
  python -m optionlab.phone --shadow   send nothing: log each alert it WOULD send, with the time (test day)
  python -m optionlab.phone --force    run on a weekend too (a quick test: only the start-up and one check)

Needs NSEWH_DATA set to a folder outside this repo (its own trades and alerts-sent lists live there), and
TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID in the phone's environment (not for --shadow). Standard library + Pillow
only. Paper trading only: it never places an order.
"""
import datetime as dt
import glob
import os
import shutil
import sys
import time

from warehouse import config

from . import fake_bo, nifty_orb, pick_alerts, telegram_alerts as tg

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


def shadow():
    """Log what would go to Telegram instead of sending it (the same pick-only filter as tg.send)."""
    def send(text, pick=False, silent=False):
        if pick or not tg.PICK_ONLY:
            log("WOULD SEND: " + text.splitlines()[0])
        return True

    def send_photo(png, caption, pick=False, silent=False):
        if pick or not tg.PICK_ONLY:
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


def check(now):
    """One pass: the fake breakout on 5-minute marks (first: it is the one waiting on a new candle), then every
    instrument's breakout rule and the pick-of-the-day feed."""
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
    nifty_orb.mark_pick(docs)
    try:
        pick_alerts.update(docs, log=log)
    except Exception as e:     # noqa: BLE001
        log("pick feed: %s" % e)
    return docs


def delay_note(delays):
    got = sorted(d for d in delays if d is not None)
    if not got:
        return ""
    return " · candle in after %ds median, %ds slowest, %d missing by :30" % (got[len(got) // 2], got[-1], len(delays) - len(got))


assert delay_note([2, 4, None, 6]) == " · candle in after 4s median, 6s slowest, 1 missing by :30"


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
    last_alive, delays = None, []
    while True:
        now = dt.datetime.now(config.IST)
        if now.time() >= STOP or "--force" in argv and last_alive:
            return log("done for today")
        nxt = (now + dt.timedelta(minutes=1)).replace(second=2, microsecond=0)
        if now.time() >= dt.time(9, 15) or "--force" in argv:
            if now.time() >= dt.time(9, 16):          # wait (up to second 30) for Upstox to publish the minute that just ended
                delays.append(candle_delay(now))
            t0 = time.time()
            docs = check(now)
            if last_alive is None or (now - last_alive).total_seconds() >= 600:
                last_alive = now
                log("alive · %s · check took %.1fs" % (", ".join("%s %s" % (d.get("index"), d.get("status")) for d in docs
                                                                if d.get("status") not in ("waiting", "not started")) or "all waiting",
                                                       time.time() - t0) + delay_note(delays))
        time.sleep(max(0.5, (nxt - dt.datetime.now(config.IST)).total_seconds()))


if __name__ == "__main__":
    main(sys.argv[1:])
