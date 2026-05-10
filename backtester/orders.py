"""Orders and order manager.

Only LIMIT orders are modelled. Execution rule (price-cross) lives in
`matching.py`.

Latency model
-------------
Two latencies are supported, both expressed in microseconds:
  * `place_latency_us`  — delay between strategy's place() call and the
                          order becoming visible to matching. The strategy
                          sees the order immediately (in `active()`), but
                          trades that arrive before `active_ts` cannot fill it.
  * `cancel_latency_us` — delay between strategy's cancel() call and the
                          order actually being removed. During the in-flight
                          window the order can still be filled — this is
                          crucial for realism (otherwise adverse selection
                          is silently filtered out).

Both default to 0 (no-latency mode).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Iterator


class Side(IntEnum):
    BUY = 1
    SELL = -1


class OrderStatus(IntEnum):
    NEW = 0           # placed but not yet active (in-flight to exchange)
    ACTIVE = 1        # live in the book, eligible for matching
    PARTIAL = 2       # active and partially filled
    FILLED = 3
    CANCEL_PENDING = 4  # cancel() called, awaiting cancel-latency expiry
    CANCELLED = 5


# An order is matchable if it's in one of these statuses AND the current
# timestamp is past its active_ts.
_MATCHABLE = (OrderStatus.ACTIVE, OrderStatus.PARTIAL, OrderStatus.CANCEL_PENDING)


@dataclass
class Order:
    id: int
    side: Side
    price: float
    qty: float                 # original quantity
    placed_ts: int
    active_ts: int             # ts at which this order becomes matchable
    cancel_deadline_ts: int = 0  # if status is CANCEL_PENDING, ts at which cancel takes effect
    remaining: float = 0.0
    status: OrderStatus = OrderStatus.NEW
    last_update_ts: int = 0
    fills: list[tuple[int, float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.remaining == 0.0:
            self.remaining = self.qty
        if self.last_update_ts == 0:
            self.last_update_ts = self.placed_ts

    @property
    def filled_qty(self) -> float:
        return self.qty - self.remaining

    @property
    def is_open(self) -> bool:
        """Open from the strategy's point of view (not yet final)."""
        return self.status in (
            OrderStatus.NEW,
            OrderStatus.ACTIVE,
            OrderStatus.PARTIAL,
            OrderStatus.CANCEL_PENDING,
        )

    def is_matchable(self, ts: int) -> bool:
        """True if this order can be hit by a trade at `ts`."""
        return self.status in _MATCHABLE and ts >= self.active_ts


class OrderManager:
    """Tracks live orders.

    The manager maintains two side-indexed lists of *open* orders for the
    matching hot path. Filled / cancelled orders are dropped from those
    lists but kept in `_orders` for post-run inspection.
    """

    def __init__(
        self,
        place_latency_us: int = 0,
        cancel_latency_us: int = 0,
    ) -> None:
        self.place_latency = int(place_latency_us)
        self.cancel_latency = int(cancel_latency_us)
        self._orders: dict[int, Order] = {}
        self._next_id: int = 1
        self._open_buys: list[Order] = []
        self._open_sells: list[Order] = []
        # Aggregate fill log — (ts, order_id, qty, price, side).
        self.fills: list[tuple[int, int, float, float, Side]] = []

    # ------------------------------------------------------------------
    # Strategy-facing API
    # ------------------------------------------------------------------
    def place(self, side: Side, price: float, qty: float, ts: int) -> Order:
        if qty <= 0:
            raise ValueError(f"order qty must be positive, got {qty}")
        if price <= 0:
            raise ValueError(f"order price must be positive, got {price}")
        oid = self._next_id
        self._next_id += 1
        active_ts = ts + self.place_latency
        order = Order(
            id=oid, side=side, price=price, qty=qty,
            placed_ts=ts, active_ts=active_ts,
        )
        # NEW until active_ts elapses; we promote lazily on the matching path.
        order.status = OrderStatus.NEW if self.place_latency > 0 else OrderStatus.ACTIVE
        self._orders[oid] = order
        if side == Side.BUY:
            self._open_buys.append(order)
        else:
            self._open_sells.append(order)
        return order

    def cancel(self, order_id: int, ts: int) -> bool:
        o = self._orders.get(order_id)
        if o is None or not o.is_open:
            return False
        if o.status == OrderStatus.CANCEL_PENDING:
            return False
        o.status = OrderStatus.CANCEL_PENDING
        o.cancel_deadline_ts = ts + self.cancel_latency
        o.last_update_ts = ts
        # If there's no cancel latency, finalise immediately.
        if self.cancel_latency == 0:
            self._finalise_cancel(o, ts)
        return True

    def cancel_all(self, ts: int) -> int:
        n = 0
        # Iterate over a copy of values — cancel may mutate state.
        for o in list(self._orders.values()):
            if o.is_open and o.status != OrderStatus.CANCEL_PENDING:
                if self.cancel(o.id, ts):
                    n += 1
        return n

    def get(self, order_id: int) -> Order | None:
        return self._orders.get(order_id)

    def active(self) -> Iterator[Order]:
        """Open orders, regardless of activation status (for strategy use)."""
        for o in self._open_buys:
            yield o
        for o in self._open_sells:
            yield o

    # ------------------------------------------------------------------
    # Engine-facing API
    # ------------------------------------------------------------------
    def sweep_expired_cancels(self, ts: int) -> None:
        """Finalise cancels whose latency window has elapsed at `ts`."""
        if self.cancel_latency == 0:
            return
        for side_list in (self._open_buys, self._open_sells):
            i = 0
            while i < len(side_list):
                o = side_list[i]
                if (o.status == OrderStatus.CANCEL_PENDING
                        and ts >= o.cancel_deadline_ts):
                    o.status = OrderStatus.CANCELLED
                    o.last_update_ts = ts
                    side_list.pop(i)
                    continue
                i += 1

    def promote_active(self, ts: int) -> None:
        """Promote NEW orders past their place-latency to ACTIVE.

        The matching code already gates on `is_matchable(ts)` so this is
        bookkeeping only; it keeps the human-visible status field in sync.
        """
        if self.place_latency == 0:
            return
        for side_list in (self._open_buys, self._open_sells):
            for o in side_list:
                if o.status == OrderStatus.NEW and ts >= o.active_ts:
                    o.status = OrderStatus.ACTIVE

    def open_buys(self) -> list[Order]:
        return self._open_buys

    def open_sells(self) -> list[Order]:
        return self._open_sells

    def record_fill(self, order: Order, qty: float, price: float, ts: int) -> None:
        order.remaining -= qty
        order.last_update_ts = ts
        order.fills.append((ts, qty, price))
        if order.remaining <= 1e-12:
            order.remaining = 0.0
            order.status = OrderStatus.FILLED
            self._drop_from_open(order)
        else:
            # If we were CANCEL_PENDING and got partially filled, stay so —
            # the cancel will still finalise the remainder when its deadline hits.
            if order.status != OrderStatus.CANCEL_PENDING:
                order.status = OrderStatus.PARTIAL
        self.fills.append((ts, order.id, qty, price, order.side))

    def _drop_from_open(self, order: Order) -> None:
        side_list = self._open_buys if order.side == Side.BUY else self._open_sells
        try:
            side_list.remove(order)
        except ValueError:
            pass

    def _finalise_cancel(self, order: Order, ts: int) -> None:
        order.status = OrderStatus.CANCELLED
        order.last_update_ts = ts
        self._drop_from_open(order)
