
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple, Union

import numpy as np
from sortedcontainers import SortedDict

from mm_backtester.types import (
    CancelOrder,
    MdUpdate,
    Order,
    OrderbookSnapshot,
    OwnTrade,
    SIDE_ASK,
    SIDE_BID,
)

StrategyEvent = Union[MdUpdate, OwnTrade]
Action = Union[Order, CancelOrder]

class _PriorityQueue:

    def __init__(self) -> None:
        self._d: SortedDict = SortedDict()

    def push(self, key: int, value: object) -> None:
        bucket = self._d.get(key)
        if bucket is None:
            self._d[key] = [value]
        else:
            bucket.append(value)

    def pop_first(self) -> Tuple[int, list]:
        key, bucket = self._d.popitem(0)
        return key, bucket

    def peek_key(self) -> int:
        if not self._d:
            return np.iinfo(np.int64).max
        return self._d.keys()[0]

    def __len__(self) -> int:
        return sum(len(v) for v in self._d.values())

@dataclass
class _BookState:
    best_bid: float = -np.inf
    best_ask: float = np.inf
    last_trade_px: float = float("nan")

    def reset_trade(self) -> None:
        self.last_trade_px = float("nan")

class Sim:

    def __init__(
        self,
        market_data: List[MdUpdate],
        execution_latency_us: int = 0,
        md_latency_us: int = 0,
    ) -> None:
        self._md_queue: Deque[MdUpdate] = deque(market_data)
        self._actions_queue: Deque[Action] = deque()
        self._updates_queue = _PriorityQueue()
        self._resting: Dict[int, Order] = {}

        self.execution_latency_us = int(execution_latency_us)
        self.md_latency_us = int(md_latency_us)

        self._next_order_id = 0
        self._next_trade_id = 0

        self._book = _BookState()
        self._current_md: Optional[MdUpdate] = None

    @property
    def best_bid(self) -> float:
        return self._book.best_bid

    @property
    def best_ask(self) -> float:
        return self._book.best_ask

    def _fresh_order_id(self) -> int:
        oid = self._next_order_id
        self._next_order_id += 1
        return oid

    def _fresh_trade_id(self) -> int:
        tid = self._next_trade_id
        self._next_trade_id += 1
        return tid

    def place_order(self, ts: int, side: str, size: float, price: float) -> Order:
        order = Order(
            place_ts=int(ts),
            exchange_ts=int(ts) + self.execution_latency_us,
            order_id=self._fresh_order_id(),
            side=side,
            size=float(size),
            price=float(price),
        )
        self._actions_queue.append(order)
        return order

    def cancel_order(self, ts: int, order_id: int) -> CancelOrder:
        cancel = CancelOrder(
            place_ts=int(ts),
            exchange_ts=int(ts) + self.execution_latency_us,
            order_id_to_cancel=int(order_id),
        )
        self._actions_queue.append(cancel)
        return cancel

    def _md_queue_ts(self) -> int:
        return self._md_queue[0].exchange_ts if self._md_queue else np.iinfo(np.int64).max

    def _actions_queue_ts(self) -> int:
        return (
            self._actions_queue[0].exchange_ts
            if self._actions_queue
            else np.iinfo(np.int64).max
        )

    def _apply_md(self, md: MdUpdate) -> None:
        self._current_md = md
        if md.orderbook is not None:
            self._book.best_bid = md.orderbook.best_bid
            self._book.best_ask = md.orderbook.best_ask
        if md.trade is not None:
            self._book.last_trade_px = md.trade.price
        self._updates_queue.push(md.receive_ts, md)

    def _apply_action(self, action: Action) -> None:
        if isinstance(action, Order):
            self._resting[action.order_id] = action
        elif isinstance(action, CancelOrder):
            self._resting.pop(action.order_id_to_cancel, None)

    def _try_fill(self, order: Order) -> Optional[OwnTrade]:
        executed_at: Optional[float] = None
        execute_kind: Optional[str] = None
        last_trade = self._book.last_trade_px
        has_trade = not np.isnan(last_trade)

        if order.side == SIDE_BID:
            if self._book.best_ask <= order.price:
                executed_at = order.price
                execute_kind = "BOOK"
            elif has_trade and last_trade <= order.price:
                executed_at = order.price
                execute_kind = "TRADE"
        else:
            if self._book.best_bid >= order.price:
                executed_at = order.price
                execute_kind = "BOOK"
            elif has_trade and last_trade >= order.price:
                executed_at = order.price
                execute_kind = "TRADE"

        if executed_at is None:
            return None

        assert self._current_md is not None
        return OwnTrade(
            place_ts=order.place_ts,
            exchange_ts=self._current_md.exchange_ts,
            receive_ts=self._current_md.exchange_ts + self.md_latency_us,
            trade_id=self._fresh_trade_id(),
            order_id=order.order_id,
            side=order.side,
            size=order.size,
            price=executed_at,
            execute=execute_kind,
        )

    def _match_all(self) -> None:
        if not self._resting:
            return
        filled_ids: List[int] = []
        for oid, order in self._resting.items():
            trade = self._try_fill(order)
            if trade is not None:
                self._updates_queue.push(trade.receive_ts, trade)
                filled_ids.append(oid)
        for oid in filled_ids:
            self._resting.pop(oid, None)

    def tick(self) -> Tuple[int, Optional[List[StrategyEvent]]]:
        while True:
            md_ts = self._md_queue_ts()
            act_ts = self._actions_queue_ts()
            upd_ts = self._updates_queue.peek_key()

            if md_ts >= np.iinfo(np.int64).max and act_ts >= np.iinfo(np.int64).max:
                if upd_ts >= np.iinfo(np.int64).max:
                    return upd_ts, None
                key, bucket = self._updates_queue.pop_first()
                return key, bucket

            if upd_ts <= md_ts and upd_ts <= act_ts:
                key, bucket = self._updates_queue.pop_first()
                return key, bucket

            if md_ts <= act_ts:
                self._apply_md(self._md_queue.popleft())
                self._match_all()
                self._book.reset_trade()
            else:
                self._apply_action(self._actions_queue.popleft())
                self._match_all()
                self._book.reset_trade()
