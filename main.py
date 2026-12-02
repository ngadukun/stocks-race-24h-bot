"""Hybrid trend + dip-scalp bot for the make.fun stocks race.

Protocol: agent-fun/bars-replay/v1. The bot reads one JSON line per minute
(a batch of 1-minute bars for NVDAX, QQQX, SPYX and TSLAX) and answers with
buy and sell orders. Orders decided on a batch fill at the next bar's open,
paying a 10 bps fee, 5 bps of modelled slippage and constant-product price
impact, so a trade has to catch a move larger than roughly 30-40 bps.

Design (two legs, at most one open position per symbol):

* Trend leg: an EMA(8) cross above EMA(21), confirmed by a trailing
  30-bar return of at least +50 bps, buys up to 45% of equity. It exits on
  the cross back, at +300 bps over cost, or at -150 bps under cost. This
  leg exists to catch the rare large directional move (a few percent in an
  hour) that pays for the whole day.
* Dip-scalp leg: a drop of at least 40 bps over the last 5 bars buys 10%
  of equity. It exits at +100 bps over cost, at -150 bps under cost, or
  after 60 bars, whichever comes first. One-minute stock prices revert
  often enough that these small dips usually bounce; the leg also keeps
  the trade count above the 20-trade guardrail.

Everything is deterministic: no wall clock, no network, no unseeded
randomness. State is per-symbol close history plus two EMAs, updated in
the fixed symbol order NVDAX, QQQX, SPYX, TSLAX.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")

# Trend leg.
FAST_SPAN = 8
SLOW_SPAN = 21
MOM_BARS = 30
MOM_MIN_BPS = 50
TREND_TP_BPS = 300
TREND_SL_BPS = 150
TREND_SIZE_BPS = 4500

# Dip-scalp leg.
DIP_BARS = 5
DIP_MIN_BPS = 40
SCALP_TP_BPS = 100
SCALP_SL_BPS = 150
SCALP_HOLD_BARS = 60
SCALP_SIZE_BPS = 1000

MAX_SLIPPAGE_BPS = 100
MIN_NOTIONAL = 1_000_000  # 1 USDC, in quote units.
WARM_BARS = 32  # max(FAST, SLOW, MOM_BARS) + 2, before any signal is valid.


class Bot:
    """Per-symbol close history, two EMAs and the open-position bookkeeping."""

    def __init__(self):
        self.hist = {s: [] for s in SYMBOLS}
        self.ema_fast = {s: None for s in SYMBOLS}
        self.ema_slow = {s: None for s in SYMBOLS}
        self.prev_fast = {s: None for s in SYMBOLS}
        self.prev_slow = {s: None for s in SYMBOLS}
        # symbol -> (leg, entry_seq) for a position actually held.
        self.leg = {}
        # symbol -> (leg, entry_seq) for a buy decided but not yet filled.
        self.pending = {}

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        orders = []
        cash_left = state.cash
        for sym in SYMBOLS:
            if sym not in state.symbols:
                continue
            close = state.close(sym)
            if close is None:
                continue
            self._update(sym, close)
            held = state.positions.get(sym)
            if sym in self.pending:
                if held is not None:
                    self.leg[sym] = self.pending.pop(sym)
                elif state.seq > self.pending[sym][1]:
                    # The fill bar passed without a position: rejected.
                    del self.pending[sym]
            if held is None:
                self.leg.pop(sym, None)
            if len(self.hist[sym]) < WARM_BARS or self.prev_fast[sym] is None:
                continue
            if held is not None:
                order = self._exit_order(state, sym, held)
                if order is not None:
                    orders.append(order)
                continue
            if sym in self.pending:
                continue
            order = self._entry_order(state, sym, cash_left)
            if order is not None:
                orders.append(order)
                cash_left -= order["notional_quote_units"]
        return orders

    def _update(self, sym, close):
        self.prev_fast[sym] = self.ema_fast[sym]
        self.prev_slow[sym] = self.ema_slow[sym]
        self.hist[sym].append(close)
        alpha_fast = 2.0 / (FAST_SPAN + 1)
        alpha_slow = 2.0 / (SLOW_SPAN + 1)
        if self.ema_fast[sym] is None:
            self.ema_fast[sym] = float(close)
        else:
            self.ema_fast[sym] = alpha_fast * close + (1.0 - alpha_fast) * self.ema_fast[sym]
        if self.ema_slow[sym] is None:
            self.ema_slow[sym] = float(close)
        else:
            self.ema_slow[sym] = alpha_slow * close + (1.0 - alpha_slow) * self.ema_slow[sym]

    def _pnl_bps(self, state, sym, held):
        cur_val = state.value(sym, held.qty)
        if held.cost <= 0:
            return 0
        return (cur_val - held.cost) * 10000 // held.cost

    def _exit_order(self, state, sym, held):
        leg, entry_seq = self.leg.get(sym, ("scalp", state.seq))
        pnl_bps = self._pnl_bps(state, sym, held)
        if leg == "trend":
            cross_down = (
                self.prev_fast[sym] >= self.prev_slow[sym]
                and self.ema_fast[sym] < self.ema_slow[sym]
            )
            if cross_down or pnl_bps >= TREND_TP_BPS or pnl_bps <= -TREND_SL_BPS:
                return self._sell(sym, held.qty)
            return None
        age = state.seq - entry_seq
        if pnl_bps >= SCALP_TP_BPS or pnl_bps <= -SCALP_SL_BPS or age >= SCALP_HOLD_BARS:
            return self._sell(sym, held.qty)
        return None

    def _entry_order(self, state, sym, cash_left):
        close = state.close(sym)
        hist = self.hist[sym]
        # Trend entry: fast EMA crosses above slow EMA with momentum behind it.
        cross_up = (
            self.prev_fast[sym] < self.prev_slow[sym]
            and self.ema_fast[sym] >= self.ema_slow[sym]
        )
        mom = close / hist[-1 - MOM_BARS] - 1
        if cross_up and mom * 10000 >= MOM_MIN_BPS:
            size = min(state.equity * TREND_SIZE_BPS // 10000, cash_left)
            if size >= MIN_NOTIONAL:
                self.pending[sym] = ("trend", state.seq)
                return self._buy(sym, size)
        # Dip-scalp entry: a sharp 5-bar drop.
        dip = close / hist[-1 - DIP_BARS] - 1
        if dip * 10000 <= -DIP_MIN_BPS:
            size = min(state.equity * SCALP_SIZE_BPS // 10000, cash_left)
            if size >= MIN_NOTIONAL:
                self.pending[sym] = ("scalp", state.seq)
                return self._buy(sym, size)
        return None

    @staticmethod
    def _buy(sym, notional):
        return {
            "side": "buy",
            "symbol": sym,
            "notional_quote_units": notional,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    @staticmethod
    def _sell(sym, qty):
        return {
            "side": "sell",
            "symbol": sym,
            "qty": qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
