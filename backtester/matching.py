"""Order matching against the public trade tape.

Execution rule (per task spec): a resting limit order executes when the
market price crosses its level.

  - Resting BUY @ P  is filled when an aggressive SELL trade prints at price <= P.
  - Resting SELL @ P is filled when an aggressive BUY  trade prints at price >= P.

Fill price: the resting order's price (maker semantics — the matching
engine fills the maker at its quoted level, the aggressor's worse price
is what crosses the spread).

Fill quantity: min(order.remaining, trade.amount). The trade's quantity
is consumed across our resting orders in price-priority (best price first),
then time-priority within a price level.

Queue position: not modelled. This is optimistic — in reality our order
sits behind some pre-existing volume at the same price. Not in scope for
this task.

Two entry points:
  * `match_trade` — single-trade scalar path, called when the strategy
    must observe each trade individually.
  * `match_trade_batch` — vectorised path that processes all trades between
    two snapshots in one numpy sweep against a frozen order state. Faster
    when there are many trades per snapshot; gives up per-trade strategy
    notification.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

from .orders import Order, OrderManager, Side


# Callback fired on each fill: (order, qty, price, ts).
FillCallback = Callable[[Order, float, float, int], None]


# ----------------------------------------------------------------------
# Scalar single-trade path
# ----------------------------------------------------------------------
def match_trade(
    om: OrderManager,
    trade_side: int,
    trade_price: float,
    trade_amount: float,
    ts: int,
    on_fill: FillCallback | None = None,
) -> float:
    """Apply one public trade against our resting orders.

    Returns the total qty matched against our orders.
    """
    if trade_amount <= 0:
        return 0.0

    remaining = trade_amount

    if trade_side < 0:
        # Aggressor sold → our BUYs at price >= trade_price are crossed.
        # Pass 1: find best matchable price; Pass 2: fill all orders at that
        # price by FIFO (placed_ts), then move to next-best price. For 1-4
        # active orders this is faster than sorting.
        side_list = om.open_buys()
        remaining = _consume_side(
            side_list, remaining, trade_price, ts, on_fill, om,
            is_buy=True,
        )
    else:
        side_list = om.open_sells()
        remaining = _consume_side(
            side_list, remaining, trade_price, ts, on_fill, om,
            is_buy=False,
        )

    return trade_amount - remaining


def _consume_side(
    side_list: list[Order],
    remaining: float,
    trade_price: float,
    ts: int,
    on_fill: FillCallback | None,
    om: OrderManager,
    is_buy: bool,
) -> float:
    """Walk `side_list` taking liquidity from best-priced matchable orders first.

    Mutates `side_list` (drops fully filled orders via om.record_fill).
    Returns leftover trade size.
    """
    if remaining <= 0 or not side_list:
        return remaining

    # Loop until trade exhausted or no more matchable orders. Each pass
    # picks the best matchable price and fills all matchable orders at it
    # in FIFO order.
    while remaining > 0:
        # Find best matchable price across the open list.
        best_price = _NEG_INF if is_buy else _POS_INF
        any_match = False
        for o in side_list:
            if not o.is_matchable(ts):
                continue
            if is_buy:
                if o.price < trade_price:
                    continue
                if o.price > best_price:
                    best_price = o.price
                    any_match = True
            else:
                if o.price > trade_price:
                    continue
                if o.price < best_price:
                    best_price = o.price
                    any_match = True
        if not any_match:
            break

        # Fill all orders at best_price in FIFO (placed_ts asc).
        # Collect references first to avoid mutating during iteration.
        at_level = [o for o in side_list if o.is_matchable(ts) and o.price == best_price]
        at_level.sort(key=lambda o: o.placed_ts)
        for o in at_level:
            if remaining <= 0:
                break
            fill_qty = o.remaining if o.remaining < remaining else remaining
            om.record_fill(o, fill_qty, o.price, ts)
            remaining -= fill_qty
            if on_fill is not None:
                on_fill(o, fill_qty, o.price, ts)

    return remaining


_POS_INF = float("inf")
_NEG_INF = float("-inf")


# ----------------------------------------------------------------------
# Vectorised batch path
# ----------------------------------------------------------------------
def match_trade_batch(
    om: OrderManager,
    sides: np.ndarray,         # int8, +1 buy / -1 sell, shape (N,)
    prices: np.ndarray,        # float64, shape (N,)
    amounts: np.ndarray,       # float64, shape (N,)
    timestamps: np.ndarray,    # int64, shape (N,)
    on_fill: FillCallback | None = None,
) -> int:
    """Process a batch of trades in chronological order.

    The state of our open orders is frozen at the start of the batch — the
    strategy does not place new orders mid-batch, by construction (the
    engine only emits batches between two snapshots, and the strategy
    only acts on snapshots).

    Implementation note: we hold direct refs to Order objects (not indices
    into om.open_*) because record_fill mutates those lists.

    Returns the number of fills generated.
    """
    n = sides.shape[0]
    if n == 0:
        return 0

    buys_orders, buys_px, buys_rem, buys_act = _build_side_arrays(om.open_buys())
    sells_orders, sells_px, sells_rem, sells_act = _build_side_arrays(om.open_sells())

    fills = 0

    for i in range(n):
        ts = int(timestamps[i])
        amt = float(amounts[i])
        if amt <= 0:
            continue
        side = int(sides[i])
        tp = float(prices[i])

        if side < 0:
            if not buys_orders:
                continue
            consumed, exhausted = _consume_batch_side(
                om, buys_orders, buys_px, buys_rem, buys_act,
                tp, amt, ts, on_fill, is_buy=True,
            )
            fills += consumed
            if exhausted:
                buys_orders, buys_px, buys_rem, buys_act = _build_side_arrays(om.open_buys())
        else:
            if not sells_orders:
                continue
            consumed, exhausted = _consume_batch_side(
                om, sells_orders, sells_px, sells_rem, sells_act,
                tp, amt, ts, on_fill, is_buy=False,
            )
            fills += consumed
            if exhausted:
                sells_orders, sells_px, sells_rem, sells_act = _build_side_arrays(om.open_sells())

    return fills


def _build_side_arrays(side_list: list[Order]):
    """Snapshot current open orders into parallel arrays.

    Returns (orders_list, prices, remaining, active_ts). `orders_list` is a
    plain Python list of Order references (parallel to the numpy arrays).
    """
    n = len(side_list)
    if n == 0:
        empty = np.empty(0, dtype=np.float64)
        empty_i = np.empty(0, dtype=np.int64)
        return [], empty, empty, empty_i
    orders: list[Order] = list(side_list)
    px = np.empty(n, dtype=np.float64)
    rem = np.empty(n, dtype=np.float64)
    act = np.empty(n, dtype=np.int64)
    for i, o in enumerate(orders):
        px[i] = o.price
        rem[i] = o.remaining
        act[i] = o.active_ts
    return orders, px, rem, act


def _consume_batch_side(
    om: OrderManager,
    orders: list[Order],
    px: np.ndarray,
    rem: np.ndarray,
    act: np.ndarray,
    trade_price: float,
    trade_amount: float,
    ts: int,
    on_fill: FillCallback | None,
    is_buy: bool,
) -> tuple[int, bool]:
    """Consume one trade across the batch arrays. Mutates `rem` in place.

    Returns (fills_count, any_order_fully_filled).
    """
    if is_buy:
        mask = (act <= ts) & (rem > 1e-12) & (px >= trade_price)
    else:
        mask = (act <= ts) & (rem > 1e-12) & (px <= trade_price)
    if not mask.any():
        return 0, False

    sel = np.nonzero(mask)[0]
    if is_buy:
        order_keys = np.lexsort((act[sel], -px[sel]))
    else:
        order_keys = np.lexsort((act[sel], px[sel]))
    sel = sel[order_keys]

    remaining = trade_amount
    fills = 0
    exhausted = False
    for k in sel:
        if remaining <= 0:
            break
        order = orders[int(k)]
        # Order may have already been fully consumed earlier in this batch.
        if not order.is_matchable(ts):
            continue
        avail = rem[k]
        if avail <= 0:
            continue
        fill_qty = avail if avail < remaining else remaining
        om.record_fill(order, fill_qty, order.price, ts)
        rem[k] -= fill_qty
        remaining -= fill_qty
        fills += 1
        if rem[k] <= 1e-12:
            exhausted = True
        if on_fill is not None:
            on_fill(order, fill_qty, order.price, ts)
    return fills, exhausted
