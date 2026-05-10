"""Trivial market-maker for engine smoke-testing.

Quotes a fixed-width spread around the mid. Cancels and re-quotes on every
new snapshot. Not a real strategy — exists only to exercise place / cancel /
match / metrics paths.
"""
from __future__ import annotations

from backtester.orders import Order, Side
from backtester.strategy import Context, Strategy


class NaiveMMStrategy(Strategy):
    def __init__(
        self,
        half_spread_bps: float = 5.0,   # 5 bps = 0.05%
        order_qty: float = 1000.0,
        requote_min_dt_us: int = 1_000_000,  # 1 second
        max_inventory: float = 1e7,
    ) -> None:
        self.half_spread = half_spread_bps * 1e-4
        self.order_qty = order_qty
        self.requote_min_dt = requote_min_dt_us
        self.max_inventory = max_inventory
        self._last_quote_ts = 0
        self._buy_id: int | None = None
        self._sell_id: int | None = None

    def on_snapshot(self, ctx: Context) -> None:
        if ctx.ts - self._last_quote_ts < self.requote_min_dt:
            return
        self._last_quote_ts = ctx.ts

        mid = ctx.book.mid()
        if mid <= 0:
            return

        # Cancel any old quotes.
        if self._buy_id is not None:
            ctx.orders.cancel(self._buy_id, ctx.ts)
        if self._sell_id is not None:
            ctx.orders.cancel(self._sell_id, ctx.ts)
        self._buy_id = None
        self._sell_id = None

        bid_px = mid * (1.0 - self.half_spread)
        ask_px = mid * (1.0 + self.half_spread)

        inv = ctx.metrics.inventory
        if inv < self.max_inventory:
            self._buy_id = ctx.orders.place(Side.BUY, bid_px, self.order_qty, ctx.ts).id
        if inv > -self.max_inventory:
            self._sell_id = ctx.orders.place(Side.SELL, ask_px, self.order_qty, ctx.ts).id

    def on_fill(self, ctx: Context, order: Order, qty: float, price: float) -> None:
        # Forget the id once it's done.
        if order.id == self._buy_id and not order.is_open:
            self._buy_id = None
        if order.id == self._sell_id and not order.is_open:
            self._sell_id = None
