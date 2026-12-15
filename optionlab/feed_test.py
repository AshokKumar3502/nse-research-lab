"""Check Upstox's live Market Data Feed V3 with the read-only analytics token (UPSTOX_ANALYTICS_TOKEN).
Prints only status codes, message types and counts: Actions logs of this public repo are public, so no token, URL or
price is printed. Run: python -m optionlab.feed_test [seconds]"""
import json, os, sys, threading, time, urllib.error, urllib.request

KEYS = ["NSE_INDEX|Nifty 50", "BSE_INDEX|SENSEX", "NSE_EQ|INE118H01025"]   # NIFTY, SENSEX, BSE Ltd


def main(secs=45):
    tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "")
    if not tok:
        print("no UPSTOX_ANALYTICS_TOKEN"); return 2
    req = urllib.request.Request("https://api.upstox.com/v3/feed/market-data-feed/authorize",
                                 headers={"Authorization": "Bearer " + tok, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print("authorize: HTTP", r.status, "| has socket URL:", bool(json.load(r).get("data", {}).get("authorized_redirect_uri")))
    except urllib.error.HTTPError as e:
        body = e.read()[:400].decode("utf-8", "replace")
        try:
            codes = [x.get("errorCode") for x in json.loads(body).get("errors", [])]
        except ValueError:
            codes = "reply is not JSON"
        print("authorize: HTTP", e.code, "| Upstox error codes:", codes); return 1
    import upstox_client
    cfg = upstox_client.Configuration(); cfg.access_token = tok
    s = upstox_client.MarketDataStreamerV3(upstox_client.ApiClient(cfg), KEYS, "ltpc")
    got = {"open": 0, "msg": 0, "types": {}, "keys": set(), "err": []}
    s.on("open", lambda: got.__setitem__("open", 1))
    def msg(m):
        got["msg"] += 1
        t = m.get("type", "?") if isinstance(m, dict) else type(m).__name__
        got["types"][t] = got["types"].get(t, 0) + 1
        got["keys"].update(k for k, v in (m.get("feeds") or {}).items() if (v.get("ltpc") or {}).get("ltp") is not None)
    s.on("message", msg)
    s.on("error", lambda e: got["err"].append(type(e).__name__ + ": " + str(e)[:120]))
    threading.Thread(target=s.connect, daemon=True).start()
    time.sleep(secs)
    try:
        s.disconnect()
    except Exception:     # noqa: BLE001
        pass
    print("socket opened:", bool(got["open"]), "| messages:", got["msg"], "| types:", got["types"],
          "| instruments with a price: %d of %d" % (len(got["keys"]), len(KEYS)), "| errors:", got["err"][:3])
    return 0 if got["open"] and got["msg"] else 1


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 45))
