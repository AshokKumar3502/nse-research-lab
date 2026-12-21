# Pre-registration: "Stocks in Play" intraday share picker (T-2026-12-21-06..09)

Written 21 Dec 2026, BEFORE any run. Paper research only. No live rule, alert or phone code is changed.
Nothing here may be changed after results are seen. If the chosen version fails, it is REJECTED; no rescue.

## Idea
A stock trading far above its normal opening volume probably has news or large orders behind it, and is more
likely to keep moving that day. A normal stock is mostly noise. We cannot see who is trading and never claim to.

## Data
- `minute_bars` (Upstox 1-minute candles, 2022-01-03 .. 2026-12-18). Prices are back-adjusted; only used within
  one day and as ratios to the daily ATR, so adjustment does not change any rule.
- Universe: `fo_universe` on the PREVIOUS session (stocks with futures as known that day).
- F&O ban: NSE archive `fo_secban_DDMMYYYY.csv` (banned FOR that trade date, published the evening before),
  saved in `data/raw/fo_ban/`. Banned stocks are dropped before ranking. A missing ban file = no ban that day.
- ATR: 14-day average true range from `eq_daily` (adjusted), as of the previous session, as a % of its close.
- NIFTY: `minute_bars` symbol 'NIFTY 50'.
- Results days (reporting only): `results_dates.announced_at` after the previous session's 15:30 and up to
  this session's 15:30.
- **Survivorship:** minute bars exist only for stocks Upstox still lists. Stocks later delisted or merged
  (PEL, IDFC, HDFC, GSPL, MINDTREE ...) are missing: about 2.4% of F&O stock-days in 2022, 1.4% in 2023,
  1.0% in 2024, 0.3% in 2025-26.

## Fixed rules
1. Universe as above; skip banned stocks.
2. At 09:20: rvol = volume of the 09:15-09:19 bars / the average of the same 5-minute volume over the
   stock's previous 14 sessions (at least 10 of them present). The first candle needs at least 4 of the 5 bars.
3. Keep rvol >= 2. Rank high to low. Watch the top 5.
4. Direction: first 5-minute candle (open of 09:15, close of 09:19) up = long only, down = short only;
   open == close = no trade (that stock is not replaced).
5. Entry from the 09:20 bar to the 10:59 bar, when a bar's high reaches the candle high (long) or its low
   reaches the candle low (short). Fill at the trigger, or at the bar's open if it opens through it.
   One trade per stock per day.
6. Exit: the stop, otherwise the close of the 15:09 bar. No target. A later bar that opens through the stop
   exits at its open.
7. Size: quantity = floor(min(Rs 500 / stop distance, Rs 1,00,000 / entry)); skip if 0. At most 5 trades a day.
   No new entry once the closed P&L of the day is at or below -Rs 1,500.
8. If the entry bar also touches the stop, the trade is a loss at the stop.
- Skip any trade whose total cost (charges + slippage both sides, `intraday.charges.round_trip`) is more than
  20% of the stop distance, judged at that run's slippage. Each version reports how many trades this removes.

## Versions (only these 4)
- **A** stop = 10% of the 14-day ATR from the fill.
- **B** stop = the other side of the first 5-minute candle.
- **C** stop = 50% of the 14-day ATR from the fill.
- **D** = C, but only if NIFTY moved the same way from its 09:15 open to the close of the minute before entry
  (strictly up for a long, strictly down for a short).

## Costs
`intraday.charges.round_trip(notional, slippage)` on each trade's own position value, at 0.05% and 0.10%
slippage a side. P&L in rupees; "net %" = net rupees / position value.

## Controls (same days, same rules, same costs)
1. 5 random stocks from that day's universe (any rvol): 20 draws, seeds 1..20, results averaged.
2. The 5 LOWEST-rvol stocks of that day's universe.
3. The same picks with a random side (20 draws); the trigger follows the random side.
4. The current 09:30 model (`data/models/intraday/oos-0930.parquet`, top 5 long with the window stop, its own
   0.206% cost), as net % a trade. It exists from 2023 only.

## Test
- Develop: 2022-01-01 .. 2024-12-31. Holdout: 2025-01-01 .. 2026-12-18, run ONCE for the chosen version only
  (the other versions' holdout numbers are shown after, for information, and do not change the choice).
- One bet = one day: t and DSR use the daily rupee P&L of days with at least one trade.
- Trial count: these 4 versions are trials 346-349 of the research log. Full t hurdle = `lab.skeptic.t_hurdle(349)`
  = 3.80; DSR with N = 349 must be >= 0.95. The same numbers with N = 4 (hurdle 2.50) are shown for information.
- **Choice rule:** in 2022-24 at 0.05% slippage, the version with the highest daily-P&L t among those with
  at least 200 trades. If none clears the full hurdle in 2022-24, the idea is REJECTED in development; the
  chosen version is still run once on 2025-26 and reported.

## PASS (all, chosen version, 2025-26)
- Net profit after costs at 0.05% AND at 0.10% slippage a side.
- Beats every control (daily P&L higher than random-5, lowest-rvol and random-side; net % a trade higher than
  the 09:30 model).
- t > 1.65, after clearing the full hurdle (3.80) and DSR >= 0.95 in 2022-24.
- Profit factor > 1.15, and still positive without its best 5 days.
Otherwise REJECTED.

## If it passes (not before; needs approval)
60 trading days and at least 100 paper trades. One Telegram card at 09:20 (stock, side, rvol, news/results if
known, trigger, stop, quantity, rupee risk, "UNPROVEN") or "NO TRADE TODAY"; weekly real-fill vs backtest check.
