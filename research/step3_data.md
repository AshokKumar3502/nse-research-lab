# Step 3: New data — what exists, officially, with history (21 Dec 2026)

Probe: `research/data_probe.py`, one small request per source, about one a second; output in `DATA/research/data_probe.json`. All sources are NSE's own website, API or archive, read through the project's existing cookie session. Nothing was worked around. Paper research only.

## What exists

| dataset | source | history? | known-when date (for no look-ahead) | verdict |
|---|---|---|---|---|
| **Bulk deals** | NSE `historicalOR/bulk-block-short-deals` + daily `bulk.csv` | **Yes.** Already downloaded: 2018–21 (F&O stocks, 758 symbol-years) and 2022–26 (all stocks, 3,911 symbol-years). Now saved in `data/raw/deals/` (it was only in a temporary folder). | Deal date; published after the close → use from the next session | **USABLE**. Caveat: a day's list caps at 70 rows; 143 of 5,132 calls hit the cap, 12 failed. |
| **Block deals** | same API | **Yes**, 2022-01 to 2026-11 (1,209 days saved); 2018 also answers (12 deals in Jan 2018) | Deal date, next session | **USABLE** |
| **Insider trading (SEBI PIT)** | NSE `corporates-pit` | **Yes**: Jan 2018 3,831 rows, Jan 2024 693, Jun 2025 1,819. Fields: buyer category (promoter / director / employee), mode (market buy / sale / pledge…), shares, value, before/after % | `intimDt` (date the company told NSE) and `date` (NSE broadcast time). Trade at the next session after the broadcast. | **USABLE, with one open problem:** Nov–Dec 2026 and the no-date call return **0 rows**. Either NSE changed the recent feed or the session was throttled. Must be fixed before paper trading Strategy E. |
| **Takeover disclosures (SAST reg 29)** | NSE `corporate-sast-reg29` | **Yes**, Jan 2020: 269 rows (acquirer, promoter type, shares bought/sold, timestamp) | `timestamp` | **USABLE** as a second source for E |
| **F&O ban list** | NSE archive `fo_secban_DDMMYYYY.csv` | **Yes**: 2 Jan 2018 and 18 Dec 2026 both download | Published for the trade date, before the open | **USABLE** (one file a day, about 2,000 small requests for 2018–26) |
| **FII / DII cash flows** | NSE `fiidiiTradeReact` | **No: latest day only** (21 Dec: FII −₹9,429.67 cr, DII +₹7,654.64 cr) | After the close | **RECORD FROM NOW ON** (one row a day). NSDL publishes FPI-only daily history; there is no official free DII history. |
| **FII derivative statistics** | NSE archive `fii_stats_DD-Mon-YYYY.xls` | Yes, daily | After the close | Mostly already in `participant_oi`; not needed |
| **Index additions / removals** | NSE Indices press releases (PDF); today's constituents CSV | **No structured history.** Only today's list (`ind_nifty50list.csv`) plus PDF announcements | Announcement date (about 4 weeks before the effective date) | **TOO LITTLE / MANUAL.** It would mean hand-reading about 16 half-yearly PDFs (2018–26) for NIFTY 50 / Next 50: about 80 events, under the 200-trade gate. **Recommend skipping F.** |
| **Quarterly shareholding** | NSE `corporate-share-holdings-master` | **Yes**, per company: RELIANCE has 48 quarters (Dec 2015 – Sep 2026) | `broadcastDate` (e.g. 30 Sep 2026 quarter broadcast 21 Oct 2026) | **USABLE**, but one call per company (about 220 F&O stocks ≈ 4 minutes). Slow-moving: quarterly. |
| **Expired-option minute prices (Upstox)** | Upstox `expired-instruments` API (an Upstox Plus feature) | **Not tested.** The Upstox token lives only on the phone and in GitHub secrets, not on this PC. The normal history API serves **listed contracts only** (confirmed again today). | — | **UNKNOWN.** See the action for you below. |

## Recorder built: option bid/ask every minute from now on

`optionlab/opt_recorder.py` with launcher `deploy/recorder.sh`.

- **What it records:** every minute 9:15–15:30, one Upstox full-quote call for each active instrument (11 today). It takes the underlying plus the nearest expiry's ATM ±3 listed strikes, CE and PE, so ITM-2 is always included. The strikes re-centre every minute.
- **Fields saved:** bid, bid size, ask, ask size, last price, volume, OI and last-trade time. Candidates are recorded whether or not anything is traded. About 165 keys a minute, which is one API call (limit 500).
- **Output:** `$NSEWH_DATA/optsnap/<day>.csv`, gzipped at 15:30.
- **Separate process:** it runs apart from `phone.py`, so a crash or Upstox failure cannot stop the alerts. It stops after 30 failed minutes in a row.
- **Tested offline only:** the self-test passes and the strike selection was checked against today's contract lists. It has **not run against live Upstox**, because there is no token on this PC.

## What I am unsure about

1. **Insider feed:** why recent PIT months return 0 rows. I'll retry tomorrow morning before calling the feed broken.
2. **Recorder output stays on the phone.** Getting the files to the PC needs a decision: push a gzip a day to the repo (about 0.5–1 MB a day), or copy by hand.
3. **Bulk-deal caps:** 143 capped bulk-deal calls mean some deals are missing on the busiest days. The per-symbol-year download avoided most of them, but not all.

## Strategy shortlist for Step 4 (by data quality)

| | strategy | data | test trades possible | recommendation |
|---|---|---|---|---|
| A | Results jump, as specified, paper book now | results_dates + eq_daily | 798 backtest trades | **Yes.** The paper book currently has 0 trades: it has fired nothing since 23 Nov. |
| B | Results jump + high delivery | + delivery | subset of 798 | Yes |
| C | Fresh long build-up, all-expiry OI | fo_futures | thousands | **Already tested in Step 1: REJECTED.** Do not repeat. |
| D | Net bulk/block BUYING, next session | deals (saved) | about 300+ | Yes, but note: buying with funds tested about coin-flip on 20 Dec (t < 1). It counts as a new trial only with a new reason. |
| E | Promoter/insider open-market buying | PIT + SAST | likely 500+ (2018–26) | **Yes, the best new data**, once the recent-month gap is fixed |
| F | Index additions/removals | PDFs only | about 80 | **Skip:** too little data, manual |
| G | Swing model with corrected OI vs current | fo_futures | thousands | Yes (model retrain, not a filter) |

**My suggested 4–5 for Step 4:** A, B, E, G, plus D only if you want it re-checked. C and F are out.

## Action for you

To check expired-option prices, run this once in Termux on the phone. It prints only a status code and a count, never the token:

```
cd ~/nse-research-lab && . ~/.nse-phone.env && python -c "import os,urllib.request,json;r=urllib.request.Request('https://api.upstox.com/v2/expired-instruments/expiries?instrument_key=NSE_INDEX%7CNifty%2050',headers={'Authorization':'Bearer '+os.environ['UPSTOX_ANALYTICS_TOKEN'],'Accept':'application/json'});
try:
 d=json.load(urllib.request.urlopen(r,timeout=20));print('OK',len(d.get('data') or []),'expiries')
except Exception as e: print('NO',getattr(e,'code',type(e).__name__))"
```

`OK n expiries` means your plan includes expired-option history. `NO 401` or `NO 403` means it doesn't (it needs Upstox Plus, or a different token type).
