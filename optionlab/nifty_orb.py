"""NIFTY 9:45 range breakout, paper-traded on REAL NIFTY option prices (Upstox public 1-minute candles).

UNPROVEN (2026-11-23): the 2022-2026 modelled backtest (t 3.74) was matched by buying a random call or put at
9:45, and real Upstox option prices show the Black-Scholes model flatters buyers by Rs 160-330 a trade. This
paper trade on real prices is the test. The rule:
  range   NIFTY's high and low from 9:15 to 9:45
  entry   from 9:45 to 13:00, the first 1-minute close above the high -> buy the CALL, below the low ->
          buy the PUT (ATM; from 22 Dec 2026 2 strikes ITM: ITM_FROM), at the next minute's open; nearest expiry; one trade a day, one lot
  SL      NIFTY back to the other side of the 9:15-9:45 range (the low for a call, the high for a put)
  exit    15:15 if the SL has not been hit; no target
P&L is per lot after Zerodha charges, on the option's real traded prices. Nothing here places an order.

-> data/picks/option-nifty-YYYY-MM-DD.json
"""
import datetime as dt
import glob
import json
import os
import urllib.parse

from warehouse import config, net
from warehouse.loaders import minute

STEP = 50
RANGE_END, LAST_ENTRY, EXIT = dt.time(9, 45), dt.time(13, 0), dt.time(15, 15)
# from this day the stop-loss is the bought option's own 9:15-9:45 low (real 1-minute prices) instead of NIFTY
# crossing back through its range (6-month replay: +Rs 66,114 vs +Rs 62,653, slightly smaller losses)
OPTION_SL_FROM = dt.date(2026, 11, 26)
# User's choice 21 Dec 2026: every option alert takes the strike 2 steps IN the money (CE lower, PE higher). Unproven:
# all backtests were ATM, and the 21 Dec ITM/OTM test found no strike better than ATM beyond a coin-flip control.
ITM_STEPS, ITM_FROM = 2, dt.date(2026, 12, 22)


def itm_n(day):
    return ITM_STEPS if day >= ITM_FROM else 0


def itm(atm, step, side, day):
    """The alert's strike from the ATM grid strike: ITM_STEPS strikes in the money from ITM_FROM, plain ATM before."""
    return atm - itm_n(day) * step if side == "CE" else atm + itm_n(day) * step


def strike_label(day):
    return "ITM-%d" % itm_n(day) if itm_n(day) else "ATM"


assert itm(25000, 50, "CE", ITM_FROM) == 24900 and itm(25000, 50, "PE", ITM_FROM) == 25100
assert itm(25000, 50, "CE", dt.date(2026, 12, 21)) == 25000 and strike_label(ITM_FROM) == "ITM-2"
INDEX_KEY = "NSE_INDEX|Nifty 50"
# T1/T2/T3 = entry + these multiples of the risk (entry - stop); 25% closer than 1/2/3 from 26 Nov 2026
TARGET_R = (0.75, 1.5, 2.25)
NEAR = 0.001          # "be ready" when the index is within 0.1% of its range edge (same as the Telegram alert)
CANDLES = "https://api.upstox.com/v3/historical-candle/intraday/%s/minutes/1"
LIVE_NET = (5, 1)   # timeout s, tries: 18 Dec a hung request (60 s x 4) froze the phone loop for 6 min; next minute retries
PICKS = os.path.join(config.DATA, "picks")
WIDTHS = os.path.join(PICKS, "range-widths.json")   # each instrument's 9:15-9:45 range width (% of price) on its trade days
WIDTH_DAYS = 60       # PRIORITY = today's range wider than the median of the last 60 trade days (backtest 2023-26: best pick-2 rule)


def _widths():
    try:
        with open(WIDTHS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def wide_ratio(index, day, width):
    """Today's range width / the instrument's median width over its last 60 trade days before today (None if < 20 days)."""
    past = [w for d, w in sorted(_widths().get(index, [])) if d < str(day)][-WIDTH_DAYS:]
    if len(past) < 20:
        return None
    s = sorted(past)
    med = (s[len(s) // 2] + s[(len(s) - 1) // 2]) / 2
    return round(width / med, 3) if med > 0 else None


def record_width(index, day, width):
    """Remember today's width once the instrument has a signal (the median uses trade days, as in the backtest)."""
    w = _widths()
    rows = [r for r in w.get(index, []) if r[0] != str(day)] + [[str(day), round(width, 4)]]
    w[index] = sorted(rows)[-(WIDTH_DAYS + 40):]
    os.makedirs(os.path.dirname(WIDTHS), exist_ok=True)
    with open(WIDTHS, "w", encoding="utf-8") as fh:
        json.dump(w, fh, separators=(",", ":"))
# the same rule on SENSEX (BSE weekly options), paper traded from 26 Nov 2026
INDEXES = {
    "NIFTY": {"key": INDEX_KEY, "step": 50, "segment": "NSE_FO", "name": "NIFTY", "sl_from": OPTION_SL_FROM, "file": "nifty",
              "list": minute.INSTRUMENTS_URL, "id": "O"},
    "SENSEX": {"key": "BSE_INDEX|SENSEX", "step": 100, "segment": "BSE_FO", "name": "SENSEX", "sl_from": dt.date(2026, 11, 26),
               "file": "sensex", "list": "https://assets.upstox.com/market-quote/instruments/exchange/BSE.json.gz", "id": "OX"},
    "BANKNIFTY": {"key": "NSE_INDEX|Nifty Bank", "step": 100, "segment": "NSE_FO", "name": "BANKNIFTY", "sl_from": dt.date(2026, 12, 1),
                  "start": dt.date(2026, 12, 1), "file": "banknifty", "list": minute.INSTRUMENTS_URL, "id": "OK"},
    # F&O stocks whose own price followed the 9:45 breakout (2022-2026 scan of all 218), added 30 Nov 2026
    "GODREJPROP": {"key": "NSE_EQ|INE484J01027", "step": 20, "segment": "NSE_FO", "name": "GODREJ PROPERTIES LTD",
            "sl_from": dt.date(2026, 12, 1), "start": dt.date(2026, 12, 1), "file": "godrejprop",
            "list": minute.INSTRUMENTS_URL, "id": "OG"},
    # BSE Ltd stock options (monthly expiry): the only F&O stock whose 2024-2026 backtest beat a random side
    "BSE": {"key": "NSE_EQ|INE118H01025", "step": 50, "segment": "NSE_FO", "name": "BSE LIMITED", "sl_from": dt.date(2026, 11, 27),
            "start": dt.date(2026, 11, 27), "file": "bse", "list": minute.INSTRUMENTS_URL, "id": "OB"},
    "RECLTD": {"key": "NSE_EQ|INE020B01018", "step": 5, "segment": "NSE_FO", "name": "REC LIMITED",
               "sl_from": dt.date(2026, 12, 1), "start": dt.date(2026, 12, 1), "file": "recltd",
               "list": minute.INSTRUMENTS_URL, "id": "OC"},
    # back from 10 Dec 2026 (user's choice): with REC and Godrej, the stocks whose 2023-26 backtest stays positive after
    # removing the model's buyer bias, positive every year, with a drawdown under Rs 65k a lot
    "PNB": {"key": "NSE_EQ|INE160A01022", "step": 1, "segment": "NSE_FO", "name": "PUNJAB NATIONAL BANK",
            "sl_from": dt.date(2026, 12, 10), "start": dt.date(2026, 12, 10), "file": "pnb",
            "list": minute.INSTRUMENTS_URL, "id": "OP"},
    "ABB": {"key": "NSE_EQ|INE117A01022", "step": 100, "segment": "NSE_FO", "name": "ABB INDIA LIMITED",
            "sl_from": dt.date(2026, 12, 10), "start": dt.date(2026, 12, 10), "file": "abb",
            "list": minute.INSTRUMENTS_URL, "id": "OW"},
    "DLF": {"key": "NSE_EQ|INE271C01023", "step": 10, "segment": "NSE_FO", "name": "DLF LIMITED",
            "sl_from": dt.date(2026, 12, 10), "start": dt.date(2026, 12, 10), "end": dt.date(2026, 12, 11), "file": "dlf",
            "list": minute.INSTRUMENTS_URL, "id": "OQ"},
    "INDHOTEL": {"key": "NSE_EQ|INE053A01029", "step": 10, "segment": "NSE_FO", "name": "THE INDIAN HOTELS CO. LTD",
            "sl_from": dt.date(2026, 12, 10), "start": dt.date(2026, 12, 10), "end": dt.date(2026, 12, 11), "file": "indhotel",
            "list": minute.INSTRUMENTS_URL, "id": "OH"},
    # back from 14 Dec 2026 (user's choice: the 11 instruments that made money in the 11 Sep - 11 Dec replay of the
    # 3-min confirmation rule); DLF and Indian Hotels stop after 11 Dec (kept above so their past trades stay in the app)
    "LAURUSLABS": {"key": "NSE_EQ|INE947Q01028", "step": 20, "segment": "NSE_FO", "name": "LAURUS LABS LIMITED",
                   "sl_from": dt.date(2026, 12, 14), "start": dt.date(2026, 12, 14), "file": "lauruslabs",
                   "list": minute.INSTRUMENTS_URL, "id": "OL"},
    "ADANIENT": {"key": "NSE_EQ|INE423A01024", "step": 50, "segment": "NSE_FO", "name": "ADANI ENTERPRISES LIMITED",
                 "sl_from": dt.date(2026, 12, 14), "start": dt.date(2026, 12, 14), "file": "adanient",
                 "list": minute.INSTRUMENTS_URL, "id": "OA"},
    "DIXON": {"key": "NSE_EQ|INE935N01020", "step": 100, "segment": "NSE_FO", "name": "DIXON TECHNO (INDIA) LTD",
              "sl_from": dt.date(2026, 12, 14), "start": dt.date(2026, 12, 14), "file": "dixon",
              "list": minute.INSTRUMENTS_URL, "id": "OD"},
}


# Only for the 3-minute confirm trade on Telegram (plain_bo.py), from 30 Dec 2026 (user's choice); the muted strategies do not
# follow them. Chosen as liquid + volatile in the same weeks they were tested (research T-17): unproven.
C3_EXTRA = {s: {"key": "NSE_EQ|" + isin, "step": step, "segment": "NSE_FO", "name": name, "file": s.lower(),
                "start": dt.date(2026, 12, 30), "list": minute.INSTRUMENTS_URL}
            for s, isin, step, name in (
                ("SWIGGY", "INE00H001014", 5, "SWIGGY LIMITED"), ("POLICYBZR", "INE417T01026", 20, "PB FINTECH LIMITED"),
                ("TATAELXSI", "INE670A01012", 50, "TATA ELXSI LIMITED"), ("DATAPATTNS", "INE0IX101010", 50, "DATA PATTERNS INDIA LTD"),
                ("KALYANKJIL", "INE303R01014", 10, "KALYAN JEWELLERS IND LTD"), ("ANGELONE", "INE732I01021", 5, "ANGEL ONE LIMITED"),
                ("MCX", "INE745G01043", 50, "MULTI COMMODITY EXCHANGE"), ("APLAPOLLO", "INE702C01027", 20, "APL APOLLO TUBES LTD"))}


# CAUTION days (backtest 2023-25, RBI policy at 10:00: 75 trades, win 51% vs 57%, avg +Rs 10 vs +Rs 308, t -0.65; on
# 4 Dec 2026 all 5 entries at 10:02-10:04 lost). A warning on the cards only, not a SKIP rule. Add new MPC dates here.
EVENTS = {"2026-12-04": "RBI policy day (10:00)", "2027-02-05": "RBI policy day (10:00)"}
MAX_TAKE = 3   # only the day's first 3 entries are taken (backtest Dec 2024-Nov 2026: worst day -Rs 68k -> -Rs 20k)


HEAVY = {"RELIANCE": "NSE_EQ|INE002A01018", "HDFCBANK": "NSE_EQ|INE040A01034", "ICICIBANK": "NSE_EQ|INE090A01021",
         "INFY": "NSE_EQ|INE009A01021", "TCS": "NSE_EQ|INE467B01029", "LT": "NSE_EQ|INE018A01030", "ITC": "NSE_EQ|INE154A01025",
         "SBIN": "NSE_EQ|INE062A01020", "BHARTIARTL": "NSE_EQ|INE397D01024", "AXISBANK": "NSE_EQ|INE238A01034",
         "KOTAKBANK": "NSE_EQ|INE237A01036"}
BANKS = ["HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK"]
VOL_GROUP = {"NIFTY": list(HEAVY), "SENSEX": list(HEAVY), "BANKNIFTY": BANKS}
VOL_MIN = 1.5      # backtest 2022-26: index breakouts at >= 1.5x normal volume +Rs 900 a trade vs +Rs 147 for the rest
_NORM = {}


def _values(key, start=None, end=None):
    """{(date, "HH:MM"): close x volume} for one stock: today's intraday feed, or the history feed for [start, end]."""
    if start:
        rows = [(r[0], r[1], r[5], r[6]) for r in minute.fetch_upstox(key, start, end)]
    else:
        minute._throttle()
        doc = net.get_json(CANDLES % urllib.parse.quote(key, safe=""), *LIVE_NET)
        rows = []
        for c in (doc.get("data") or {}).get("candles") or []:
            ts = dt.datetime.fromisoformat(c[0]).replace(tzinfo=None)
            rows.append((ts.date(), ts, c[4], c[5]))
    return {(d, ts.strftime("%H:%M")): float(c) * float(v or 0) for d, ts, c, v in rows}


def vol_ratio(index, day, hm):
    """Heavyweights' traded value in minute hm of day / its median over the previous 20 trading days (None if unknown)."""
    keys = [HEAVY[s] for s in VOL_GROUP[index]] if index in VOL_GROUP else [INDEXES[index]["key"]]   # a stock: its own volume
    try:
        if (index, day) not in _NORM:
            tot = {}
            for key in keys:
                for k, x in _values(key, day - dt.timedelta(days=29), day - dt.timedelta(days=1)).items():
                    tot[k] = tot.get(k, 0.0) + x
            last20 = sorted({d for d, _m in tot})[-20:]
            byhm = {}
            for (d, m), x in tot.items():
                if d in last20:
                    byhm.setdefault(m, []).append(x)
            _NORM[(index, day)] = {m: sorted(v)[len(v) // 2] for m, v in byhm.items() if len(v) >= 15}
        norm = _NORM[(index, day)].get(hm)
        past = day < config.today_ist()
        now = sum(_values(key, day if past else None, day if past else None).get((day, hm), 0.0) for key in keys)
        return round(now / norm, 2) if norm and now else None
    except (OSError, ValueError, KeyError):
        return None


def slots_used(day, index):
    """TAKE marks already given today to the other instruments."""
    n = 0
    for ix in INDEXES:
        try:
            with open(_path(day, ix), encoding="utf-8") as fh:
                n += ix != index and json.load(fh).get("take") is True
        except (OSError, ValueError):
            pass
    return n


def take_rank(day, index, entry_at, priority):
    """How many of today's other entries came first (same minute: PRIORITY first, then INDEXES order), or how many
    TAKE marks are already given, whichever is larger: an entry recorded late can never make a 4th TAKE."""
    order = list(INDEXES)
    me = (entry_at, not priority, order.index(index))
    n = taken = 0
    for ix in order:
        try:
            with open(_path(day, ix), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if ix != index and d.get("entry_at") and d.get("vol_ok") is not False and (d["entry_at"], not d.get("priority"), order.index(ix)) < me:
            n += 1
        taken += ix != index and d.get("take") is True
    return max(n, taken)


# PICK OF THE DAY (user's choice, from 10 Dec 2026): of the 6 stocks, the first entry whose 9:15-9:44 volume is above the
# stock's 20-session median x 0.938 AND whose order flow 9:15..entry leans the trade's way (> 0.083). Thresholds fixed on
# 2022-24; 2025-26 one-a-day avg +Rs 1,052 vs random +Rs 415 (model prices; combination chosen after seeing 2025-26, so
# unproven). Order flow = sum(volume x (2C-H-L)/(H-L)) / volume of the stock's 1-minute candles, signed by the side.
# 12 Dec 2026 (user's choice): volume lowered 0.938 -> 0.75 for more pick days. 2022-26 model: pick on 81% of days (was 71%),
# +Rs 507 a trade after the Rs 245 buyer correction (was +643), total +Rs 4.86 L (was 5.37), t 3.26 (was 3.75).
# Flow was tried at 0.02 and 0, then set back to 0.083 (user's choice): the 12 Nov - 11 Dec replay gave +Rs 8,246 at 0.083
# vs +Rs 383 at 0, and the 2022-26 backtest also favoured 0.083.
PICK_FROM = dt.date(2026, 12, 10)
PICK_SET = ("RECLTD", "GODREJPROP", "PNB", "ABB", "DLF", "INDHOTEL")
PICK_RVOL, PICK_FLOW = 0.75, 0.083
# FINAL STRATEGY (user's choice, from 14 Dec 2026), on these 11 instruments: after the breakout minute, wait for the next
# 3-minute candle (3 one-minute candles); enter when a later 1-minute candle (until 13:00) closes the minute having crossed
# its high (CE) / low (PE), at the next minute's open; no trade if it breaks the other end first. Pick = the first entry
# whose stock passes the volume + flow filters (indexes have no volume: no filter). Exit: the 5-minute check, then T3 /
# option-low stop / 15:15. 11 Sep - 11 Dec 2026 replay (model prices, Rs 245 a trade off): one a day +Rs 39,666 on 59
# trades; 2022-26 (17 instruments) the 3-min entry beat the breakout entry. The 11 were chosen on that same 3-month
# replay, so the list is in-sample: unproven.
CONFIRM_FROM = dt.date(2026, 12, 14)
FINAL_SET = ("NIFTY", "SENSEX", "BANKNIFTY", "BSE", "LAURUSLABS", "PNB", "ADANIENT", "GODREJPROP", "ABB", "RECLTD", "DIXON")
NO_VOLUME = ("NIFTY", "SENSEX", "BANKNIFTY")
# VOLUME PICK (user's choice, 12 Dec 2026, replaces the pick above from 14 Dec): the pick is the first of the 8 STOCKS whose
# 9:15-9:44 volume is >= 2x its 20-session median (flow > 0.083 as before); indexes are still paper-traded but never the pick.
# 1-year model replay (11 Dec 2025 - 11 Dec 2026, Rs 245 a trade off): 63 trades +Rs 92,641, t 3.48, win 48%, worst run
# -Rs 9,298; the 9 months not used to choose the 11: +Rs 47,767, t 2.44 (the old pick: -Rs 21,068). 2x was chosen after
# seeing the data and only 2 trades were checked on real 1-minute prices (both matched): unproven.
# THREE PICK LEVELS (user's choice, 12 Dec 2026): the same rule at 1x, 1.5x and 2x opening volume, each with its own first
# entry, so up to 3 picks a day (often the same trade). 1-year model: 1x 135 days +Rs 80,163 (unseen +49,356, t 1.71),
# 1.5x 91 days +81,085, 2x 63 days +92,641. pick_ok = passes the lowest level.
VOL_LEVELS = (1.0, 1.5, 2.0)
VOL2_FROM, VOL2_RVOL = CONFIRM_FROM, VOL_LEVELS[0]
VOL2_SET = tuple(x for x in FINAL_SET if x not in NO_VOLUME)


def pick_set(day):
    return VOL2_SET if str(day) >= str(VOL2_FROM) else PICK_SET
# 5-MINUTE EXIT (user's choice, from 14 Dec 2026): on the 6 pick stocks, if the option's close 5 minutes after entry is
# below the entry, sell then. 58 real trades: avg +Rs 14 -> +Rs 510, worst -15,961 -> -5,083. Small sample, chosen after
# seeing the data: unproven.
EARLY_FROM, EARLY_MIN = dt.date(2026, 12, 14), 5
# NIFTY FILTER: when NIFTY moved more than 0.2% AGAINST the trade from its 9:15 open to the candle before entry, the
# entry is a warning until 17 Dec and SKIPPED from 18 Dec 2026 (user's choice), on all 11 instruments; a skipped stock
# has no entry, so the pick goes to the next one. 14 Dec 2026 test: skipping helped 2022-25 in the model, not in the
# last year (+92.6k -> +85.3k); requiring NIFTY "with" the trade cut profit. 17 Dec would have skipped only LAURUSLABS
# (NIFTY was with the 3 PEs at entry and turned after): unproven.
NIFTY_WARN = -0.2
NIFTY_SKIP_FROM = dt.date(2026, 12, 18)
# phone only (optionlab.phone sets it): key -> the option's live price, so the BUY goes out at the confirm instead of a
# minute later when Upstox publishes the entry minute. The record's entry stays that minute's open, set next minute.
LIVE_PRICE = None


def nifty_move(day, entry_ts, side):
    """NIFTY 50 % move from its 9:15 open to the last candle before entry, signed by the side (None if unknown)."""
    pre = [b for b in candles(INDEX_KEY, day) if b[0] < entry_ts]
    return round((1 if side == "CE" else -1) * (pre[-1][4] / pre[0][1] - 1) * 100, 3) if pre and pre[0][1] else None


_ORMED = {}


def open_rvol(index, day, bars):
    """9:15-9:44 volume in these 1-minute bars / the median of the previous 20 sessions' (None if unknown)."""
    if (index, day) not in _ORMED:
        hist = []
        for lo_, hi_ in ((60, 31), (30, 1)):     # the history feed takes at most a month a call; 20 sessions need ~30 days+
            try:
                hist += minute.fetch_upstox(INDEXES[index]["key"], day - dt.timedelta(days=lo_), day - dt.timedelta(days=hi_))
            except OSError:
                pass
        byd = {}
        for r in hist:
            if r[1].time() < RANGE_END:
                byd[r[0]] = byd.get(r[0], 0.0) + float(r[6] or 0)
        last = sorted(byd[d] for d in sorted(byd)[-20:])
        _ORMED[(index, day)] = (last[(len(last) - 1) // 2] + last[len(last) // 2]) / 2 if len(last) >= 15 else None
    med = _ORMED[(index, day)]
    return round(sum(b[5] for b in bars if b[0].time() < RANGE_END) / med, 3) if med else None


def pick_check(index, day, idx, entry_ts, side):
    """(or_rvol, flow, ok) for a stock entry, from candles before the entry minute; ok None if unknown."""
    if index in NO_VOLUME:
        return None, None, True                  # index candles carry no volume: no filter (as the 3-month replay)
    pre = [b for b in idx if b[0] < entry_ts]
    rvol = open_rvol(index, day, pre)
    vol = sum(b[5] for b in pre)
    flow = round((1 if side == "CE" else -1) * sum(b[5] * ((2 * b[4] - b[2] - b[3]) / (b[2] - b[3]) if b[2] > b[3] else 0)
                                                    for b in pre) / vol, 3) if vol else None
    need = (lambda r: r >= VOL2_RVOL) if day >= VOL2_FROM else (lambda r: r > PICK_RVOL)
    ok = None if rvol is None or flow is None else bool(need(rvol) and flow > PICK_FLOW)
    return rvol, flow, ok


def level_name(x):
    return "%gx" % x


def picks_of_day(day):
    """{level: instrument} — the pick at each volume level (the earliest entry passing it; then pick_set order).
    Before VOL2_FROM there is one pick, keyed None."""
    docs = []
    for ix in pick_set(day):
        try:
            with open(_path(day, ix), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if d.get("pick_ok") and d.get("entry_at"):
            docs.append((d["entry_at"], ix, d.get("or_rvol") or 0))
    docs.sort(key=lambda x: x[0])                        # stable: same-minute entries keep pick_set order
    if str(day) < str(VOL2_FROM):
        return {None: docs[0][1]} if docs else {}
    out = {}
    for lv in VOL_LEVELS:
        hit = next((ix for _, ix, r in docs if r >= lv), None)
        if hit:
            out[lv] = hit
    return out


def mark_pick(docs):
    """After all instruments ran: only the day's real pick keeps pick=True (several can enter in the same minute)."""
    day = next((d["day"] for d in docs if d.get("day")), None)
    if day:
        best = picks_of_day(day)
        for d in docs:
            if "pick" in d:
                d["pick"] = d.get("index") in best.values()
                d["pick_levels"] = [level_name(lv) for lv, ix in best.items() if lv is not None and ix == d.get("index")]


def pick_of_day(day, level=None):
    """The pick at a volume level (default: the lowest, i.e. the first pick of the day)."""
    p = picks_of_day(day)
    return p.get(level) if level in p else next(iter(p.values()), None)


def pick_levels(day, index):
    """Level names at which this instrument is the pick, e.g. ['1x', '1.5x'] ([] before VOL2_FROM or if not a pick)."""
    return [level_name(lv) for lv, ix in picks_of_day(day).items() if lv is not None and ix == index]


def _path(day, index="NIFTY"):
    return os.path.join(PICKS, "option-%s-%s.json" % (INDEXES[index]["file"], day))


def candles(key, day):
    if day < config.today_ist():               # a past day: the intraday feed only has today, use the history feed
        try:                                     # (expired option contracts are not in the history feed)
            return sorted((r[1], float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[6] or 0)) for r in minute.fetch_upstox(key, day, day))
        except OSError:
            return []
    minute._throttle()
    doc = net.get_json(CANDLES % urllib.parse.quote(key, safe=""), *LIVE_NET)
    out = []
    for c in (doc.get("data") or {}).get("candles") or []:
        ts = dt.datetime.fromisoformat(c[0]).replace(tzinfo=None)
        if ts.date() == day:
            out.append((ts, float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[5] or 0)))
    return sorted(out)


def contracts(day, index="NIFTY"):
    """Today's NIFTY (or SENSEX) options from Upstox's instrument list (cached for the day). index: a name or an INDEXES-style dict."""
    ix = {**C3_EXTRA, **INDEXES}[index] if isinstance(index, str) else index
    p = os.path.join(config.DATA, "options", "%s-contracts-%s.json" % (ix["file"], day))
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    try:
        rows = json.loads(net.get(ix["list"], timeout=120).decode("utf-8"))
    except (net.NotPublished, OSError) as e:
        # Upstox's CDN sometimes answers 403 to GitHub's cloud machines (15 Dec 2026, all market hours): use the latest
        # saved list instead; contracts are listed weeks ahead, so it still has today's options
        old = sorted(f for f in glob.glob(os.path.join(os.path.dirname(p), "%s-contracts-*.json" % ix["file"]))
                     if os.path.basename(f)[-15:-5] < str(day))
        if not old:
            raise
        print("contracts %s %s: %s, using %s" % (ix["file"], day, e, os.path.basename(old[-1])))
        with open(old[-1], encoding="utf-8") as fh:
            return json.load(fh)
    keep = [{"key": x["instrument_key"], "strike": float(x["strike_price"]), "type": x["instrument_type"],
             "expiry": dt.datetime.fromtimestamp(x["expiry"] / 1000, config.IST).date().isoformat(),
             "lot": int(x.get("lot_size") or 0), "symbol": x.get("trading_symbol")}
            for x in rows if x.get("segment") == ix["segment"] and x.get("name") == ix["name"]
            and x.get("instrument_type") in ("CE", "PE")]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(keep, fh)
    return keep


def charges(buy, sell, lot):
    """Zerodha option charges per lot: Rs 20 an order, STT 0.1% of the sell premium, NSE 0.03503%, stamp, GST."""
    brk, exch = 40.0, 0.0003503 * (buy + sell) * lot
    return round(brk + 0.001 * sell * lot + exch + 0.00003 * buy * lot + 0.18 * (brk + exch), 2)


def _save(doc, p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    return doc


def run(day=None, log=print, index="NIFTY"):
    ix = INDEXES[index]
    day = day or config.today_ist()
    now = dt.datetime.now(config.IST).replace(tzinfo=None)
    p = _path(day, index)
    old = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            old = json.load(fh)
        if old.get("status") in ("closed", "no trade"):
            return old
    doc = {"day": str(day), "index": index, "status": "waiting", "updated": now.strftime("%H:%M"),
           "rule": "%s 9:15-9:45 range breakout, ATM option, SL = the option's own 9:15-9:45 low, exit 15:15" % index}
    if day.weekday() >= 5:
        doc["status"] = "no market"
        return _save(doc, p)
    if day < ix.get("start", day) or day > ix.get("end", day):
        doc.update(status="not started", note=("%s paper trading starts on %s" % (index, ix["start"])) if day < ix.get("start", day)
                   else "%s paper trading stopped after %s" % (index, ix["end"]))
        return doc                           # not saved: no trade before the start day
    raw = candles(ix["key"], day)
    idx = [b for b in raw if b[0] + dt.timedelta(minutes=1) <= now]
    opening = raw[len(idx)] if len(raw) > len(idx) else None    # the minute trading now: its open is already final
    if not idx and day < config.today_ist():
        doc.update(status="no data", note="No prices for this past day yet")
        return doc                               # never overwrite a saved trade with an empty past day
    if not idx or idx[-1][0].time() < RANGE_END:
        doc["note"] = "The range builds from 9:15 to 9:45"
        return _save(doc, p)
    rng = [b for b in idx if b[0].time() < RANGE_END]
    hi, lo = max(b[2] for b in rng), min(b[3] for b in rng)
    width = (hi - lo) / rng[-1][4] * 100 if rng[-1][4] else 0.0
    ratio = wide_ratio(index, day, width)
    doc.update(range_width=round(width, 4), wide_ratio=ratio, priority=bool(ratio is not None and ratio > 1))
    doc.update(range_high=round(hi, 2), range_low=round(lo, 2), step=ix["step"],
               index_last=round(idx[-1][4], 2), index_last_at=(idx[-1][0] + dt.timedelta(minutes=1)).strftime("%H:%M"))
    sig = None
    poke = {}                                    # first minute the price traded past an edge without closing past it
    near = []                                    # "be ready": first minute within NEAR of each edge, before any entry
    for i, b in enumerate(idx):
        if b[0].time() < RANGE_END:
            continue
        if b[0].time() >= LAST_ENTRY or i + 1 >= len(idx):
            break
        for side, gap, edge in (("CE", hi - b[4], hi), ("PE", b[4] - lo, lo)):
            if 0 <= gap <= b[4] * NEAR and side not in {x["side"] for x in near}:
                near.append({"side": side, "at": (b[0] + dt.timedelta(minutes=1)).strftime("%H:%M"), "price": round(b[4], 2),
                             "edge": round(edge, 2), "strike": itm(round(edge / ix["step"]) * ix["step"], ix["step"], side, day)})
        if b[4] > hi or b[4] < lo:
            sig = (i + 1, "CE" if b[4] > hi else "PE", b[0])
            break
        for k, past in (("high", b[2] > hi), ("low", b[3] < lo)):
            if past and k not in poke:
                poke[k] = (b[0] + dt.timedelta(minutes=1)).strftime("%H:%M")
    doc["near"] = near
    # backtest 2023-26: a breakout after a failed poke past the OTHER edge averaged -Rs 43 vs +Rs 311 (108 trades, t -1.19)
    doc["poke"] = poke
    warn = [EVENTS[str(day)]] if str(day) in EVENTS else []
    if sig and poke.get("low" if sig[1] == "CE" else "high"):
        warn.append("Already broke the other side at %s (fake-out risk)" % poke["low" if sig[1] == "CE" else "high"])
    doc["warn"] = warn
    doc["slots_used"] = slots_used(day, index)
    if sig is None:
        done = day < now.date() or now.time() >= dt.time(13, 1)   # a past day is always finished
        doc.update(status="no trade" if done else "waiting",
                   note="No breakout of the 9:15-9:45 range by 13:00" if done else "Watching for a breakout until 13:00")
        return _save(doc, p)
    j, side, sig_ts = sig
    record_width(index, day, width)
    bo_bar = idx[j]                          # the breakout entry minute: the pick filters use the candles before it
    live = False
    if day >= CONFIRM_FROM:                  # final strategy: wait for the 3-minute candle after the breakout minute
        conf = idx[j:j + 3]
        doc.update(signal_at="%s %s" % (day, sig_ts.strftime("%H:%M")), side=side)
        if len(conf) < 3:
            doc.update(status="waiting", note="Breakout: the 3-minute candle is forming")
            return _save(doc, p)
        h3, l3 = max(b[2] for b in conf), min(b[3] for b in conf)
        doc.update(confirm_high=round(h3, 2), confirm_low=round(l3, 2))
        e, dead = None, None
        for k in range(j + 3, len(idx)):
            b = idx[k]
            if b[0].time() >= LAST_ENTRY:
                dead = "Not confirmed by 13:00"
                break
            if (b[3] <= l3) if side == "CE" else (b[2] >= h3):
                dead = "Broke the other end of the 3-minute candle first"
                break
            if (b[2] > h3) if side == "CE" else (b[3] < l3):
                e = k
                break
        just_opened = e is not None and e + 1 == len(idx) and opening is not None   # enter now, not a minute later
        if e is not None and e + 1 == len(idx) and opening is None and LIVE_PRICE and day == now.date():
            opening = (idx[e][0] + dt.timedelta(minutes=1),) + (idx[e][4],) * 4 + (0.0,)   # the stock's last close
            just_opened, live = True, True
        else:
            live = False
        if (e is None or e + 1 >= len(idx)) and not just_opened:   # entry at the open of the minute after the crossing minute
            done = dead is not None or (e is None and (day < now.date() or now.time() >= LAST_ENTRY))
            doc.update(status="no trade" if done else "waiting",
                       note=(dead or "Not confirmed by 13:00") if done else "Breakout: waiting for the 3-minute confirmation")
            return _save(doc, p)
        j = e + 1
        doc["rule"] = ("%s 9:15-9:45 range breakout, then a cross of the next 3-minute candle; %s option; 5-minute check; "
                       "SL = the option's own 9:15-9:45 low; T3 or 15:15" % (index, strike_label(day)))
    entry_bar = idx[j] if j < len(idx) else opening
    if day >= NIFTY_SKIP_FROM and not old.get("entry_at"):     # a trade already open is never skipped afterwards
        m = nifty_move(day, entry_bar[0], side)
        if m is not None and m < NIFTY_WARN:
            doc.update(status="no trade", nifty_move=m, skipped="nifty",
                       note="Skipped: NIFTY %+.2f%% against the %s since 9:15 (filter: more than %.1f%% against)" % (m, side, -NIFTY_WARN))
            return _save(doc, p)
    strike = itm(round(entry_bar[1] / ix["step"]) * ix["step"], ix["step"], side, day)
    cs = [c for c in contracts(day, index) if c["type"] == side and c["strike"] == strike and c["expiry"] >= str(day)]
    if not cs:                               # stock strikes are not always on the grid: the nearest listed, then N listed ITM
        live_ = [c for c in contracts(day, index) if c["type"] == side and c["expiry"] >= str(day)]
        if live_:
            e0 = min(c["expiry"] for c in live_)
            ks = sorted({c["strike"] for c in live_ if c["expiry"] == e0})
            a = min(range(len(ks)), key=lambda i: abs(ks[i] - entry_bar[1]))
            strike = ks[max(0, min(len(ks) - 1, a - itm_n(day) if side == "CE" else a + itm_n(day)))]
            cs = [c for c in live_ if c["expiry"] == e0 and c["strike"] == strike]
    if not cs:
        doc.update(status="error", note="No %s %d contract in the instrument list" % (side, strike))
        return _save(doc, p)
    c = min(cs, key=lambda x: x["expiry"])
    if old.get("live_price") is not None and old.get("key"):   # the BUY already went out on this contract: keep it
        c = next((x for x in contracts(day, index) if x["key"] == old["key"]), c)
        strike = c["strike"]
    opt = {b[0]: b for b in candles(c["key"], day)}

    def at_or_after(t):
        return opt.get(t) or next((opt[x] for x in sorted(opt) if x >= t), None)
    ob = at_or_after(entry_bar[0])
    if ob is None and live:
        px = old["live_price"] if old.get("live_price") is not None else LIVE_PRICE(c["key"])   # price the BUY once
        ob = None if px is None else (entry_bar[0], px, px, px, px, 0.0)
        if px is not None:
            doc["live_price"] = px
    elif old.get("live_price") is not None:
        doc["live_price"] = old["live_price"]
    if ob is None:
        doc.update(status="waiting", note="No option trade yet after the signal")
        return _save(doc, p)
    entry = ob[1]
    sl_level = lo if side == "CE" else hi
    pre = [b for t, b in opt.items() if t.time() < RANGE_END]
    opt_low = min(b[3] for b in pre) if (day >= ix["sl_from"] and pre) else None
    if opt_low is not None and opt_low >= entry:
        opt_low = None                       # no room below the entry: keep the NIFTY range stop
    doc.update(side=side, strike=strike, expiry=c["expiry"], symbol="%s %d %s" % (index, strike, side), lot=c["lot"],
               key=c["key"], signal_at="%s %s" % (day, sig_ts.strftime("%H:%M")),
               entry_at="%s %s" % (day, ob[0].strftime("%H:%M")), entry=entry, sl_index=round(sl_level, 2), sl_option=opt_low,
               status="open")
    if "vol_ok" in old:
        doc.update(vol_ratio=old.get("vol_ratio"), vol_ok=old["vol_ok"])
    else:                                    # breakout minute's volume vs normal; only the indices' decides TAKE (tested)
        r = vol_ratio(index, day, sig_ts.strftime("%H:%M"))
        doc.update(vol_ratio=r, vol_ok=(None if r is None else r >= VOL_MIN) if index in VOL_GROUP else None)
    if index in pick_set(day) and day >= PICK_FROM:
        if "pick_ok" in old:
            doc.update(or_rvol=old.get("or_rvol"), flow=old.get("flow"), pick_ok=old["pick_ok"])
        else:
            r, f, ok = pick_check(index, day, idx, bo_bar[0], side)
            doc.update(or_rvol=r, flow=f, pick_ok=ok)
        if "nifty_move" in old:
            doc["nifty_move"] = old["nifty_move"]
        else:
            doc["nifty_move"] = nifty_move(day, entry_bar[0], side)
        doc["early"] = doc["entry_at"][11:] < "10:00"
        _save(doc, p)                        # so pick_of_day sees this entry
        doc["pick"] = index in picks_of_day(day).values()
        doc["pick_levels"] = pick_levels(day, index)
    doc["take"] = old["take"] if "take" in old else \
        doc.get("vol_ok") is not False and take_rank(day, index, doc["entry_at"], doc.get("priority")) < MAX_TAKE
    t3 = entry * (1 + T1 + 0.20)   # sell the whole lot at T3 (else the stop or 15:15)
    early_at = ob[0] + dt.timedelta(minutes=EARLY_MIN) if index in FINAL_SET and day >= EARLY_FROM else None
    for b in (idx[j:] if opt_low is None else [opt[t] for t in sorted(opt) if t >= ob[0]]):
        ob_ = at_or_after(b[0])
        if ob_ is not None and ob_[2] >= t3 and b[0].time() < EXIT:
            px, stamp = round(max(ob_[1], t3), 2), "%s %s" % (day, b[0].strftime("%H:%M"))   # a gap above fills at the open
            doc.update(status="closed", exit=px, exit_at=stamp, last=px, last_at=stamp, why="Target T3")
            break
        if early_at is not None and b[0] >= early_at:
            o, early_at = at_or_after(b[0]), None    # checked once, at the first minute 5 minutes after entry
            if o is not None and o[4] < entry and b[0].time() < EXIT:
                stamp = "%s %s" % (day, b[0].strftime("%H:%M"))
                doc.update(status="closed", exit=o[4], exit_at=stamp, last=o[4], last_at=stamp, why="5-min exit: option below entry")
                break
        if opt_low is None:
            hit = (side == "CE" and b[3] <= sl_level) or (side == "PE" and b[2] >= sl_level)
        else:
            hit = b[3] <= opt_low
        if hit or b[0].time() >= EXIT:
            o = at_or_after(b[0])
            if o is None:
                break
            px = (min(o[1], opt_low) if opt_low is not None else o[4]) if hit else o[1]
            stamp = "%s %s" % (day, b[0].strftime("%H:%M"))
            doc.update(status="closed", exit=px, exit_at=stamp, last=px, last_at=stamp,
                       why=("SL: option back to its 9:15-9:45 low" if opt_low is not None else "SL: %s back to the other side of the range" % index) if hit else "15:15 exit")
            break
    if doc["status"] == "open":
        last = opt[max(opt)] if opt and max(opt) >= ob[0] else ob    # a live entry: no option minute since yet
        doc.update(last=last[4], last_at="%s %s" % (day, (last[0] + dt.timedelta(minutes=1)).strftime("%H:%M")))
    # T1/T2/T3 = entry +20% / +30% / +40% (stocks +10/20/30%); the trade sells everything at T3
    risk = (entry - opt_low) if opt_low is not None else entry * 0.3
    f1 = T1
    tg = [round(entry * (1 + k), 2) for k in (f1, f1 + 0.10, f1 + 0.20)]   # T1/T2/T3; the trade sells everything at T3
    end = doc.get("exit_at") or "%s 23:59" % day
    hits, best, best_at, held = [], entry, doc["entry_at"][11:], []
    for t in sorted(opt):
        if t < ob[0] or "%s %s" % (day, t.strftime("%H:%M")) > end:
            continue
        b = opt[t]
        held.append(b)
        if b[2] > best:
            best, best_at = b[2], t.strftime("%H:%M")
        while len(hits) < 3 and b[2] >= tg[len(hits)]:
            hits.append({"t": len(hits) + 1, "at": t.strftime("%H:%M"), "price": tg[len(hits)]})
    mfe, mae = excursion(entry, [b[2] for b in held], [b[3] for b in held])
    doc.update(targets=tg, target_hits=hits, opt_high=best, opt_high_at=best_at, mfe_pct=mfe, mae_pct=mae)
    # the option's price minute by minute from entry to exit (or now), for the app's trade screen
    doc["path"] = [[t.strftime("%H:%M"), round(opt[t][4], 2)] for t in sorted(opt)
                   if t >= ob[0] and "%s %s" % (day, t.strftime("%H:%M")) <= end]
    doc["gross"] = round((doc["last"] - entry) * c["lot"], 2)
    doc["charges"] = charges(entry, doc["last"], c["lot"]) if doc["status"] == "closed" else 0.0
    doc["net"] = round(doc["gross"] - doc["charges"], 2)
    log(index.lower() + " option: %s (%s) entry %s at %s, now %s, P&L Rs %s, %s" % (
        doc["symbol"], doc["expiry"], entry, doc["entry_at"][11:], doc["last"], doc["net"], doc["status"]))
    return _save(doc, p)


T1 = 0.10   # first target +10% on every instrument; T2 +20%, T3 +30%: the whole lot is sold at T3


def excursion(entry, highs, lows):
    """(MFE %, MAE %): the option's best high and worst low while held, against the entry (0 when nothing traded)."""
    if not entry:
        return None, None
    return round((max(highs, default=entry) / entry - 1) * 100, 2), round((min(lows, default=entry) / entry - 1) * 100, 2)


assert excursion(100, [110, 130], [95, 90]) == (30.0, -10.0) and excursion(50, [], []) == (0.0, 0.0)

# DIAGNOSTICS (user's choice, 17 Dec 2026): after REVIEW_AT, a trade closed by the 5-minute check, or an entry skipped
# by the NIFTY filter, gets "regret" = what the same trade would have done without that rule (normal stop / T3 / 15:15,
# the other rules unchanged), replayed once on the day's real candles. Information only: the record does not change.
REVIEW_AT = dt.time(15, 16)
REGRET_RULES = {"early": "5-min check", "nifty": "NIFTY skip"}


def what_if(day, index, rule):
    """The trade with one rule switched off ('early' or 'nifty'): {'net', 'why', 'exit', 'exit_at'}, or None when it would
    not have traded. Runs the engine in a throwaway folder: the real records and alerts are untouched."""
    import shutil
    import tempfile
    global PICKS, WIDTHS, EARLY_FROM, NIFTY_SKIP_FROM, LIVE_PRICE
    keep = PICKS, WIDTHS, EARLY_FROM, NIFTY_SKIP_FROM, LIVE_PRICE
    tmp = tempfile.mkdtemp()
    try:
        PICKS, WIDTHS, LIVE_PRICE = tmp, os.path.join(tmp, "w.json"), None
        if rule == "early":
            EARLY_FROM = dt.date.max
        else:
            NIFTY_SKIP_FROM = dt.date.max
        d = run(day, log=lambda *a: None, index=index)
        if d.get("status") != "closed":
            return None
        return {"net": d.get("net"), "why": neutral_why(d.get("why")), "exit": d.get("exit"), "exit_at": (d.get("exit_at") or "")[11:]}
    finally:
        PICKS, WIDTHS, EARLY_FROM, NIFTY_SKIP_FROM, LIVE_PRICE = keep
        shutil.rmtree(tmp, ignore_errors=True)


def review(docs, now=None):
    """After REVIEW_AT: fill 'regret' once on today's 5-minute exits and NIFTY skips (saved to their records)."""
    now = now or dt.datetime.now(config.IST).replace(tzinfo=None)
    if now.time() < REVIEW_AT:
        return 0
    n = 0
    for d in docs:
        rule = "early" if str(d.get("why") or "").startswith("5-min") else "nifty" if d.get("skipped") == "nifty" else None
        if rule is None or "regret" in d or not d.get("day") or not d.get("index"):
            continue
        try:
            w = what_if(dt.date.fromisoformat(d["day"]), d["index"], rule)
        except Exception as e:     # noqa: BLE001  (a network blip: try again next minute)
            print("what-if %s: %s" % (d["index"], e))
            continue
        actual = d.get("net") or 0.0
        d["regret"] = dict(w or {"net": None}, rule=REGRET_RULES[rule],
                           better=None if not w else round(w["net"] - actual, 2))      # > 0: the rule cost money today
        _save(d, _path(dt.date.fromisoformat(d["day"]), d["index"]))
        n += 1
    return n



def neutral_why(why):
    """App-facing exit reason without the rule's details."""
    if not why:
        return why
    return "Stop-loss" if str(why).startswith("SL") else "Time exit" if "15:15" in str(why) else \
        "5-min check failed" if str(why).startswith("5-min") else str(why)


# Instruments dropped from INDEXES whose closed paper trades must stay in the book (ids as they were when live).
RETIRED = {"BAJFINANCE": {"file": "bajfinance", "id": "OF"}, "JINDALSTEL": {"file": "jindalstel", "id": "OJ"},
           "POLYCAB": {"file": "polycab", "id": "OY"}, "RBLBANK": {"file": "rblbank", "id": "OR"},
           "TCS": {"file": "tcs", "id": "OT"}}


def trades():
    """Every option paper trade as paper-book rows (papertrade/book.py), retired instruments included."""
    out = []
    picks = {}
    for index, ix in list(INDEXES.items()) + list(RETIRED.items()):
      for f in sorted(glob.glob(os.path.join(PICKS, "option-%s-*.json" % ix["file"]))):
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        if d.get("status") not in ("open", "closed"):
            continue
        out.append({"id": "%s-%s" % (ix["id"], d["day"]), "kind": "option", "index": index, "side": "long", "symbol": d["symbol"],
                    "industry": "%s option · expiry %s" % (index, d["expiry"]), "signal_date": d["day"], "expiry": d["expiry"],
                    "key": d.get("key"),             # the app prices an open trade itself from Upstox with it
                    "sl_price": d.get("sl_option"), "path": d.get("path") or [], "near": d.get("near") or [],
                    "priority": bool(d.get("priority")), "take": d.get("take"),
                    "pick": (index in picks.setdefault(d["day"], picks_of_day(d["day"])).values()) if "pick_ok" in d else None,
                    "pick_levels": [level_name(lv) for lv, ix in picks[d["day"]].items() if lv is not None and ix == index] if "pick_ok" in d else [],
                    "pick_ok": d.get("pick_ok"), "or_rvol": d.get("or_rvol"), "flow": d.get("flow"),
                    "nifty_move": d.get("nifty_move"), "early": d.get("early"),
                    "entry_date": d["day"], "entry_at": d["entry_at"], "entry": d["entry"], "qty": d["lot"],
                    "sl": None, "sl_note": ("Rs %s" % d["sl_option"]) if d.get("sl_option") else "Index %s %s" % ("below" if d["side"] == "CE" else "above",
                                                            format(d["sl_index"], ",.2f")),
                    "status": d["status"], "exit_date": d["day"] if d["status"] == "closed" else None,
                    "exit": d.get("exit"), "exit_reason": neutral_why(d.get("why")),
                    "exit_time": (d.get("exit_at") or "")[11:] or None,
                    "last": d["last"], "last_at": d["last_at"], "gross": d["gross"], "charges": d["charges"],
                    "net": d["net"], "flag": None, "targets": d.get("targets"), "target_hits": d.get("target_hits") or [],
                    "opt_high": d.get("opt_high"), "opt_high_at": d.get("opt_high_at"),
                    "mfe_pct": d.get("mfe_pct"), "mae_pct": d.get("mae_pct"), "regret": d.get("regret"),
                    "marks": [{"date": d["day"], "session": 1, "close": d["last"], "mark": d["last"],
                               "at": d["last_at"][11:], "day_pnl": d["gross"], "total_pnl": d["gross"]}]})
    return out
