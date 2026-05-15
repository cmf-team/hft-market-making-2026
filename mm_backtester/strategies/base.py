
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple

import numpy as np

from mm_backtester.simulator import Sim
from mm_backtester.types import (
    MdUpdate,
    Order,
    OrderbookSnapshot,
    OwnTrade,
    SIDE_ASK,
    SIDE_BID,
)

@dataclass
class StrategyResult:

    trades: List[OwnTrade] = field(default_factory=list)
    md: List[MdUpdate] = field(default_factory=list)
    updates: List[object] = field(default_factory=list)
    orders: List[Order] = field(default_factory=list)
    quote_log: Dict[str, List[float]] = field(default_factory=lambda: defaultdict(list))

class BaseStrategy:

    def __init__(
        self,
        *,
        order_size: float,
        quote_interval_us: int,
        cancel_on_requote: bool = True,
        warmup_us: int = 0,
    ) -> None:
        self.order_size = float(order_size)
        self.quote_interval_us = int(quote_interval_us)
        self.cancel_on_requote = cancel_on_requote
        self.warmup_us = int(warmup_us)

        self._t0_us: Optional[int] = None
        self._last_quote_us: int = -10**18

        self._inventory: float = 0.0
        self._best_bid: float = -np.inf
        self._best_ask: float = np.inf
        self._last_orderbook: Optional[OrderbookSnapshot] = None

        self._resting: Dict[int, Order] = {}

    @property
    def inventory(self) -> float:
        return self._inventory

    def compute_quotes(
        self, ts: int, orderbook: OrderbookSnapshot
    ) -> Optional[Tuple[float, float, float, float]]:
        raise NotImplementedError

    def on_md(self, md: MdUpdate) -> None:
        pass

    def on_trade(self, trade: OwnTrade) -> None:
        pass

    def _apply_md(self, md: MdUpdate) -> None:
        if md.orderbook is not None:
            self._best_bid = md.orderbook.best_bid
            self._best_ask = md.orderbook.best_ask
            self._last_orderbook = md.orderbook
        self.on_md(md)

    def _apply_own_trade(self, trade: OwnTrade) -> None:
        sign = +1.0 if trade.side == SIDE_BID else -1.0
        self._inventory += sign * trade.size
        self._resting.pop(trade.order_id, None)
        self.on_trade(trade)

    def run(self, sim: Sim) -> StrategyResult:
        result = StrategyResult()
        while True:
            ts, events = sim.tick()
            if events is None:
                break

            if self._t0_us is None:
                self._t0_us = ts

            for event in events:
                result.updates.append(event)
                if isinstance(event, MdUpdate):
                    result.md.append(event)
                    self._apply_md(event)
                elif isinstance(event, OwnTrade):
                    result.trades.append(event)
                    self._apply_own_trade(event)
                else:
                    raise TypeError(f"Unknown event type: {type(event).__name__}")

            if self._last_orderbook is None:
                continue
            if (ts - self._t0_us) < self.warmup_us:
                continue
            if (ts - self._last_quote_us) < self.quote_interval_us:
                continue

            quote = self.compute_quotes(ts, self._last_orderbook)
            if quote is None:
                continue
            bid_price, ask_price, bid_size, ask_size = quote
            self._last_quote_us = ts

            if self.cancel_on_requote and self._resting:
                for oid in list(self._resting):
                    sim.cancel_order(ts, oid)
                self._resting.clear()

            if bid_size > 0:
                bid_order = sim.place_order(ts, SIDE_BID, bid_size, bid_price)
                self._resting[bid_order.order_id] = bid_order
                result.orders.append(bid_order)
            if ask_size > 0:
                ask_order = sim.place_order(ts, SIDE_ASK, ask_size, ask_price)
                self._resting[ask_order.order_id] = ask_order
                result.orders.append(ask_order)

            result.quote_log["ts"].append(ts)
            result.quote_log["bid"].append(bid_price)
            result.quote_log["ask"].append(ask_price)
            result.quote_log["mid"].append(self._last_orderbook.mid_price)
            result.quote_log["inventory"].append(self._inventory)

        return result
