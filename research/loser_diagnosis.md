# Pick of the day: why it loses (Phase 1 diagnosis)

Branch `research/pick-diagnosis`. Nothing in the live code was changed. Paper research only, not investment advice.

## What was tested

| | MODEL PRICE | REAL PRICE |
|---|---|---|
| Source | `research/pick_replay.py`: replays the live rule (9:45 range, 3-min confirm, NIFTY 0.2% skip, volume levels, order flow, own-low stop, 5-min check, T3 +30%, 15:15). Option prices use Black-Scholes with each strike's IV from the previous day's bhavcopy. | `research/pick_real.py`: the phone's paper records in `state/picks/option-*.json` |
| Period | 1 Feb 2022 to 18 Nov 2026 | 20 Nov to 21 Dec 2026 |
| Trades | 546 picks (ITM-2); 4,082 confirmed entries on all 10 instruments | 104 entries across rule v1–v3; only 3 marked picks |
| Costs | Zerodha charges plus 0.5% (1x) or 1% (2x) slippage per side | Live net minus the same slippage |

- **Parity check:** the replay matched 55 of 55 live decisions on 14–21 Dec (side and entry minute). The NIFTY move matched exactly. There was one order-flow flip (GODREJPROP, 15 Dec), caused by a candle data revision.
- **SENSEX:** left out of the MODEL rows because there is no BSE option bhavcopy.
- **Not mixed:** MODEL and REAL results are reported separately and never combined.

Full tables: `DATA/research/phase1_tables.md`, rebuilt by `python -m research.pick_diagnose` in about 6 s.

## Headline numbers

| | trades | win % | avg win | avg loss | net/trade 1x | net/trade 2x | PF | max DD | t |
|---|---|---|---|---|---|---|---|---|---|
| MODEL pick, ITM-2 | 546 | 31% | +5,406 | −2,111 | **+243** | −43 | 1.17 | −61,095 | 1.21 |
| MODEL pick, ATM | 538 | 32% | +3,822 | −1,509 | +186 | −1 | 1.18 | −37,306 | 1.28 |
| MODEL all confirmed entries | 4,082 | 29% | +4,268 | −1,760 | −30 | −281 | 0.98 | −385,863 | −0.50 |
| REAL all entries (v1–v3) | 104 | 35% | +4,056 | −2,952 | **−527** | −722 | 0.73 | −72,439 | −1.26 |
| REAL marked picks | 3 | 0% | – | −3,571 | −3,571 | −3,714 | – | – | – |

- **The model pick is not proven.** It makes +₹243 a trade at 1x slippage, but at 2x it loses ₹43, and t = 1.2.
- **By year:** 2024 +99, 2025 −85, 2026 +619. There is no steady edge.
- **Break-even win rate:**

  | slippage | break-even win rate | actual win rate |
  |---|---|---|
  | 1x | 28.1% | 31.3% |
  | 2x | 31.5% | 31.0% |

  The rule sits right on the edge.
- **Payoff shape:** the median own-low stop sits **32%** below entry, while T3 is +30%. That is reward:risk 0.93. The rule only works because 50% of exits come from the 5-min check, which cuts losses early to about −₹1,441.

## Top 5 causes of loss (MODEL PRICE, picks, ITM-2)

Losing picks: **375 trades, −₹7.92 lakh in total.** A single loser can fall into more than one cause.

| # | Cause | Trades | ₹ effect | Evidence |
|---|---|---|---|---|
| 1 | ~~**5-min check exits.**~~ **WITHDRAWN 21 Dec: model artefact (see realcandles_exits.md).** The option is below entry 5 minutes after entry, so the trade is cut. | 275 losers (50% of picks) | −₹3.96 lakh, half of all losses | Switching the check off alone would give **+₹758/trade instead of +₹231** (+₹2.93 lakh over 556 trades): it mostly cuts trades that later recover. ⚠ This is the result most likely to be a model artefact, because the model has no intraday IV drop and no bid-ask spread. REAL check: 12 trades, −₹1,061 each. It must be tested on real option candles before anything changes. |
| 2 | **Gap against the trade above 0.5%.** For example, a CE breakout after a gap-down open. | 109 picks | −₹1,006/trade, about −₹1.10 lakh net (losers −₹2.14 lakh) | Win rate 22%, PF 0.49, t −2.5. Gap *with* the trade: +₹1,416/trade, t 2.6. The same pattern holds on all 4,082 entries (−310 vs +417). |
| 3 | **Low opening volume.** Volume level "1x", the weakest that still passes the filter. | 261 picks | −₹417/trade, about −₹1.09 lakh | 2x+ picks: +₹1,242/trade, t 3.0, PF 2.0. Same on all entries: 2x+ +772, the rest negative. Removing the volume filter entirely drops the pick from +231 to +33, so volume is the rule's strongest part. |
| 4 | **Narrow or normal opening range.** Width below 1.25x the 60-day median. | 239 picks | about −₹0.77 lakh (−270 and −335/trade) | Wide ranges (>1.25x): +₹684/trade, t 2.2. Same on all entries (+343 vs −166/−191). This matches the earlier "wide-range" memory note. |
| 5 | **Tight own-low stop** (under 25% below entry), plus **giving back gains**. | 153 picks with a tight stop; 56 losers had first reached T1 (+10%) | Tight stop about −₹0.75 lakh; give-back losers −₹1.77 lakh | Stops under 15%: −₹1,779/trade (16 trades). A tight stop means the 9:15–9:44 option range was small, so the option gets shaken out. Stops above 40%: +₹1,050/trade. |

### Other findings that are not top-5 causes

- **The T3 +30% target cuts winners.** Holding to 15:15 instead would give +₹716/trade vs +₹231. This matches the earlier note that hold-to-15:15 is better but decaying. It is also a possible model artefact, for the same reason as cause 1.
- **The own-low stop barely matters.** Only 24 exits change, worth +₹14k. This agrees with the ITM-2 stop-cap test.
- **ITM-2 vs ATM:** +₹25k over about 548 trades, but a bigger drawdown (−61k vs −37k). The difference is noise.
- **3-min confirmation:** only +₹4k vs entering at the breakout, but it blocks 509 trades. It neither helps nor hurts.
- **NIFTY 0.2% skip:** +₹19k. Small.
- **Order-flow check:** +₹28k. Small.
- **Expiry day:** −₹588/trade, but only 25 picks.
- **PE picks:** −₹77/trade vs CE +₹495. That is likely 2022–26 market drift, not a rule effect.
- **Instruments:** BSE −650, ABB −270 and LAURUSLABS −229 lose; GODREJPROP +1,094 and ADANIENT +900 win. These are small samples, so this is not a reason to drop any stock.
- **Confluence score 7–8:** +₹993/trade (114 picks), and 7–8 on all entries gives +613. The score largely repeats causes 2–4, because it already contains gap, volume and width checks.

### REAL PRICE: what the live records add

| exit (REAL) | trades | net/trade | total |
|---|---|---|---|
| SL (option back to its 9:15–9:44 low) | 26 | −3,954 | **−₹1.03 lakh** |
| Target T3 | 15 | +4,641 | +₹69.6k |
| 15:15 | 46 | −175 | −₹8k |
| 5-min exit | 12 | −1,061 | −₹12.7k |

- **Stop exits are the main cost in live records.** Most REAL rows are rule v1, which had no 5-min check. This is why the 5-min check exists, and it conflicts with cause 1's "switch it off". It needs a real-candle test.
- **The sample is very small:** 104 trades over one month and 3 rule versions. All 3 marked picks lost: GODREJPROP 21 Dec, plus 14 and 17 Dec. That proves nothing either way.

## Caveats

1. **These are model prices, which flatter option buyers** (see the earlier notes on the model's buyer bias). The two biggest "fixes" are dropping the 5-min check and dropping T3. Both are exactly the kind of result a model without intraday IV moves and spreads would overstate.
2. **This was a wide search.** 13 split dimensions and 8 ablations were run, about 50 buckets in all. With that many buckets, t ≈ 2–3 on a slice is expected by chance. All slices were counted in `research/variant_log.csv`.
3. **2022–26 is not clean.** The volume, width and score filters were themselves chosen on this period. Causes 2–4 are therefore partly in-sample. Gap direction (cause 2) is the newest of the three.
4. **The T3 ablation pick is close but not identical.** It is rebuilt with the filters only, giving 556 trades vs 546 in the replay, because the replay's pick ordering is slightly different.

## Suggested Phase 2 candidates (not started, waiting for your review)

| Candidate | What it would test | Needs |
|---|---|---|
| A | Gap-against skip: skip a pick when the opening gap is more than 0.5% against the side | One new variant |
| B | Volume floor: require rvol ≥ 2x for the pick, or rank by rvol first | Overlaps the old "pick-one-rvol" note |
| C | 5-min check and T3 vs hold-to-15:15 | **Must be on real option candles**: Upstox history for the strikes actually picked, plus a coin-flip control |
| D | Wide-range-only pick | |

Each candidate would run walk-forward with a gap, at 1x and 2x slippage, with DSR using the full variant count. The champion stays unchanged until you approve.
