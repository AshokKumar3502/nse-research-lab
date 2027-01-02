# Seller point of view, option buying: NIFTY and SENSEX

*2 Jan 2027. Live as Telegram paper alerts: `optionlab/seller_pov.py`. Status: **UNPROVEN**.*

**Rule.** Levels = NIFTY's call and put strike with the most open interest at the previous close, within 2% of NIFTY, nearest weekly expiry after the trade day. First 5-minute close past a level buys 2 strikes in the money at the next minute; one trade a day per index; sold at 15:10; no new trade once the week has lost Rs 6,000.

| | NIFTY | SENSEX |
|---|---|---|
| Entry | 9:50-14:30 | 10:35-14:30, and SENSEX outside its own 9:15-9:29 range |
| Stop | 20 option points | 60 option points |
| Profit | from +60, stop 30 below the highest price | none |

**Result, Jan 2024 - 1 Jan 2027, 1 lot, after charges and 0.25% (min 0.5 point) slippage a side, 12% taken off moves held to 15:10.** Tuned to 30 Jun 2025, read after.

| | Trades | Won | Net Rs | Tuning | Later | Worst fall |
|---|---|---|---|---|---|---|
| NIFTY | 369 | 36% | +1,30,054 | +53,126 | +76,927 | -16,781 |
| SENSEX | 293 | 30% | +95,314 | +55,806 | +39,508 | -23,071 |
| Both, week limit | 652 | - | +2,30,000 | +1,09,303 | +1,20,697 | -28,097 |

**Why it is unproven**

- Option prices are estimates tied to each contract's real open and close. Real minute prices of expired options do not exist.
- The later period was looked at many times, and thousands of settings were tried. Its result is not a clean out-of-sample test.
- NIFTY at 3 points slippage a side: +13,961. SENSEX without its best 10 trades: -32,850.
- SENSEX figures use the old lot of 20. From the 7 Jan 2027 expiry the lot is 25: gains and losses are 25% larger, a stopped trade costs about Rs 1,600.
- 24 of 36 months were positive; 8 losing trade days in a row happened.

**Tried and dropped:** a trade on days without a signal (1,512 settings, none positive on both indexes in both periods); re-entry after a stop (the extra SENSEX trades lost); "SENSEX's own strike agrees" (an early result used information from after the entry; without it the filter did not help); fixed targets.

**Check of the live code:** replayed over the 741 days, its signals equal the backtest's on every day for both indexes, and all 662 exits are equal. Live differences: the buy is at the option's price a few seconds after the candle, and the week limit also counts today's closed trades.
