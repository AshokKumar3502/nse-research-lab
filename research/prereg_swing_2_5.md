# Fixed before any return was looked at: 2-5 day swing ideas (T-10)

Paper research only. Code: `research/swing_2_5.py`. Signals are known at session t's close; entry is t+1's open.

**Stocks:** that day's top 500 by 60-session turnover, price Rs 20 or more.

| Idea | Signal |
|---|---|
| A results jump | Results day (after 15:30 counts as the next session): up 4%+, turnover 2x its 60-day average, close in the top 25% of the day's range, NIFTY above its 200-day average. All prices. |
| B A + delivery | DROPPED before testing: 20 signals in 2017-22 and 6 in 2023-26 cannot reach 200 trades. Its 2 variants still count as tries. |
| C volume breakout | Close above the highest high of the previous 10 sessions, volume 2x the average of the previous 20, close in the top 25% of the range, delivery % above its previous 20-day average, NIFTY above its 200-day average. |
| D big-player buying | Bulk + block deals of the day, clients on both sides of the same stock dropped, buys less sells Rs 5 crore or more. WEAK DATA: bulk deals from 2018 (few stocks before 2022), block deals from 2022, some lists cut at 70 rows. A block deal lists both sides, so it rarely adds to the net. |

**Variants:** hold 3 and 5 sessions, sold at the last day's close, with a stop 2 x 14-day ATR below the buy (at the open if it gaps through).
The same variants without a stop are shown for information and cannot be chosen.
**Account:** Rs 10 lakh, 5 slots, 1% risk, at most Rs 2 lakh a stock. When slots are short, the highest volume (A: turnover) against normal goes first.
Every number in the gate is on the trades this account takes. All signals are shown beside it.
**Skips:** stocks in the F&O ban on the entry day (lists exist from 2022), and for C and D a results day inside the hold.
The filing date stands in for the announced date. No ASM/GSM history exists, so those stocks cannot be skipped.
**Known limit:** prices start in Nov 2016, so NIFTY's 200-day average is built on fewer days until Sep 2017.

**Order:** 2017-2022 first. The 2 variants with the highest t, among those with a positive net at 0.10% slippage, go to 2023-2026, which is run once.
**Tries:** 348 logged + 8 = 356. Hurdle = `lab.skeptic.t_hurdle(356)`. Deflated Sharpe uses 356.

**Pass, all needed:** in 2017-22 t at or above the hurdle; in 2023-26 at 0.10% slippage: net above 0; net above NIFTY's average over the same days;
net above random stocks (p < 0.05); t above 1.65; more than half the years positive; positive without the best 5% of trades; 200+ trades.
Otherwise REJECTED. No re-tuning.
