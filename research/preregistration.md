# Pre-registration log

Each trial is written here BEFORE its first run: the idea, the market reason, the exact rule and thresholds.
Nothing below may be changed after results are seen. A changed threshold is a new trial with its own entry.

## T-2026-12-21-01: fo_long_buildup with all-expiry futures OI

- **Written:** 21 Dec 2026, before any run.
- **Why retest:** `swing/features.py` measures OI on the nearest-expiry future only. At every monthly rollover that OI collapses while the next month's builds up, so "OI up 10% in 5 days" partly measures rollover timing, not fresh positions. The original idea failed: 2,268 trades, −0.52% a period, t −3.09.
- **Market reason (unchanged):** price and total futures OI rising together over 5 sessions means new longs are being added. If they are informed, the move continues for a week.
- **The only change:** OI = the sum of all FUTSTK expiries on that date. Everything else stays as before:
  - Price direction from the nearest-expiry settle.
  - Same 5-session window.
  - Same filter: `fut_buildup_5d == 1 and oi_chg_5d > 0.1 and ret_5 > 0 and dist_ma50 > 0 and nifty_above_ma200 == 1 and not avoid`.
  - Rank by highest `oi_chg_5d`, top 10, hold 5 sessions, no ATR stop.
  - Same lab dataset, labels, costs and Skeptic checks.
- **Point in time:** OI is known after the close of day d. The lab labels enter at the next session, as for all lab ideas.
- **Hurdle:** the lab registry counts 25 trials, so this is trial 26 (Bonferroni t hurdle from `lab.skeptic.t_hurdle(26)`). The 9 Phase 1/2 pick tests and the 7 institution tests are logged separately in `research/variant_log.csv`.
- **Separate test version:** computed in `research/oi_allexp.py`. Live `swing/features.py` and the lab registry are not touched.
- **Pass:** Skeptic verdict PASS (all critical checks). Anything else means REJECTED; no retuning.

## Step 4 round (written 21 Dec 2026, before any run). Four new trials; D, C and F are not tested.

### Shared rules

- **Dropped:** D (bulk/block buying) was tested on 20 Dec: about a coin flip, t < 1, on 2022-26. A rerun without a new reason would be re-tuning. C was rejected in Step 1. F has about 80 events and PDF-only data.
- **Prices:** real share prices from the lab dataset (2017-01 to 2026-11-17).
  - Entry at the D+1 open; exit at the close of session D+hold.
  - CNC costs 0.44% a round trip (`swing.charges`); also checked at 2x.
- **Trial count:** N = 345. That is 340 already in `research/variant_log.csv`, plus these 4, plus T-01. Bonferroni t hurdle = `lab.skeptic.t_hurdle(345)` = 3.80.
- **Deflated Sharpe:** computed with N = 345. It must be at least 0.95.
- **Step 7 gate, applied in full:**
  - Profitable at 1x and 2x costs.
  - t at or above the hurdle.
  - DSR at or above 0.95.
  - Beats NIFTY on the same days (mean `excess_h` > 0, with t reported).
  - Beats a random pick from the same days' universe (p < 0.05).
  - Positive in at least 2/3 of years.
  - Still positive without its best 5% of trades.
  - Nearby parameters (±20%) positive in at least 70% of variants.
  - At least 200 trades, otherwise TOO LITTLE DATA.
- **Labels:** REJECTED / SHADOW (profitable and t ≥ 2 but fails the gate) / PAPER CANDIDATE (passes everything).

### T-2026-12-21-02 A: Results jump, exactly as specified

- **Rule:** `lab/ideas/results_jump.json` unchanged.
  - Results day: return ≥ 4%, turnover ≥ 2x its 60-day average, close in the top 25% of the day's range, NIFTY above its 200-day average.
  - Hold 20 sessions, no stop.
- **Reason:** post-earnings drift. Funds re-rate a surprise slowly, over weeks.
- **Note:** the earlier lab run gave +1.88% a period, t 3.33, but it failed the year-by-year check. This is a re-check against the honest hurdle, not a new idea.

### T-2026-12-21-03 B: Results jump confirmed by high delivery

- **Rule:** A's exact filter AND `deliv_z > 1.0` on the results day.
  - deliv_z is delivery % vs its own 20-day history, known at D's close.
  - Hold 20, no stop. Param `dz` = 1.0.
- **Reason:** a jump bought for delivery (investors keeping the shares), not intraday churn, is more likely informed and keeps drifting.
- **Difference from the old idea:** `results_drift_delivery` used 5% / 3x / 0.8 and a 10-day hold and got only 8 trades. B keeps A's thresholds and adds only the delivery condition.

### T-2026-12-21-04 E: Promoter open-market buying after disclosure

- **Data:** NSE SEBI-PIT disclosures (`corporates-pit`), 2018-01 to 2026-11, saved to `data/raw/pit/`.
- **Event:** rows with `personCategory` in {Promoters, Promoter Group}, `acqMode` = Market Purchase, `tdpTransactionType` = Buy, `secType` = Equity Shares. Summed per symbol per broadcast day (the `date` field). The event needs a summed `secVal` of at least Rs 1 crore (param `min_cr` = 1.0).
- **Timing:** D = the last trading session on or before the broadcast date. Entry at the D+1 open, which is always after the broadcast. Universe: the lab dataset (top-500 liquidity on D).
- **Hold:** 20 sessions, no stop.
- **Reason:** promoters know the business best. Buying in the open market with their own money, at market prices, is a costly and public signal. In SEBI-PIT disclosures it shows up days after the trade, so any information is slow to spread.

### T-2026-12-21-05 G: Swing model with all-expiry OI vs the current model

- **Rule:** `swing.model.walk_forward` (LightGBM, retrain every 3 months, 24-month minimum, 25-session embargo, target `excess_10`), run twice on the same lab dataset:
  - **Control:** current features.
  - **Trial:** `oi_chg_5d` and `fut_buildup_5d` replaced by the all-expiry versions from `research/oi_allexp.py`.
- **Compare:** the `model_top/stop` cohort (top 10 every 10 sessions, 2-ATR stop), net of costs, trial vs control, using `swing.model.cohorts`.
- **Pass:** the trial cohort passes the gate itself. Beating the control is only informative.
- **Reason:** the old OI feature mixes in monthly rollover noise. A clean OI signal might let the model rank stocks better.
