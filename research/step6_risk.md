# Step 6: risk desk (paper only; not investment advice)

Built: `research/risk_limits.json` (all numbers in one file) and `research/risk_desk.py` (sizing + every check,
self-test of 11 cases). Nothing live reads it: alerts, phone and paper book are unchanged.
Replay: the 407 trades of the current paper book (19 Nov - 21 Dec 2026), in entry order, through the desk on
Rs 10 lakh. Every strategy is UNPROVEN, so the budget is 0.25% = Rs 2,500 a trade.

## What the desk did with the paper book
| Book | Trades | Taken as is | Resized | Blocked | Book P&L Rs | Desk P&L Rs | Main block reason |
|---|---|---|---|---|---|---|---|
| Swing (stock of the day + top 10) | 170 | 0 | 33 | 137 | +2,30,908 | +29,420 | no stop (90), 4% open-risk cap full (36), sector cap (11) |
| Intraday 9:30 | 100 | 0 | 32 | 68 | +9,345 | +35,131 | open-risk / cash full (54), sector cap (14) |
| Option pick (ITM, 1 lot) | 101 | 4 | 0 | 97 | -30,020 | -2,312 | one lot risks more than Rs 2,500 (88) |
| Momentum | 20 | 0 | 0 | 20 | +64,020 | 0 | no stop |
| One-a-day / option buying | 6 | 0 | 1 | 5 | +1,290 | -1,539 | room / lot risk |
| **All** | **407** | **4** | **66** | **337** | **+2,75,543** | **+60,700** | |
P&L includes open trades marked on 21 Dec. Drawdown never passed 0.83%, so no halving; no strategy was paused
(its last 20 trades never fell below its backtest's 5th-percentile band: swing -6.7%, intraday -0.72% a trade).
Open book now: 17 positions, open risk Rs 38,874 = 3.9% of capital (cap 4%); 39 trades shared a budget with a
correlated position (60-day correlation > 0.7).

## What this means
1. **The option pick does not fit the limits.** Its stop is on the index, so the whole premium is at risk:
   one lot costs Rs 3,058 - 51,920 (median Rs 18,850) against a Rs 2,500 budget. Real losses were smaller
   (median loser Rs 2,820, 5th-worst-percent Rs 6,232, worst Rs 15,961), but the desk cannot know that in advance.
2. **Swing and momentum have no enforced stop** (swing since 23 Nov by design: the tested rule holds 10 sessions
   without one). A trade without a stop cannot be sized by "risk to the stop", so the desk blocks them.
3. **Too many signals for the risk.** At Rs 2,500 a trade and a 4% cap, at most 16 positions can be open; the
   books produce about 18 entries a day and swing holds 10 days. The replay takes them first-come; a ranking
   (Step 5 screener) would decide which.
4. **Risk sizing can make huge intraday positions.** A tight stop gave one MIS trade Rs 9.46 lakh notional
   (median Rs 2.3 lakh). The brief has no position-size cap; I did not add one.

## Decisions for you (nothing changed until you say)
- Options: keep blocked at 0.25%, or size them by a premium stop (would need a test), or by a stress loss.
- Swing / momentum: size by the pick's suggested stop (not enforced), by a stress loss (e.g. worst 5% of 10-day
  losses in the backtest), or enforce the stop (changes the tested rule).
- Add a cap per position (for example 20% of capital = Rs 2 lakh)?

## What I'm unsure about
- Drawdown uses closed trades only (open marks not counted); fine at today's 0.8%, would lag in a fast fall.
- Index options on different indices are treated as one cluster; share sectors come from the NIFTY-500 list
  (one open position has no sector: UNKNOWN).
- Desk P&L scales each paper trade's net by the new quantity; charges are not recomputed per size.

## Next step
Your three decisions above, then Step 7 (acceptance gate) on whatever survives.
