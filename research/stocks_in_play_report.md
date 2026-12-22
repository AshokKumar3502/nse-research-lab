# Stocks in Play: report (paper research only; not investment advice)

Rules: `research/prereg_stocks_in_play.md`, committed (bb3fa78) before any run. Code: `research/stocks_in_play.py`,
`research/sip_report.py`; tests `tests/test_stocks_in_play.py` (8 look-ahead / fill tests, all pass).
Data: Upstox 1-minute bars 2022-01-03 .. 2026-12-18, F&O universe of the previous session, dated F&O ban list
(1,232 NSE archive files, none missing). **Minute data misses delisted / merged stocks** (PEL, IDFC, HDFC, GSPL,
MINDTREE ...: 2.4% of F&O stock-days in 2022, 0.3% in 2025-26).
One bet = one day. Full hurdle t 3.80 (349 trials); with only these 4 versions it would be 2.50.

## Verdict: REJECTED
The chosen version D (0.5-ATR stop + NIFTY filter) is about break-even in both periods: t 0.28 in 2022-24
(hurdle 3.80) and t 0.13 in 2025-26. It loses at 0.10% slippage, profit factor 1.01, and loses money without
its best 5 days. High volume does beat low volume and random stocks, but only because they lose more;
it does NOT beat the same picks with a random side.

## 1. Versions (risk Rs 500 a trade, slippage 0.05% a side unless stated)
| Period | Version | Trades | Win % | Avg win | Avg loss | Net % a trade | PF | Max DD | t | Cost-skipped | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2022-24 | A 0.1 ATR | 1 | 0 | - | -581 | -1.33 | - | - | - | 2,665 | NO TRADES (cost rule) |
| 2022-24 | B candle | 2,306 | 44.6 | 398 | -358 | -0.055 | 0.90 | -56,647 | -1.89 | 323 | FAIL |
| 2022-24 | C 0.5 ATR | 2,161 | 41.1 | 630 | -474 | -0.055 | 0.93 | -65,903 | -1.16 | 485 | FAIL |
| 2022-24 | **D C+NIFTY** | 1,157 | 43.6 | 636 | -479 | +0.015 | 1.03 | -26,231 | 0.28 | 276 | chosen; FAILS hurdle |
| 2022-24 | D @0.10% | 423 | 44.0 | 541 | -468 | -0.104 | 0.91 | -17,160 | -0.74 | 1,010 | FAIL |
| 2025-26 | **D (the one holdout run)** | 741 | 44.1 | 587 | -457 | +0.012 | 1.01 | -24,276 | 0.13 | 173 | **REJECTED** |
| 2025-26 | D @0.10% | 307 | 45.3 | 529 | -451 | -0.053 | 0.97 | -14,326 | -0.22 | 607 | loses |
| 2025-26 | A (info) | 4 | 50 | 344 | -564 | +0.115 | 0.61 | -582 | -0.42 | 1,687 | info only |
| 2025-26 | B (info) | 1,526 | 46.8 | 349 | -319 | +0.009 | 0.96 | -27,623 | -0.57 | 139 | info only |
| 2025-26 | C (info) | 1,358 | 44.0 | 588 | -450 | +0.038 | 1.03 | -27,176 | 0.36 | 318 | info only |

Deflated Sharpe of D: 0.003 (dev) / 0.002 (holdout) with N = 349; 0.22 / 0.18 even with N = 4. Needs 0.95.
Version A is untradable: a 10%-of-ATR stop is smaller than 5x the round-trip cost on almost every trade.

## Controls for D (same days, same rules, 0.05% slippage)
| Control | 2022-24 Rs a session | 2025-26 Rs a session | 2025-26 net % a trade |
|---|---|---|---|
| **D (top-5 rvol)** | **+10.8** | **+5.6** | +0.012 |
| 5 random F&O stocks (20 draws) | -112.4 | -89.4 | -0.131 |
| 5 lowest-rvol stocks | -216.7 | -168.1 | -0.245 |
| Same picks, random side (20 draws) | -6.3 | -11.0 | -0.027 |
| Current 09:30 model (own cost 0.206%) | - | - | -0.181 (t -4.96) |
D beats every control on paper, but its margin over random side (+Rs 17 a session) is far inside the noise:
D itself has t 0.13. Beating controls was required AND t / PF / best-days; those fail.

## 2. Breakdowns of D
| | 2022-24 trades / net Rs / t | 2025-26 trades / net Rs / t |
|---|---|---|
| 2022 / 2023 / 2024 | 450 / +10,474 / 0.70; 296 / +9,920 / 0.58; 411 / -12,491 / -0.76 | |
| 2025 / 2026 | | 335 / -8,635 / -0.74; 406 / +11,358 / 0.69 |
| Long | 541 / -30,792 / -2.03 | 359 / -19,336 / -1.51 |
| Short | 616 / +38,695 / 1.63 | 382 / +22,060 / 1.40 |
| rvol 2-3 | 72 / -2,670 / -0.45 | 39 / -4,725 / -1.59 |
| rvol 3-5 | 353 / -6,253 / -0.53 | 183 / -96 / -0.01 |
| rvol 5+ | 732 / +16,825 / 0.68 | 519 / +7,544 / 0.44 |
| Results day | 249 / +34,097 / 2.37 | 209 / -8,804 / -0.97 |
| Other days | 908 / -26,195 / -1.16 | 532 / +11,527 / 0.64 |

The results-day lead in 2022-24 (t 2.37) reversed in 2025-26: a clear example of why subgroups found after
the fact are not rules.

## 3. Without the best days / trades (D, Rs)
| | 2022-24 | 2025-26 |
|---|---|---|
| Total | +7,902 | +2,723 |
| Without best 5 days | -25,491 | -23,326 |
| Without best 5% of trades | -1,08,487 | -64,650 |

## 4. Activity and costs (D)
| | 2022-24 | 2025-26 |
|---|---|---|
| Trades a month | 32.1 | 30.9 |
| Gross P&L / costs (Rs) | +89,102 / 81,200 | +54,133 / 51,410 |
| Costs as % of gross winning trades | 22.7% | 23.9% |
| Costs as % of net gross P&L | 91% | 95% |
Costs eat about 90-95% of the gross edge. Small gross edge, not enough after charges and slippage.

## What I'm unsure about
- Fills at the exact trigger are optimistic on fast 09:20 bars; real fills would be worse, so this flatters D.
- Minute prices are back-adjusted; rupee sizing uses them (tiny effect on quantity, none on returns).
- Short side was positive in both periods (t 1.63, 1.40). Found after the fact, below any hurdle; it would
  need its own pre-registration and is not a reason to rescue this rule.

## Next step
Nothing to paper-trade; no Telegram card is built. Rule stays REJECTED.
