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
