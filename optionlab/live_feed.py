"""Upstox Market Data Feed V3 through Upstox's official Python SDK (pip install upstox-python-sdk): tick-by-tick
last prices for the phone engine's instant exit alerts. Uses the read-only analytics token (UPSTOX_ANALYTICS_TOKEN).

  python -m optionlab.live_feed [seconds]    connect, watch NIFTY and SENSEX, print what arrives (a test)
"""
import os
import sys
import threading
import time


class Watcher(threading.Thread):
    """One feed connection while there is something to watch: on_price(key, price) for every tick. watch(keys)
    changes the list at any time; an empty list closes the connection (no battery or data used)."""

    def __init__(self, token, on_price, log=print):
        super().__init__(daemon=True)
        self.token, self.on_price, self.log = token, on_price, log
        self.want, self.extra, self.last, self.lock = set(), set(), {}, threading.Lock()
        self.tick_at, self.opened_at, self.reset = {}, None, False
        self.trade_at = {}                       # key -> time of its last trade (a new subscription first sends an old price)

    def watch(self, keys):
        with self.lock:
            self.want = set(keys)

    def quiet(self, key):
        """Seconds since `key`'s last tick (or since connecting, if none yet); None while not connected."""
        if self.opened_at is None:
            return None
        return round(time.time() - max(self.tick_at.get(key, 0.0), self.opened_at))

    def reconnect(self):
        """Close and reopen the connection on the next loop (the stale-feed watchdog)."""
        self.reset = True

    def ltp(self, key, wait=8.0, since=None):
        """A fresh last traded price of one instrument, subscribing to it for the moment (None: no tick within `wait` s).
        since (epoch seconds): only a price whose trade is not older than this."""
        with self.lock:
            self.last.pop(key, None)
            self.extra.add(key)
        try:
            end = time.time() + wait
            while time.time() < end:
                if key in self.last and (since is None or self.trade_at.get(key, 0) >= since):
                    return self.last[key]
                time.sleep(0.2)
            return None
        finally:
            with self.lock:
                self.extra.discard(key)

    def _message(self, m):
        for k, v in ((m or {}).get("feeds") or {}).items():
            c = (v or {}).get("ltpc") or {}
            ltp = c.get("ltp")
            if ltp is not None:
                self.trade_at[k] = float(c.get("ltt") or 0) / 1000
                self.last[k], self.tick_at[k] = float(ltp), time.time()
                self.on_price(k, float(ltp))

    def _open(self, keys):
        import upstox_client
        cfg = upstox_client.Configuration()
        cfg.access_token = self.token
        s = upstox_client.MarketDataStreamerV3(upstox_client.ApiClient(cfg), sorted(keys), "ltpc")
        s.on("open", lambda: self.log("live feed: connected"))
        s.on("message", self._message)
        s.on("error", lambda e: self.log("live feed error: %s" % str(e)[:160]))
        s.on("close", lambda *a: self.log("live feed: closed"))
        if hasattr(s, "auto_reconnect"):
            s.auto_reconnect(True, 10, 1000)           # every 10 s after a network drop, all day
        threading.Thread(target=s.connect, daemon=True).start()
        return s

    def run(self):
        s, have = None, set()
        while True:
            with self.lock:
                want = self.want | self.extra
            try:
                if self.reset:
                    self.reset = False
                    if s is not None:
                        s.disconnect()
                        s, have, self.opened_at = None, set(), None
                        self.log("live feed: reconnecting (stale)")
                if want and s is None:
                    s, have, self.opened_at = self._open(want), set(want), time.time()
                elif want - have:
                    s.subscribe(sorted(want - have), "ltpc")
                    have |= want
                elif not want and s is not None:
                    s.disconnect()
                    s, have, self.opened_at = None, set(), None
                    self.log("live feed: nothing to watch, disconnected")
            except Exception as e:     # noqa: BLE001  (not connected yet, SDK hiccup: try again next second)
                self.log("live feed: %s: %s" % (type(e).__name__, str(e)[:160]))
                time.sleep(5)
            time.sleep(1)


if __name__ == "__main__":
    tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "")
    if not tok:
        sys.exit("UPSTOX_ANALYTICS_TOKEN is not set")
    seen = {}
    w = Watcher(tok, lambda k, p: seen.__setitem__(k, (seen.get(k, (0,))[0] + 1, p)))
    w.watch({"NSE_INDEX|Nifty 50", "BSE_INDEX|SENSEX"})
    w.start()
    time.sleep(int(sys.argv[1]) if len(sys.argv) > 1 else 20)
    print("ticks:", {k: "%d ticks, last %.2f" % v for k, v in seen.items()} or "none (normal outside 9:15-15:30)")
