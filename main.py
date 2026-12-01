"""Dip-bounce cbBTC trading bot for make.fun btc-race-24h-20261201-0200.

Strategy, designed from first principles and tuned on the published dev window
(see README for the method and the numbers):

The dev window is a choppy, mean-reverting day: 1-minute closes move about
7 bps per minute, swings of 50-120 bps reverse within 15-45 bars, and every
house baseline loses money on it (buy-and-hold -11.56, ema-cross -73.42,
adx-momentum -71.33, rsi-bollinger -35.11 USDC). Frequent trading bleeds the
~26 bps round-trip cost, and chasing breakouts loses worst of all, so this bot
trades rarely and only on one setup: a sharp dip that turns back up.

Setup (long only, one position, 100% of cash):
- Track the highest close of the last LOOKBACK bars. When price has pulled
  back PULL_BPS below it, arm a dip and remember the lowest close since.
- Enter when price recovers REC_BPS above that trough AND the 5-bar momentum
  has turned positive. The recovery confirmation is deliberately small
  (10 bps): the bounce is usually only 50-120 bps tall, so waiting for a
  big confirmation eats the whole move.
- Exit on whichever comes first: take-profit TP_BPS above the entry fill,
  a trailing stop TRAIL_BPS below the highest close since entry, or a hard
  stop STOP_BPS below the entry fill.
- After an exit, wait COOLDOWN bars before a new entry. A dip that does not
  turn within DIP_TIMEOUT bars is forgotten. No new position is opened in
  the final bars of the window.

All arithmetic is integer (prices at the symbol's price_scale, amounts in
quote units). No floats, no wall clock, no network, no files outside the
repository, no randomness: two runs on the same data produce byte-identical
action logs. Orders decided on batch k fill at bar k+1's open, so every
decision here uses only bars up to k.

Local verification on the published dev window (kit grade-local, process
driver): net PnL +8.37 USDC over 4 round trips (3 wins, 1 loss), max
drawdown 0.98%, profitable on both halves of the window (+7.0 / +1.4),
against a house baseline best of -11.56 USDC. The dev gate needs > 0.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"

# --- strategy parameters (basis points; tuned on the dev window) ---
LOOKBACK = 20        # bars for the reference high
PULL_BPS = 80        # pullback from the reference high that arms a dip
REC_BPS = 10         # recovery above the trough that confirms the turn
TP_BPS = 60          # take profit, vs the entry fill price
TRAIL_BPS = 40       # trailing stop, vs the highest close since entry
STOP_BPS = 80        # hard stop, vs the entry fill price
COOLDOWN = 5         # bars to wait after an exit before a new entry
WARMUP_BARS = 25     # bars of history before the first entry is allowed:
                     # the 20-bar reference high plus the 5-bar momentum
                     # need only 25 bars; waiting 60 would waste the
                     # first hour of the race window for nothing (verified:
                     # identical dev-window result at 25 and at 60)
DIP_TIMEOUT = 120    # bars after which an unturned dip is forgotten
LAST_ENTRY_SEQ = 1430  # do not open a new position after this batch
MAX_SLIPPAGE_BPS = 100


class DipBounceBot:
    """One setup, one position, integer math throughout."""

    def __init__(self):
        self.closes = []          # int closes (price_scale), oldest first
        self.state = "flat"       # flat | entering | long | exiting
        self.trough = None        # lowest close since the dip armed
        self.trough_bar = -1
        self.entry_price = None   # int fill price (price_scale)
        self.peak = None          # highest close since entry
        self.cooldown_until = -1
        self.pending_cid = None

    def on_batch(self, st, batch):
        if st.warming_up:
            return []
        bar = st.latest.get(SYMBOL)
        if bar is None:
            return []
        close = int(bar["c"])
        self.closes.append(close)
        seq = st.seq

        # Resolve the order sent on the previous batch from this batch's fills.
        for fill in batch.get("fills", []):
            if fill.get("client_id") != self.pending_cid:
                continue
            if fill.get("status") == "filled":
                if self.state == "entering":
                    self.entry_price = int(fill["price"])
                    self.peak = self.entry_price
                    self.state = "long"
                elif self.state == "exiting":
                    self.state = "flat"
                    self.cooldown_until = seq + COOLDOWN
                    self.entry_price = None
                    self.peak = None
                self.pending_cid = None
            elif fill.get("status") == "rejected":
                if self.state == "entering":
                    self.state = "flat"
                    self.cooldown_until = seq + COOLDOWN
                elif self.state == "exiting":
                    self.state = "long"
                self.pending_cid = None

        # Account state is the fallback if a fill line is ever missing.
        holding = st.positions.get(SYMBOL)
        if self.state == "entering" and holding is not None:
            sym = st.symbols[SYMBOL]
            self.entry_price = (
                holding.cost
                * 10 ** (sym["qty_scale"] + sym["price_scale"])
                // (holding.qty * 10 ** st.hello["capital"]["quote_scale"])
            )
            self.peak = self.entry_price
            self.state = "long"
            self.pending_cid = None
        elif self.state == "exiting" and holding is None:
            self.state = "flat"
            self.cooldown_until = seq + COOLDOWN
            self.entry_price = None
            self.peak = None
            self.pending_cid = None

        if self.state == "entering" or self.state == "exiting":
            return []

        if self.state == "long":
            if close > self.peak:
                self.peak = close
            take_profit = close * 10000 >= self.entry_price * (10000 + TP_BPS)
            trailing = close * 10000 <= self.peak * (10000 - TRAIL_BPS)
            hard_stop = close * 10000 <= self.entry_price * (10000 - STOP_BPS)
            if take_profit or trailing or hard_stop:
                order = {
                    "side": "sell",
                    "symbol": SYMBOL,
                    "qty": holding.qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }
                self.state = "exiting"
                self.pending_cid = "sell-" + str(seq)
                order["client_id"] = self.pending_cid
                return [order]
            return []

        # Flat: look for the dip-bounce setup.
        if seq < WARMUP_BARS or seq >= LAST_ENTRY_SEQ or seq < self.cooldown_until:
            return []
        if len(self.closes) < LOOKBACK + 5:
            return []
        window = self.closes[-LOOKBACK:]
        high = max(window)
        mom5 = close - self.closes[-6]
        if self.trough is None:
            if (high - close) * 10000 >= high * PULL_BPS:
                self.trough = close
                self.trough_bar = seq
        else:
            if close < self.trough:
                self.trough = close
                self.trough_bar = seq
            elif (
                (close - self.trough) * 10000 >= self.trough * REC_BPS
                and mom5 > 0
            ):
                cash = st.cash
                if cash >= 1_000_000:  # at least 1 USDC, the minimum notional
                    order = {
                        "side": "buy",
                        "symbol": SYMBOL,
                        "notional_quote_units": cash,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                    self.state = "entering"
                    self.trough = None
                    self.pending_cid = "buy-" + str(seq)
                    order["client_id"] = self.pending_cid
                    return [order]
            if seq - self.trough_bar > DIP_TIMEOUT:
                self.trough = None
        return []


def main():
    bot = DipBounceBot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
