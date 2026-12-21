# Phase 2, candidate C: 5-min check and T3 on REAL option prices

Branch `research/pick-diagnosis`. No live code changed. Paper research, not investment advice.

## Verdict: keep the 5-min check (no improvement found)

Phase 1's biggest "cause of loss" (5-min check exits, about −₹3.96 lakh on MODEL prices) is a **model artefact**.

| | dropping the 5-min check |
|---|---|
| MODEL said | **+₹1,004 a trade** better (t 1.7) |
| REAL prices, same 67 trades | **+₹102 a trade** better (t 0.2), which is noise |
| REAL, near-month contracts only | **−₹102 a trade**, i.e. worse |

**Why the model was wrong:**
- The model fires the 5-min check on 35 of 65 trades; real prices fire it on 21 of 67.
- In the model, trades cut by the check would have recovered +₹1,865 on average.
- On real prices they recover only +₹324 on average (median **−₹2,238**). Most cut trades really do keep falling.
- The model prices the entry about 1.2% too cheap (median), which matches the known buyer bias.

**T3 +30% target:** removing it gives +₹254 a trade on real prices (t 1.2). T3 hit only 4 times, so this is unproven. Keep T3.

## Data

| Item | Detail |
|---|---|
| Prices | REAL: Upstox 1-minute candles of the actual ITM-2 option. MODEL: the same trades re-priced with Black-Scholes, using IV from that contract's previous-day close. Reported side by side, never pooled. |
| Window | 16 Nov – 18 Dec 2026, the only real data available. Upstox does not serve expired contracts, and the Dec-29 series trades thinly before 25 Nov. |
| Trades | 8 pick stocks, 71 confirmed entries; 67 had a traded option at entry; 53 on the near-month contract; 7 picks |
| Rules | Signal, filters, pick and exits are the same code as the Phase 1 replay (verified 55/55 against live decisions) |
| Costs | Zerodha charges plus 0.5% (1x) or 1% (2x) slippage per side |
| Control | Coin flip: the opposite ITM-2 option entered at the same minute with the same exits. Its own-low stop is usually above entry, so it gets a 30% stop instead (shortcut). |

## Results: all 67 real trades, net ₹ a trade

| exits | REAL 1x | REAL 2x | REAL PF | REAL t | MODEL 1x | coin-flip REAL 1x |
|---|---|---|---|---|---|---|
| live (5-min check + T3) | **−613** | −1,009 | 0.72 | −0.97 | −533 | −2,257 |
| no 5-min check | −511 | −908 | 0.82 | −0.64 | **+471** | −2,085 |
| no T3 | −359 | −756 | 0.84 | −0.48 | −373 | −2,276 |
| neither (stop / 15:15 only) | −387 | −784 | 0.87 | −0.45 | **+459** | −1,696 |

- **Every exit variant loses on real prices in this window**, including the current rule at −₹613 a trade. The live paper records show the same (−₹527 a trade).
- **Picks (7 trades):** dropping both exits gives +₹4,883 vs +₹667. That rests on one trade, LAURUSLABS 17 Nov, which made +₹13.7k when held instead of being cut. It proves nothing.
- **Signal vs coin flip:** the signal loses less than the control (−613 vs −2,257). But the control's stop is a shortcut, so treat this only as a hint that the direction call is better than random.

Full tables: `DATA/research/realcandles_tables.md`. Rebuild in about 10 s from cache:
`python -m research.pick_realcandles && python -m research.pick_realcandles_report`.

## Caveats

1. **The sample is very small:** 67 trades over 4.5 weeks. Nothing here passes a significance test either way.
2. **The window overlaps the data the 5-min check was chosen on** (27 Nov – 11 Dec live trades). The "keep" result is therefore not independent evidence that the check helps. It only shows that the model's case for dropping it does not hold up.
3. **Before 25 Nov the rows use the next-month contract**, which has a different expiry from the one the live rule trades. The near-month-only rows give the same answer.

## What this changes in Phase 1

- **Cause #1 is withdrawn.** The 5-min check is not a real loss source.
- **Model-based exit conclusions in general**, including "hold to 15:15 is better", should be treated as unreliable.
- **Causes #2–4 are pre-entry filters, not exit timing:** gap against the trade, low opening volume and narrow range. They may survive better, but they still need real-price or forward checks.
