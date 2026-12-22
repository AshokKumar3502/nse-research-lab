# Step 7: acceptance gate (paper research; not investment advice)

Every strategy that sends cards, is paper-tracked or is shadow-recorded, through the SAME checks
(`research/step7_gate.py`, results in `data/research/step7_gate.json`). N = 349 trials, t hurdle 3.80, DSR >= 0.95,
>= 200 trades, profitable at 1x and 2x costs, 2/3 of years positive, positive without the best 5% of trades,
beats NIFTY (real NIFTY over the same window) and a random pick. One bet = one period.

## Verdict: nothing passes. No PAPER CANDIDATE, so no 60-day / 50-trade forward test starts.

| Strategy | Status today | Prices | Trades | Net a period | t | DSR | First failed checks | Label |
|---|---|---|---|---|---|---|---|---|
| Option pick of the day (11 instruments) | live cards | real option candles | 67 | -1.87% | -1.10 | 0.00 | too few, loses | TOO LITTLE DATA (losing) |
| Plain 9:45 breakout (blue cards) | live cards | real minute, underlying | 10,518 | +0.04% | 2.02 | 0.18 | 2x costs, t, DSR, best 5% | SHADOW |
| Swing stock of the day | live cards | real daily | 195 | +1.52% | 1.83 | 0.12 | too few, t, DSR, years 5/8 | TOO LITTLE DATA |
| Swing top 10 (2-ATR stop) | app list | real daily | 1,960 | +0.66% | 1.58 | 0.09 | t, DSR, best 5% | REJECTED |
| Intraday 9:30 model | off since 14 Dec | real minute | 4,785 | -0.18% | -7.46 | 0.00 | loses | REJECTED |
| Results jump 5 days, 7% stop | off since 14 Dec | real daily | 509 | +0.38% | 1.07 | 0.03 | 2x costs, t, years 6/10 | REJECTED |
| A results jump 20 days | shadow record | real daily | 798 | +1.88% | 3.33 | 0.65 | t, DSR, years 6/10, concentration | SHADOW |
| E promoter buying | shadow record (feed empty) | real daily | 1,930 | +0.85% | 2.24 | 0.24 | t, DSR, halves, random | SHADOW |
| Fake breakout NIFTY/SENSEX | live cards | option model (20 Dec study) | - | - | ~0.75 | - | t | REJECTED (not recomputed) |
| Bulk-sell contrarian | paper cards | real daily (20 Dec study) | - | - | 2.2 | - | t | SHADOW (not recomputed) |
| NIFTY option ORB backtest | app backtest page | option model | 1,146 | +Rs 78 a trade | - | - | negative after model-bias correction | REJECTED |

Beats NIFTY (real NIFTY, same window): swing stock of the day +1.24% (t 1.57), swing top 10 +0.38% (t 1.05),
results jump 5 +0.15% (t 0.42), A +1.30% (t 2.56), E +0.11% (t 0.37). None is significant against 349 trials.

## What this says
- The strongest things we have are A (results jump, 20 days) and the swing stock of the day. Both make money on
  real prices and beat NIFTY, but neither clears the hurdle, and the stock of the day has only 195 non-overlapping trades.
- The option pick, the cards most alerts are about, loses on real option prices (67 trades).
- The plain breakout is positive on the underlying only before double costs and is flattered by how the 11
  instruments were chosen; on options it loses (memory: plain-bo-small-target).

## Corrections made in this step
- Step 4's "beats NIFTY" was really "beats the same day's average stock" (`excess_h`). Fixed with a real NIFTY
  comparison; E's edge over NIFTY shrinks from +0.52% to +0.11% a period. Labels unchanged.

## What I'm unsure about
- Fake breakout and bulk-sell numbers are from the 20 Dec studies, not recomputed here.
- The swing stock-of-the-day test uses every 10th day (non-overlapping holds); the live card picks every day,
  so its real sample grows ten times faster, but those trades overlap and are not independent.
- The option pick has only real candles from Nov-Dec 2026 (Upstox does not serve expired contracts).

## Next step (needs your approval)
Nothing qualifies for Step 8 (app and Telegram for a passed strategy). Options:
1. Keep everything as it is (live cards stay as the control, A and E keep shadow recording) and keep collecting
   forward data; re-run this gate monthly.
2. Turn off the cards of the strategies that lose on real prices (option pick, fake breakout), keeping their
   paper record.
3. Stop here for this round.
