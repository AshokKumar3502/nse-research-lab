# Step 1: Foundation (21 Dec 2026)

Branch `research/pick-diagnosis`. No live rule, alert or phone code was changed. Paper research only, not investment advice.

## 1. Warehouse checks and missing days

**Problem found:** the quality check said "0 sessions behind", but its calendar is built from the equity table, which stopped at **19 Nov**. So the check could not see that every daily table was about 21 sessions old. Stock minute bars also had a hole from 19 Nov to 11 Dec (only NIFTY had bars), and the freshness check does not look for holes.

**Fixed with the project's own loaders**, using official NSE files and the Upstox history API:

| table | before | after | status |
|---|---|---|---|
| eq_daily, idx_daily | 19 Nov | **21 Dec** (21 new sessions) | ok, 0 missing |
| delivery | 19 Nov | **21 Dec** | ok, 0 missing (24 days NSE never published) |
| fo_futures, fo_options | 19 Nov | **21 Dec** | ok, 0 missing |
| participant_oi | 19 Nov | **21 Dec** | ok, 0 missing |
| minute_bars (stocks) | 18 Nov, plus a hole to 11 Dec | **18 Dec**, all 218 F&O stocks every day | WARN: 21 Dec not yet served by Upstox |

**Not fixed (suggestion):**
- The check should compare against NSE's holiday calendar rather than against eq_daily.
- It should also report per-day symbol counts for minute bars.

I did not change `warehouse/quality.py`; that is your call.

## 2. Institution study

Your patch is applied and committed (`fa7986e`), and its 4 tests pass. Real share prices, 201,324 breakouts in 287 F&O stocks, 2022 to 19 Nov 2026, cost 0.10% a round trip. The base breakout itself loses −0.06% to −0.07% a trade (t −4.3).

| input | 2022-24 gap (with − against) | t | 2025-on gap | t | verdict |
|---|---|---|---|---|---|
| oi (all expiries) | +0.003% | 0.11 | −0.026% | −0.83 | NO EDGE SHOWN |
| delivery | −0.001% | −0.03 | −0.012% | −0.28 | NO EDGE SHOWN |
| fii_idx | +0.045% | 1.04 | −0.024% | −0.47 | NO EDGE SHOWN |
| fii_stk | +0.108% | 2.50 | +0.027% | 0.52 | NO EDGE SHOWN |
| nifty | +0.108% | 2.52 | +0.057% | 1.02 | NO EDGE SHOWN |
| crowd | +0.127% | 2.09 | +0.057% | 0.80 | NO EDGE SHOWN |
| score 2+ / −2− | +0.141% | 2.89 | +0.007% | 0.12 | NO EDGE SHOWN |

The score's 2022-24 strength came from **2022 alone** (+0.114% a trade). From 2023 on, even the "with" bucket loses every year.

**Data note:** the study ran before the sync, so it ends 19 Nov. Re-running now would add only 18 sessions of minute data, which is too few to change anything.

## 3. fo_long_buildup with all-expiry OI (pre-registered trial T-2026-12-21-01)

Pre-registered in `research/preregistration.md` before the run. Code: `research/oi_allexp.py`. The live features and the lab registry are untouched. Same spec, same lab dataset (2017-01 to 2026-11-17), same Skeptic. Lab trial 26, so the t hurdle is **3.10**.

**The fix matters:** on 426,909 rows, the old nearest-expiry build-up sign disagrees with the all-expiry one **36% of the time**, and the "OI up 10%" test flips on 26% of rows.

| | trades | net / period | t | years positive | 2x costs | vs random | verdict |
|---|---|---|---|---|---|---|---|
| Control: nearest-expiry OI (as originally rejected) | 2,268 | −0.524% | −3.09 | 2 / 10 | −0.96% | p 0.63 | FAIL |
| **Trial: all-expiry OI** | 2,720 | **−0.333%** | −2.11 | 2 / 10 | −0.77% | p 0.25 | **FAIL, REJECTED** |

**Result:** correcting the OI makes the idea lose less, but it still fails 7 critical checks: profitable, significance, halves, years, cost ×2, random and robust. Fresh long build-up does not predict the next week. Per the rules, no retuning.

## 4. Paper results: state/picks vs docs/paper.json

Script: `research/reconcile_paper.py`. Every option trade is checked both ways (id, status, entry, exit, lot, net), and gross and charges are recomputed from entry and exit.

| check | result |
|---|---|
| Option trades the book reads | 101 in state, 101 in book, 0 field mismatches |
| Net, closed | state −₹30,020.25 = book trades −₹30,020.25 = book summary −₹30,020.25 |
| gross = (exit − entry) × lot | 0 errors |
| charges = charges(entry, exit, lot) | 0 errors |
| **Trades missing from the book** | **3**: BAJFINANCE 1080 PE 30 Nov (−₹2,785.51), JINDALSTEL 1160 CE 1 Dec (−₹2,706.15), JINDALSTEL 1140 PE 2 Dec (+₹1,069.82) |

**Why 3 trades are missing:** the book only reads instruments still listed in `nifty_orb.INDEXES`. BAJFINANCE and JINDALSTEL were removed later, so their closed trades fell out. The true option paper record is **104 trades, −₹34,442.09**, not 101 trades and −₹30,020. The fix is a small change to `optionlab/nifty_orb.trades()` (scan every `option-*.json`). That is live book code, so it waits for your approval.

**Other books:**

| book | state/picks | docs/paper.json | status |
|---|---|---|---|
| Swing | 18 pick files | 180 trades (10 a file) | consistent |
| Intraday | 10 pick files | 100 trades (10 a file) | consistent |
| Results jump (`rjump`, `rjump5`) | 19 files | 0 trades | **all 19 files have 0 picks** since 23 Nov. The rule has fired nothing yet (Q3 results start mid-Jan) and stopped writing files after 11 Dec. |
| Fake breakout, plain breakout, bulk sell | in state/picks | not in the book | Sent to Telegram but never counted in paper P&L |

## What I am unsure about

1. **Lab data:** the lab dataset still ends 17 Nov. `lab refresh` would rebuild it to 21 Dec. I didn't run it because it rewrites the dataset the registry results were computed on. It is harmless, but it changes the baseline.
2. **Trial counting:** the lab registry counts 25 trials, but this project has run far more.
   - `research/variant_log.csv` logs **340 variants**, most of them estimated from memory notes.
   - 267 earlier fair-value option-buying variants are not yet in that log; adding them gives about 600.
   - The Bonferroni t hurdle is **3.80** at 340 trials and **3.94** at about 600, against the lab's 3.10.
   - I suggest Step 7 uses the larger count.
3. **Results jump paper book:** it has produced 0 trades in 4 weeks. Strategy A ("start its paper book now") will need about 2-3 months of results season to reach even 50 trades.

## Next step (after your approval)

Step 2: agents. Reuse lab-data-steward, lab-hypothesis, lab-skeptic and lab-institution, and add lab-risk and lab-execution. The agent that proposes an idea cannot approve it.

Two small fixes are waiting for your yes:
- (a) the book bug that drops the 3 option trades;
- (b) the warehouse check that misses month-long gaps.
