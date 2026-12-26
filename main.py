"""Hourly Solana paper bot: slow-trend filter, small size, hard exits.

Deterministic: no clock, no environment, no randomness. Trades only
liquid symbols, at most three positions, each sized to a small slice
of equity so pool impact stays negligible, and exits on trend break
or a fixed loss from cost.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HISTORY = {}
PREFERRED = ("SOL", "JITOSOL", "WETH", "RAY")
FAST = 6
SLOW = 24
MAX_POSITIONS = 3
SLICE_BPS = 1200          # 12% of equity per position
STOP_BPS = 400            # exit at -4% versus cost
MIN_EDGE_BPS = 30         # fast EMA must beat slow EMA by 0.30%


def ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def on_batch(state, batch):
    for bar in batch["bars"]:
        HISTORY.setdefault(bar["symbol"], []).append(int(bar["c"]))
        if len(HISTORY[bar["symbol"]]) > 96:
            HISTORY[bar["symbol"]] = HISTORY[bar["symbol"]][-96:]
    if state.warming_up:
        return []
    orders = []
    # Exits first: trend break or stop.
    for symbol, held in list(state.positions.items()):
        closes = HISTORY.get(symbol, [])
        if len(closes) < SLOW:
            continue
        value = state.value(symbol, held.qty)
        trend_down = ema(closes[-FAST:], FAST) < ema(closes[-SLOW:], SLOW)
        stopped = held.cost > 0 and value * 10000 < held.cost * (10000 - STOP_BPS)
        if trend_down or stopped:
            orders.append({"side": "sell", "symbol": symbol, "qty": held.qty,
                           "max_slippage_bps": 150})
    held_count = len(state.positions) - len(orders)
    if held_count >= MAX_POSITIONS:
        return orders
    # Entries: strongest preferred symbol in an uptrend we do not hold.
    candidates = []
    for symbol in PREFERRED:
        if symbol in state.positions or symbol not in state.symbols:
            continue
        closes = HISTORY.get(symbol, [])
        if len(closes) < SLOW:
            continue
        fast = ema(closes[-FAST:], FAST)
        slow = ema(closes[-SLOW:], SLOW)
        edge_bps = (fast - slow) * 10000 / slow if slow else 0
        if edge_bps >= MIN_EDGE_BPS and closes[-1] > closes[-7]:
            candidates.append((edge_bps, symbol))
    candidates.sort(reverse=True)
    for _edge, symbol in candidates[: MAX_POSITIONS - held_count]:
        spend = min(state.cash // 4, state.equity * SLICE_BPS // 10000,
                    state.weight_room(symbol))
        if spend > 0:
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": spend,
                           "max_slippage_bps": 100})
    return orders


makefun_bars.run(on_batch)
