"""Strategy base class.

A strategy is a passive object: the engine drives it via event callbacks.
Each callback receives a `Context` with everything the strategy needs to
make decisions and act (book view, order manager, current ts, metrics).
"""
from __future__ import annotations

from dataclasses import dataclass

from .book import OrderBook
from .metrics import Metrics
from .orders import Order, OrderManager


@dataclass
class Context:
    ts: int
    book: OrderBook
    orders: OrderManager
    metrics: Metrics


class Strategy:
    """Override the hooks you care about.

    `on_snapshot` fires after the engine has updated the book view.
    `on_trade` fires after the trade has been matched against our orders.
    `on_fill` fires after each fill, before metrics have been updated for it.
    """

    def on_start(self, ctx: Context) -> None:
        pass

    def on_snapshot(self, ctx: Context) -> None:
        pass

    def on_trade(self, ctx: Context, side: int, price: float, amount: float) -> None:
        pass

    def on_fill(self, ctx: Context, order: Order, qty: float, price: float) -> None:
        pass

    def on_finish(self, ctx: Context) -> None:
        pass
