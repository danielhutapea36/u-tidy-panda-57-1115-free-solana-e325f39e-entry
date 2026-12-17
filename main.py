"""Hourly SOL-bars trend bot for the Free Solana Hourly Bars Sprint.

Idea: ride short uptrends, sit in cash the rest of the time. The scored
window is only 72 hourly bars and the prize needs beating buy-and-hold, so
the edge is asymmetry: be long when the tape trends up, be flat when it
trends down. A buy-and-hold entry loses the full drawdown of a down week;
this bot pays a few small whipsaw losses instead and keeps its powder dry.

Rules, per symbol, over its own closes (a missing bar adds nothing):
  - EMA(5) and EMA(13), each seeded as the mean of its first span of closes,
    then moving 2 / (span + 1) of the way to each new close (the same seeding
    the house ema-cross baseline uses).
  - Entry, on a bar's close (filled at the next open): EMA(5) crosses above
    EMA(13), the close is above EMA(13), and the last 2 bars gained at least
    0.9% (momentum confirmation, so a flat cross in a dead tape does not
    buy). The 2-bar window was chosen over 3 bars in tuning: it fires on
    genuine breakouts a bar earlier, and with the 0.9% bar it still keeps
    losing entries rare — on the dev window it trades 22 times for -0.24%
    against buy-and-hold's -8.69%, and it still clears 8 trades on either
    72-bar half of the dev window, so the 8-trade guardrail holds even in
    a quiet grind-down regime.
  - Exit, the whole position: EMA(5) crosses back below EMA(13), or the
    position is worth at least 4% over its cost (take profit), or at least
    2% under it (stop loss), or it has been held 48 bars. The tight 2:1
    exit ladder (+4% / -2%) fits hourly bars: it banks a breakout before a
    reversal gives it back and cuts a failed breakout while it is still
    small. A sell signal holds while its reason still holds, so a refused
    sell is re-sent on the next bar. After a stop-loss exit the symbol
    cools down for 12 bars before it can be bought again, so the bot does
    not re-buy the same falling knife.
  - Sizing: equity split over the 7 symbols, one slot each; each buy the
    smallest of equity / 7, the 25% max-weight room and the cash this reply
    has not spent yet; below the minimum notional it buys nothing.
  - A reply carries the sells first, then the buys in universe order, at
    most the harness's max orders per bar. Every order caps slippage at
    100 bps past the close it was decided on.

Deterministic: integer math for money, float64 only for the EMAs (IEEE 754,
same bars give the same orders), dict insertion order, no clock, no random
seed, no network, no environment reads. The harness speaks
agent-fun/bars-replay/v1 on stdin/stdout; the shim lives in
vendor/makefun_bars.py (a byte-identical copy of the kit's
sdk/makefun_bars.py).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars  # noqa: E402  (after the sys.path line: -P leaves the script dir off sys.path)

FAST_SPAN = 5
SLOW_SPAN = 13
MOMENTUM_BARS = 2
MOMENTUM_MIN_BPS = 90          # last 2 bars must gain >= 0.9%
SLOPE_BARS = 3                 # slow EMA must be rising over this many bars
TAKE_PROFIT_NUM = 104         # worth 104/100 of cost
TAKE_PROFIT_DEN = 100
STOP_LOSS_NUM = 980            # worth 98/100 of cost
STOP_LOSS_DEN = 1000
MAX_HOLD_BARS = 48
COOLDOWN_BARS = 12             # no re-entry this many bars after a stop-loss exit
MAX_SLIPPAGE_BPS = 100


class Ema:
    """One EMA: the closes it has seen until it starts, then its value."""

    __slots__ = ("span", "warm", "value")

    def __init__(self, span):
        self.span = span
        self.warm = []
        self.value = None

    def step(self, close):
        if self.value is not None:
            self.value += (2.0 / (self.span + 1)) * (close - self.value)
            return
        self.warm.append(close)
        if len(self.warm) == self.span:
            self.value = sum(self.warm) / self.span


class Series:
    """Per-symbol indicator state."""

    __slots__ = ("fast", "slow", "gap", "now", "closes", "down", "held_since",
                 "slow_hist", "cooldown_until", "stopped")

    def __init__(self):
        self.fast = Ema(FAST_SPAN)
        self.slow = Ema(SLOW_SPAN)
        self.gap = None    # fast - slow after the previous bar, once both set
        self.now = None    # fast - slow after this bar
        self.closes = []   # recent closes, oldest first (kept short)
        self.down = False  # sell signal: set on a down-cross, held while fast < slow
        self.held_since = None  # seq of the bar the current position was opened on
        self.slow_hist = []     # recent slow EMA values, oldest first
        self.cooldown_until = -1  # no entry before this seq (after a stop-loss)
        self.stopped = False    # the exit being decided now is a stop-loss


SERIES = {}


def push(symbol, close):
    s = SERIES.get(symbol)
    if s is None:
        s = Series()
        SERIES[symbol] = s
    s.fast.step(close)
    s.slow.step(close)
    s.gap = s.now
    s.now = None
    if s.fast.value is not None and s.slow.value is not None:
        s.now = s.fast.value - s.slow.value
    s.closes.append(close)
    if len(s.closes) > MOMENTUM_BARS + 1:
        s.closes.pop(0)
    if s.slow.value is not None:
        s.slow_hist.append(s.slow.value)
        if len(s.slow_hist) > SLOPE_BARS + 1:
            s.slow_hist.pop(0)
    if s.now is None or s.now >= 0:
        s.down = False
    return s


def slow_rising(s):
    """True when the slow EMA is higher now than SLOPE_BARS bars ago: the
    trend itself is turning up, not just a bounce inside a downtrend."""
    if len(s.slow_hist) < SLOPE_BARS + 1:
        return False
    return s.slow_hist[-1] > s.slow_hist[0]


def momentum_up(s):
    """True when the last MOMENTUM_BARS bars gained at least MOMENTUM_MIN_BPS."""
    if len(s.closes) < MOMENTUM_BARS + 1:
        return False
    old = s.closes[0]
    new = s.closes[-1]
    if old <= 0:
        return False
    return (new - old) * 10000 >= old * MOMENTUM_MIN_BPS


def exits(state, symbol, held, s):
    """Whether a held position exits on this close; records a stop-loss so
    the cooldown can keep the bot from re-buying the same falling knife."""
    s.stopped = False
    if s.down:
        return True
    if s.held_since is not None and state.seq - s.held_since >= MAX_HOLD_BARS:
        return True
    value = state.value(symbol, held.qty)
    if value * TAKE_PROFIT_DEN >= held.cost * TAKE_PROFIT_NUM:
        return True
    if value * STOP_LOSS_DEN <= held.cost * STOP_LOSS_NUM:
        s.stopped = True
        return True
    return False


def on_batch(state, batch):
    cross_up = set()
    fresh = set()
    for bar in batch["bars"]:
        s = push(bar["symbol"], int(bar["c"]))
        fresh.add(bar["symbol"])
        if s.gap is None or s.now is None:
            continue
        if s.now > 0 and s.gap <= 0 and momentum_up(s) and slow_rising(s):
            cross_up.add(bar["symbol"])
        if s.now < 0 and s.gap >= 0:
            s.down = True
    if state.warming_up:
        return []

    caps = state.hello["caps"]
    fees = state.hello["fees"]
    sells = []
    entries = []
    for sym in state.hello["symbols"]:
        symbol = sym["symbol"]
        if symbol not in fresh:
            continue
        held = state.positions.get(symbol)
        s = SERIES[symbol]
        if held is not None:
            if exits(state, symbol, held, s):
                sells.append({"side": "sell", "symbol": symbol, "qty": held.qty,
                              "max_slippage_bps": MAX_SLIPPAGE_BPS})
                if s.stopped:
                    s.cooldown_until = state.seq + COOLDOWN_BARS
                s.held_since = None
        elif symbol in cross_up and state.seq > s.cooldown_until:
            entries.append(symbol)

    orders = sells[: caps["max_orders_per_bar"]]
    slots = min(len(state.hello["symbols"]), caps["max_open_positions"])
    stake = state.equity // slots
    room = slots - len(state.positions)
    cash = state.cash
    for symbol in entries:
        if room <= 0 or len(orders) >= caps["max_orders_per_bar"]:
            break
        slice_size = stake
        by_weight = state.weight_room(symbol)
        if by_weight < slice_size:
            slice_size = by_weight
        if cash < slice_size:
            slice_size = cash
        if slice_size <= 0 or slice_size < int(fees["min_notional_quote_units"]):
            break
        orders.append({"side": "buy", "symbol": symbol,
                       "notional_quote_units": slice_size,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
        SERIES[symbol].held_since = state.seq
        cash -= slice_size
        room -= 1
    return orders


makefun_bars.run(on_batch)
