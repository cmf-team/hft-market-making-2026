"""LOB state, own-order container, and matching logic.

Execution model (per spec): an order fills when the market price crosses
its level. Concretely:

  * A resting bid at price p is filled if a sell-aggressor trade prints
    at price <= p, OR the snapshot's best ask drops to <= p.
  * Symmetric for asks.

Partial fills: a trade of volume v consumes our resting order up to
min(remaining_qty, v). When multiple own orders are eligible, fills are
allocated price-priority (best price first) then time-priority.

Queue priority simplification: own orders are placed at the back of the
queue at their price level. We approximate this by requiring incoming
trade volume to first exhaust the LOB depth resting at that level
*before* it touches us. This is configurable: `queue_model` in {'strict',
'optimistic'}. 'optimistic' fills immediately on any trade crossing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional
import itertools
import numpy as np


class Side(str, Enum):
    BID = "bid"
    ASK = "ask"


_oid_counter = itertools.count(1)


@dataclass
class OwnOrder:
    side: Side
    price: float
    qty: float
    placed_ts: int
    oid: int = field(default_factory=lambda: next(_oid_counter))
    queue_ahead: float = 0.0   # volume sitting ahead of us at this level

    @property
    def is_active(self) -> bool:
        return self.qty > 1e-12


@dataclass
class Fill:
    ts_us: int
    oid: int
    side: Side
    price: float
    qty: float


class LOBState:
    """Mutable holder of the latest snapshot. Levels stored ascending for
    asks and descending for bids (Tardis convention)."""

    __slots__ = ("ts_us", "bid_px", "bid_sz", "ask_px", "ask_sz")

    def __init__(self) -> None:
        self.ts_us: int = 0
        self.bid_px: np.ndarray = np.empty(0)
        self.bid_sz: np.ndarray = np.empty(0)
        self.ask_px: np.ndarray = np.empty(0)
        self.ask_sz: np.ndarray = np.empty(0)

    def update(self, evt) -> None:
        self.ts_us = evt.ts_us
        self.bid_px = evt.bid_px
        self.bid_sz = evt.bid_sz
        self.ask_px = evt.ask_px
        self.ask_sz = evt.ask_sz

    @property
    def best_bid(self) -> float:
        return float(self.bid_px[0]) if self.bid_px.size else float("nan")

    @property
    def best_ask(self) -> float:
        return float(self.ask_px[0]) if self.ask_px.size else float("nan")

    @property
    def best_bid_size(self) -> float:
        return float(self.bid_sz[0]) if self.bid_sz.size else 0.0

    @property
    def best_ask_size(self) -> float:
        return float(self.ask_sz[0]) if self.ask_sz.size else 0.0

    @property
    def mid(self) -> float:
        return 0.5 * (self.best_bid + self.best_ask)

    @property
    def microprice(self) -> float:
        b, a = self.best_bid_size, self.best_ask_size
        denom = b + a
        if denom <= 0:
            return self.mid
        return (b * self.best_ask + a * self.best_bid) / denom

    def depth_at_or_better(self, side: Side, price: float) -> float:
        """Total visible volume resting at price or better than price."""
        if side is Side.BID:
            mask = self.bid_px >= price
            return float(self.bid_sz[mask].sum())
        mask = self.ask_px <= price
        return float(self.ask_sz[mask].sum())

    def depth_at(self, side: Side, price: float) -> float:
        if side is Side.BID:
            mask = np.isclose(self.bid_px, price)
            return float(self.bid_sz[mask].sum())
        mask = np.isclose(self.ask_px, price)
        return float(self.ask_sz[mask].sum())


class MatchingEngine:
    """Tracks the strategy's own resting orders and matches them
    against snapshot moves and incoming trades.
    """

    def __init__(self, queue_model: str = "strict") -> None:
        assert queue_model in ("strict", "optimistic")
        self.queue_model = queue_model
        self.orders: List[OwnOrder] = []
        self.fills: List[Fill] = []

    # -- order management -------------------------------------------------
    def place(self, order: OwnOrder, lob: LOBState) -> int:
        if self.queue_model == "strict":
            order.queue_ahead = lob.depth_at(order.side, order.price)
        else:
            order.queue_ahead = 0.0
        self.orders.append(order)
        return order.oid

    def cancel(self, oid: int) -> bool:
        for i, o in enumerate(self.orders):
            if o.oid == oid:
                self.orders.pop(i)
                return True
        return False

    def cancel_all(self) -> None:
        self.orders.clear()

    def cancel_side(self, side: Side) -> None:
        self.orders = [o for o in self.orders if o.side is not side]

    def active_orders(self) -> List[OwnOrder]:
        return [o for o in self.orders if o.is_active]

    # -- matching ---------------------------------------------------------
    def on_snapshot(self, lob: LOBState) -> List[Fill]:
        """A book update can fill resting orders that are now in the
        money (best ask <= bid order price, or best bid >= ask order
        price). Treat this as the level being swept by an aggressor:
        fill the full resting order. This is conservative-favoring-fills
        and consistent with the spec ('execution when market crosses')."""
        new_fills: List[Fill] = []
        for o in self.orders:
            if not o.is_active:
                continue
            if o.side is Side.BID and lob.best_ask <= o.price:
                new_fills.append(Fill(lob.ts_us, o.oid, o.side, o.price, o.qty))
                o.qty = 0.0
            elif o.side is Side.ASK and lob.best_bid >= o.price:
                new_fills.append(Fill(lob.ts_us, o.oid, o.side, o.price, o.qty))
                o.qty = 0.0
        if new_fills:
            self.fills.extend(new_fills)
            self.orders = [o for o in self.orders if o.is_active]
        return new_fills

    def on_trade(self, trade, lob: LOBState) -> List[Fill]:
        """A trade with side=sell (aggressor) crossing down to price p
        fills resting BIDs at price >= p. Symmetric for buys vs ASKs."""
        new_fills: List[Fill] = []
        remaining = trade.amount

        if trade.side == "sell":
            # eligible bids: price >= trade.price; fill best (highest) first
            eligible = sorted(
                [o for o in self.orders if o.side is Side.BID and o.price >= trade.price and o.is_active],
                key=lambda o: (-o.price, o.placed_ts),
            )
            target_side = Side.BID
        elif trade.side == "buy":
            eligible = sorted(
                [o for o in self.orders if o.side is Side.ASK and o.price <= trade.price and o.is_active],
                key=lambda o: (o.price, o.placed_ts),
            )
            target_side = Side.ASK
        else:
            return new_fills

        for o in eligible:
            if remaining <= 0:
                break
            if self.queue_model == "strict":
                if o.queue_ahead > 0:
                    consumed = min(o.queue_ahead, remaining)
                    o.queue_ahead -= consumed
                    remaining -= consumed
                    if remaining <= 0:
                        break
            fill_qty = min(o.qty, remaining)
            if fill_qty > 0:
                new_fills.append(Fill(trade.ts_us, o.oid, o.side, o.price, fill_qty))
                o.qty -= fill_qty
                remaining -= fill_qty

        if new_fills:
            self.fills.extend(new_fills)
            self.orders = [o for o in self.orders if o.is_active]
        return new_fills
