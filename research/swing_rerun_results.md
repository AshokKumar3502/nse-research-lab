# Step 2: the existing swing rules, tested honestly

Paper research, not investment advice. Lab dataset 2017-01-02 to 2026-11-17. No rule was changed or tuned. Code: `lab/honest.py`, `research/swing_rerun.py`.

- Buy the next open, sell the last hold day's close, all delivery charges including DP, 0.10% slippage a side (0.05% is in the JSON).
- Each signal day counts once in t. Hurdle t 3.80 (348 variants already logged). Holds overlap, so t is still somewhat generous.
- NIFTY = the index from the same entry open to the same exit close. Random = random stocks from the same day's top 500, same exits, same costs (p = chance of random doing as well).
- Account = Rs 10 lakh, 5 slots, 1% risk to 2 ATR, at most Rs 2 lakh a stock, no compounding, idle cash earns nothing. NIFTY buy-and-hold is over the same dates.

| Rule | Hold | Trades | Net a trade | NIFTY | Random (p) | t | Deflated Sharpe | Years up | Without best 5% | Account | NIFTY held | Account max fall | 2023-26 trades | 2023-26 net | 2023-26 t |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| vix_spike_buy | 20 | 120 | +5.70% | +5.61% | +7.03% (0.887) | 5.52 | 0.98 | 5/5 | +4.24% | +37.6% | +124.6% | -5.9% | 10 | +8.52% | 0.00 |
| washout_quality | 20 | 100 | +6.48% | +6.05% | +4.66% (0.067) | 4.03 | 0.88 | 6/6 | +4.72% | +28.4% | +142.9% | -4.0% | 30 | +4.47% | 1.84 |
| results_jump | 20 | 810 | +2.04% | +0.54% | +0.71% (0.000) | 3.42 | 0.68 | 7/10 | +0.34% | +39.9% | +202.9% | -22.6% | 413 | +2.75% | 4.83 |
| momentum_12_1 | 20 | 1120 | +2.25% | +0.91% | +0.52% (0.000) | 2.70 | 0.41 | 8/10 | +0.08% | +150.8% | +145.8% | -26.2% | 480 | +2.71% | 2.51 |
| model_top_regime_10d | 10 | 1460 | +1.10% | +0.28% | -0.08% (0.000) | 2.43 | 0.30 | 6/8 | -0.31% | +92.2% | +132.7% | -13.4% | 690 | +0.78% | 1.24 |
| model_top_10d | 10 | 1960 | +1.00% | +0.29% | -0.10% (0.000) | 2.24 | 0.25 | 6/8 | -0.44% | +127.6% | +132.7% | -13.7% | 960 | +0.95% | 1.66 |
| promoter_buying | 20 | 1930 | +1.15% | +1.29% | +1.07% (0.367) | 2.24 | 0.24 | 7/9 | -0.59% | +14.6% | +143.3% | -54.1% | 342 | +2.17% | 2.06 |
| one_a_day_5d | 5 | 1954 | +0.39% | +0.11% | -0.42% (0.000) | 2.11 | 0.20 | 7/8 | -0.78% | +33.0% | +132.7% | -16.2% | 961 | +0.12% | 0.51 |
| results_jump_10 | 10 | 810 | +0.92% | +0.42% | +0.23% (0.003) | 2.01 | 0.17 | 7/10 | -0.34% | +42.9% | +202.9% | -9.4% | 413 | +0.81% | 2.13 |
| momentum_low_vol_10 | 20 | 765 | +0.95% | +0.83% | +0.36% (0.057) | 1.52 | 0.08 | 5/10 | -0.37% | +31.9% | +157.6% | -61.0% | 326 | +1.34% | 1.20 |
| rjump5_all_prices | 5 | 810 | +0.26% | +0.10% | -0.39% (0.000) | 1.28 | 0.04 | 7/10 | -0.70% | +31.7% | +202.9% | -10.9% | 413 | -0.09% | 0.06 |
| rjump5_to_1000 (as published) | 5 | 512 | +0.58% | +0.24% | -0.21% (0.000) | 1.11 | 0.03 | 6/10 | -0.44% | +33.7% | +201.0% | -7.6% | 231 | +0.11% | -0.03 |
| delivery_accumulation | 10 | 747 | +0.44% | +0.32% | -0.12% (0.013) | 1.05 | 0.03 | 8/10 | -0.59% | +45.7% | +157.6% | -22.7% | 318 | +0.45% | 0.71 |
| results_jump_momentum | 10 | 513 | +1.08% | +0.59% | +0.31% (0.013) | 1.04 | 0.03 | 6/10 | -0.24% | +41.1% | +167.0% | -12.2% | 267 | +1.27% | 1.57 |
| calm_momentum | 10 | 1645 | +0.22% | +0.30% | -0.17% (0.013) | 0.70 | 0.01 | 6/10 | -0.83% | +37.3% | +166.9% | -49.7% | 677 | +0.40% | 0.93 |
| bulk_sell_5d | 5 | 272 | +0.27% | +0.06% | -0.55% (0.013) | 0.12 | 0.00 | 5/9 | -0.55% | +3.7% | +143.1% | -9.0% | 131 | +0.58% | 1.42 |
| momentum_trend | 10 | 2290 | +0.04% | +0.45% | -0.10% (0.187) | 0.10 | 0.00 | 7/10 | -1.38% | +0.8% | +157.6% | -48.2% | 960 | +0.14% | 0.27 |
| delivery_spike_upday | 5 | 1233 | +0.13% | +0.26% | -0.08% (0.100) | 0.08 | 0.00 | 5/10 | -0.82% | +9.1% | +206.8% | -29.1% | 425 | -0.29% | -0.99 |
| big_volume_gap_up | 10 | 3323 | -0.27% | +0.40% | +0.02% (0.987) | -0.12 | 0.00 | 3/10 | -1.80% | +16.4% | +210.4% | -43.3% | 1201 | -0.06% | -0.45 |
| high52_volume_breakout | 10 | 434 | -0.17% | -0.01% | -0.26% (0.397) | -0.18 | 0.00 | 5/10 | -1.14% | -18.8% | +155.5% | -30.1% | 222 | +0.71% | 0.69 |
| sector_leaders | 10 | 746 | -0.28% | +0.26% | -0.08% (0.757) | -0.63 | 0.00 | 4/10 | -1.54% | -14.6% | +167.5% | -49.5% | 312 | +0.24% | 0.35 |
| pullback_uptrend | 10 | 832 | -0.61% | +0.10% | -0.60% (0.550) | -0.80 | 0.00 | 3/10 | -1.76% | -65.6% | +157.6% | -68.7% | 355 | +0.06% | -0.33 |
| leader_dip | 5 | 662 | -0.12% | +0.26% | -0.03% (0.673) | -0.95 | 0.00 | 5/10 | -0.96% | -4.1% | +157.6% | -28.2% | 319 | +0.47% | 0.79 |
| oversold_bounce | 5 | 495 | -0.15% | +0.10% | -0.18% (0.450) | -1.27 | 0.00 | 5/10 | -0.94% | -9.4% | +154.5% | -23.9% | 228 | +0.25% | 0.73 |
| industry_leader_pullback | 10 | 1484 | -0.31% | +0.36% | -0.17% (0.773) | -1.47 | 0.00 | 5/10 | -1.49% | -43.4% | +164.3% | -66.6% | 611 | +0.89% | -0.11 |
| results_drift_delivery | 10 | 8 | -4.08% | +0.66% | +0.26% (0.947) | -1.50 | nan | 1/6 | -6.43% | -3.8% | +185.9% | -4.0% | 3 | -8.57% | -3.04 |
| fo_long_buildup | 5 | 2276 | -0.53% | +0.05% | -0.49% (0.640) | -3.11 | 0.00 | 2/10 | -1.15% | -81.6% | +210.4% | -83.0% | 820 | -0.42% | -1.59 |

## Real 09:20 price (2022 on)

Only stocks listed today have minute candles, so coverage is partial and leans to survivors.

| Rule | Trades since 2022 | With a minute price | Net at the open | Net at 09:20 |
|---|---|---|---|---|
| big_volume_gap_up | 1534 | 500 | +0.95% | +0.98% |
| calm_momentum | 795 | 541 | +0.08% | +0.08% |
| delivery_accumulation | 372 | 243 | +0.18% | +0.17% |
| delivery_spike_upday | 536 | 234 | +0.34% | +0.34% |
| fo_long_buildup | 989 | 968 | -0.57% | -0.58% |
| high52_volume_breakout | 262 | 155 | -0.19% | -0.20% |
| industry_leader_pullback | 756 | 217 | +0.71% | +0.66% |
| momentum_low_vol_10 | 388 | 289 | +1.21% | +1.21% |
| momentum_trend | 1210 | 331 | +1.65% | +1.58% |
| pullback_uptrend | 438 | 161 | +1.22% | +1.28% |
| results_jump | 496 | 291 | +2.64% | +2.36% |
| results_jump_10 | 496 | 291 | +0.85% | +0.58% |
| results_jump_momentum | 313 | 157 | +0.80% | +0.54% |
| sector_leaders | 377 | 122 | +2.28% | +2.11% |
| rjump5_all_prices | 496 | 291 | +0.03% | -0.23% |
| rjump5_to_1000 (as published) | 289 | 144 | +0.36% | +0.04% |
| momentum_12_1 | 610 | 192 | +2.61% | +2.52% |
| model_top_10d | 1210 | 360 | +1.35% | +1.24% |
| model_top_regime_10d | 860 | 274 | +1.33% | +1.19% |
| one_a_day_5d | 1210 | 229 | +0.00% | -0.13% |
| promoter_buying | 569 | 310 | +2.03% | +1.96% |
| bulk_sell_5d | 156 | 156 | +0.51% | +0.45% |

## Notes

- vix_spike_buy and washout_quality clear the hurdle but have 120 and 100 trades (200 needed), and do not beat random stocks at p < 0.05: they are market-rebound bets, not stock picking.
- No existing rule uses limit entries, so there were no missed trades to report. The fill rule and the missed-trade report are in `honest.forward` and `honest.missed_report`, with tests.
- The old lab labels silently dropped stocks that stopped trading before the exit; here they are kept at their last price.
- `swing/features.py` joins delivery by today's symbol, so renamed stocks lose their delivery history (56 of 810 results-jump signals). Not changed here because the live model uses it; ideas B and C need a correct join.
- The live swing desk also sells after a close below the 20-day low (since 8 Dec 2026). That exit is not in `model_top_10d`.
- Not rerun: the `sl_*` ideas whose code is not in this repo (12-1 momentum is, as `momentum_12_1`).
