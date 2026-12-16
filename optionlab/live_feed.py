"""Upstox Market Data Feed V3 with the standard library only (no SDK, no protobuf package): tick-by-tick last
prices for the phone engine's instant exit alerts. Uses the read-only analytics token (UPSTOX_ANALYTICS_TOKEN).

  python -m optionlab.live_feed [seconds]    connect, watch NIFTY and SENSEX, print what arrives (a test)
"""
import base64
import hashlib
import json
import os
import select
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid

AUTH = "https://api.upstox.com/v3/feed/market-data-feed/authorize"
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"          # RFC 6455


def authorize(token):
    """The one-time socket address for this connection."""
    req = urllib.request.Request(AUTH, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)["data"]["authorized_redirect_uri"]


class Socket:
    """A minimal websocket client (RFC 6455): wss/ws, masked frames out, whole messages in, pings answered."""

    def __init__(self, url, timeout=30):
        u = urllib.parse.urlsplit(url)
        raw = socket.create_connection((u.hostname, u.port or (443 if u.scheme == "wss" else 80)), timeout)
        self.s = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname) if u.scheme == "wss" else raw
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                        % ((u.path or "/") + ("?" + u.query if u.query else ""), u.hostname, key)).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            c = self.s.recv(1)
            if not c:
                raise OSError("websocket handshake: connection closed")
            head += c
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise OSError("websocket handshake: " + head.split(b"\r\n")[0].decode("latin-1"))
        if base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()) not in head:
            raise OSError("websocket handshake: bad accept key")

    def _read(self, n):
        b = b""
        while len(b) < n:
            c = self.s.recv(n - len(b))
            if not c:
                raise OSError("websocket closed")
            b += c
        return b

    def send(self, data, opcode=2):
        n, m = len(data), os.urandom(4)
        size = bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n) if n < 65536 else bytes([0xFF]) + struct.pack(">Q", n)
        self.s.sendall(bytes([0x80 | opcode]) + size + m + bytes(b ^ m[i % 4] for i, b in enumerate(data)))

    def poll(self, wait):
        """The next whole message, or None if nothing started arriving within `wait` seconds."""
        if not (isinstance(self.s, ssl.SSLSocket) and self.s.pending()) and not select.select([self.s], [], [], wait)[0]:
            return None
        buf = b""
        while True:
            b0, b1 = self._read(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 9:
                self.send(data, 10)              # ping -> pong
                continue
            if op == 10:
                continue
            if op == 8:
                raise OSError("websocket closed by Upstox")
            buf += data
            if b0 & 0x80:
                return buf

    def close(self):
        try:
            self.send(b"", 8)
            self.s.close()
        except OSError:
            pass


def _varint(b, i):
    v = shift = 0
    while True:
        x = b[i]
        i += 1
        v |= (x & 0x7F) << shift
        if x < 0x80:
            return v, i
        shift += 7


def _fields(b):
    """Protocol-buffer fields of one message: (number, wire type, value)."""
    i = 0
    while i < len(b):
        k, i = _varint(b, i)
        f, wt = k >> 3, k & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 1:
            v, i = b[i:i + 8], i + 8
        elif wt == 2:
            n, i = _varint(b, i)
            v, i = b[i:i + n], i + n
        elif wt == 5:
            v, i = b[i:i + 4], i + 4
        else:
            raise ValueError("protobuf wire type %d" % wt)
        yield f, wt, v


def ltps(msg):
    """{instrument key: last price} from one FeedResponse (MarketDataFeedV3.proto: feeds=2 map<string, Feed>;
    Feed.ltpc=1; LTPC.ltp=1 double)."""
    out = {}
    for f, wt, v in _fields(msg):
        if f != 2 or wt != 2:
            continue
        key = feed = None
        for f2, _, v2 in _fields(v):
            if f2 == 1:
                key = v2.decode("utf-8")
            elif f2 == 2:
                feed = v2
        for f3, wt3, v3 in _fields(feed or b""):
            if f3 == 1 and wt3 == 2:
                for f4, wt4, v4 in _fields(v3):
                    if f4 == 1 and wt4 == 1 and key:
                        out[key] = struct.unpack("<d", v4)[0]
    return out


def _self_test():
    def vi(n):
        o = b""
        while True:
            o += bytes([(n & 0x7F) | (0x80 if n > 0x7F else 0)])
            n >>= 7
            if not n:
                return o
    ld = lambda f, b: vi(f << 3 | 2) + vi(len(b)) + b
    ltpc = vi(1 << 3 | 1) + struct.pack("<d", 101.25) + vi(2 << 3) + vi(1765862400000)
    entry = ld(1, b"NSE_FO|52815") + ld(2, ld(1, ltpc) + vi(4 << 3) + vi(1))
    msg = vi(1 << 3) + vi(1) + ld(2, entry) + vi(3 << 3) + vi(1765862400123)
    assert ltps(msg) == {"NSE_FO|52815": 101.25}, ltps(msg)


_self_test()


class Watcher(threading.Thread):
    """One feed connection while there is something to watch: on_price(key, price) for every tick. watch(keys)
    changes the list at any time; an empty list closes the connection (no battery or data used)."""

    def __init__(self, token, on_price, log=print):
        super().__init__(daemon=True)
        self.token, self.on_price, self.log = token, on_price, log
        self.want, self.lock = set(), threading.Lock()

    def watch(self, keys):
        with self.lock:
            self.want = set(keys)

    def _wanted(self):
        with self.lock:
            return set(self.want)

    def run(self):
        while True:
            if not self._wanted():
                time.sleep(2)
                continue
            ws = None
            try:
                ws, have = Socket(authorize(self.token)), set()
                self.log("live feed: connected")
                while True:
                    want = self._wanted()
                    if not want:
                        break
                    if want - have:
                        ws.send(json.dumps({"guid": uuid.uuid4().hex, "method": "sub",
                                            "data": {"mode": "ltpc", "instrumentKeys": sorted(want - have)}}).encode())
                        have |= want
                    msg = ws.poll(1.0)
                    if msg:
                        for k, p in ltps(msg).items():
                            self.on_price(k, p)
                self.log("live feed: nothing to watch, disconnected")
            except Exception as e:     # noqa: BLE001  (network drop, Upstox restart: reconnect)
                self.log("live feed: %s: %s (retrying in 10 s)" % (type(e).__name__, str(e)[:120]))
                time.sleep(10)
            finally:
                if ws:
                    ws.close()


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
