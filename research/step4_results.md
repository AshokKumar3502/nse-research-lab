# Step 4 results: 4 pre-registered trials (paper research, not investment advice)

All on REAL share prices from the lab dataset, rules exactly as written in `research/preregistration.md`
(T-02..T-05) before any run. N = 345 trials, t hurdle 3.80, DSR must be >= 0.95.
Scripts: `research/step4_tests.py` (A, B, E), `research/step4_swing_oi.py` + `research/step4_g.py` (G).

| Trial | Idea | Trades | Net a trade | t (hurdle 3.80) | DSR | Failed checks | Label |
|---|---|---|---|---|---|---|---|
| A | Results-day jump, hold 20 | 798 | +1.88% | 3.33 | 0.65 | t, DSR, years (6/10), best 5% = 85% of profit | SHADOW |
| B | A + high delivery | 15 | +2.13% | 0.52 | 0.00 | almost all | TOO LITTLE DATA |
| E | Promoter open-market buying >= Rs 1 cr, hold 20 | 1,930 | +0.85% | 2.24 | 0.24 | t, DSR, halves, no better than random (p 0.35), negative without best 5% | SHADOW |
| G | Swing model with all-expiry OI (top 10, 2-ATR stop, 10 days) | 1,960 | +0.69% | 1.62 | 0.09 | t, DSR, years, negative without best 5% | REJECTED |
| G control | Current swing model, same run | 1,960 | +0.66% | 1.58 | 0.09 | t, DSR, negative without best 5% | (control) |

Details per check: `data/research/step4_results.json`, `data/research/step4_g.json`.

## What this says
- Nothing passes. No PAPER CANDIDATE this round.
- A (results jump) is the strongest: it beats NIFTY (+1.30% a period, t 2.56; corrected in Step 7) and random picks, and survives double
  costs, but it is not significant against 345 trials, loses in 4 of 10 years and its profit is a few big winners.
- E (promoter buying) barely beats NIFTY (+0.11% a period, t 0.37; corrected in Step 7) and not a random stock bought on the same days; without the best
  5% of trades it loses. Its first half (2018-20) lost money.
- G: the cleaner OI feature changes almost nothing (+0.03% a trade). The swing model itself beats random (t 3.8)
  and the average stock (t 4.1; vs NIFTY only t 1.05, see Step 7) but its absolute return is not significant after costs and depends on a few trades.

## What I'm unsure about
- NSE's PIT feed returns almost nothing after April 2026, so E cannot be paper-tracked until that is explained.
- The lab universe is today's top-500 by liquidity on each day; delisted names are included in daily data, so
  survivorship is small here (unlike minute data).
- SHADOW means: record it, do not trade it. A and E are recorded each evening by `papertrade/shadow.py` (cloud evening job, no Telegram, not in the paper book); `python -m papertrade.shadow report` settles them.

## Next step (needs your approval)
Step 5 (screener) only makes sense with something that passed. Options: keep A and E in shadow (no alerts) and
move to Step 6/7 design, or stop new-idea testing this round.

## Correction (22 Dec, found in Step 7)
The "beats NIFTY" check above used `excess_h`, which the lab defines as the return minus the SAME DAY'S AVERAGE
STOCK, not NIFTY. Step 7 adds a real NIFTY comparison (NIFTY from D+1's open to the exit close). Labels do not
change; the numbers are corrected in the lines above and in `research/step7_results.md`.
