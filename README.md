# Dip-Bounce cbBTC Bot

[![make.fun · btc-race-24h-20261201-0200](https://make.fun/badge/btc-race-24h-20261201-0200.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261201-0200/2060TZH/btc-race-24h-20261201-0200/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261201-0200/2060TZH/btc-race-24h-20261201-0200/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)

A trading bot for make.fun `btc-race-24h-20261201-0200`: it trades Coinbase
Wrapped BTC (cbBTC) against USDC, minute by minute, with $1,000 of paper
money, long only. Written from scratch in Python 3.13 (standard library
only); the only borrowed file is the kit's `makefun_bars.py` protocol shim,
copied unchanged under `vendor/`.

## Strategy

The published dev window is a choppy, mean-reverting day: 1-minute closes
move about 7 bps per minute, swings of 50–120 bps reverse within 15–45
bars, and every house baseline loses money on it (buy-and-hold −$11.56,
ema-cross −$73.42, adx-momentum −$71.33, rsi-bollinger −$35.11). A round
trip costs about 26 bps in fees, slippage and price impact, so frequent
trading and chasing breakouts both bleed. This bot therefore trades rarely,
on one setup only:

1. **Arm:** price pulls back 0.80% from the highest close of the last
   20 bars. Remember the lowest close since.
2. **Enter:** price recovers 0.10% above that trough *and* the 5-bar
   momentum has turned positive. The confirmation is deliberately small —
   the bounce is usually only 50–120 bps tall, so a big confirmation
   eats the whole move. Buy 100% of cash.
3. **Exit** on whichever comes first: +0.60% take-profit vs the entry
   fill, a 0.40% trailing stop below the highest close since entry, or a
   0.80% hard stop below the entry fill. Then wait 5 bars before the
   next entry. A dip that does not turn within 120 bars is forgotten.

All arithmetic is integer (no floats, no wall clock, no randomness), so two
runs on the same data produce byte-identical action logs.

## Local verification (dev window, kit `grade-local`, process driver)

| bot | net PnL (USDC) | trades | max drawdown |
| --- | --- | --- | --- |
| this bot | **+8.37** | 8 (4 round trips) | 0.98% |
| buy-and-hold | −11.56 | 1 | 4.49% |
| momentum | −13.13 | 1 | 4.49% |
| ema-cross | −73.42 | 47 | 7.34% |
| rsi-bollinger | −35.11 | 15 | 3.65% |
| adx-momentum | −71.33 | 26 | 7.87% |
| hold-cash | 0.00 | 0 | 0.00% |

The bot is profitable on both halves of the dev window (+$7.0 / +$1.4),
which is what the dev gate (net PnL strictly above $0) asks for. The
result is stable across neighbouring parameters (lookback 15–20, take-profit
0.5–0.7%, trailing stop 0.4–0.5% all stay positive); the one clear cliff
is a trailing stop tighter than 0.3%, which churns. The race window is a
different 24 hours, so none of this is a promise — it is a bot that
clears the gate with margin instead of one that fails it like every
baseline.

## Layout

- `main.py` — the bot (protocol `agent-fun/bars-replay/v1` via the shim)
- `vendor/makefun_bars.py` — the kit's Python protocol shim, unchanged
- `.makefun/owner.json` — entry wallet claim file
