# Step 6: risk desk (paper only; not investment advice)

Built: `research/risk_limits.json` (all numbers in one file) and `research/risk_desk.py` (sizing + every check,
self-test of 11 cases). Nothing live reads it: alerts, phone and paper book are unchanged.
Replay: the 407 trades of the current paper book (19 Nov - 21 Dec 2026), in entry order, through the desk on
Rs 10 lakh. Every strategy is UNPROVEN, so the budget is 0.25% = Rs 2,500 a trade.

## What the desk did with the paper book
With the 20% position cap (largest position now Rs 2.0 lakh, was Rs 9.46 lakh). Swing and one-a-day trades without an enforced stop are sized on the pick's suggested stop (your choice, 22 Dec;
90 trades). The book still holds them to the planned exit, so a real loss can be bigger than the sized risk.
| Book | Trades | Taken (sized) | Blocked | Book P&L Rs | Desk P&L Rs | Main block reason |
|---|---|---|---|---|---|---|
| Swing (stock of the day + top 10) | 170 | 52 | 118 | +2,30,908 | +22,276 | 4% open-risk cap full (101), sector cap (17) |
| Intraday 9:30 | 100 | 46 | 54 | +9,345 | +34,117 | open-risk / cash full, sector cap |
| Option pick (ITM, 1 lot) | 101 | 4 | 97 | -30,020 | -5,442 | one lot risks more than Rs 2,500 (88) |
| Momentum | 20 | 0 | 20 | +64,020 | 0 | its picks carry no stop at all |
| One-a-day / option buying | 6 | 3 | 3 | +1,290 | +47 | room / sector / lot risk |
| **All** | **407** | **105** | **302** | **+2,75,543** | **+50,998** | |
P&L includes open trades marked on 21 Dec. Drawdown never passed 0.79%, so no halving; no strategy was paused
(its last 20 trades never fell below its backtest's 5th-percentile band: swing -6.7%, intraday -0.72% a trade).
Open book now: 20 positions, open risk Rs 28,753 = 2.9% of capital (cap 4%); 105 trades shared a budget with a
correlated position (60-day correlation > 0.7).

## What this means
1. **The option pick does not fit the limits.** Its stop is on the index, so the whole premium is at risk:
   one lot costs Rs 3,058 - 51,920 (median Rs 18,850) against a Rs 2,500 budget. Real losses were smaller
   (median loser Rs 2,820, 5th-worst-percent Rs 6,232, worst Rs 15,961), but the desk cannot know that in advance.
2. **Swing has no enforced stop** (since 23 Nov by design). It is now sized on the pick's suggested stop; the
   tested rule still holds 10 sessions, so a gap or a fall through that stop is not capped. Momentum picks have
   no suggested stop, so the desk still blocks them.
3. **Too many signals for the risk.** At Rs 2,500 a trade and a 4% cap, at most 16 positions can be open; the
   books produce about 18 entries a day and swing holds 10 days. The replay takes them first-come; a ranking
   (Step 5 screener) would decide which.
4. **Risk sizing can make huge intraday positions.** A tight stop gave one MIS trade Rs 9.46 lakh notional.
   Fixed with a 20% (Rs 2 lakh) cap per position.

## Decisions (all three settled 22 Dec)
- Options: DECIDED 22 Dec - stay blocked at 0.25%. The pick loses on real option candles (about -Rs 613 a trade)
  and in the paper book (-Rs 30,020); testing a premium stop just to fit the limits would add a trial to a losing rule.
- Swing: DECIDED 22 Dec - size on the pick's suggested stop. Momentum: no stop to use; stays blocked unless it gets one.
- Position cap: DECIDED 22 Dec - 20% of capital (Rs 2 lakh) per position. It only shrinks positions.

## What I'm unsure about
- Drawdown uses closed trades only (open marks not counted); fine at today's 0.8%, would lag in a fast fall.
- Index options on different indices are treated as one cluster; share sectors come from the NIFTY-500 list
  (one open position has no sector: UNKNOWN).
- Desk P&L scales each paper trade's net by the new quantity; charges are not recomputed per size.

## Next step
Step 7 (acceptance gate) on whatever survives.
