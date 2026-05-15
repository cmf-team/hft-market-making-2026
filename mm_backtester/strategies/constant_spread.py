
from __future__ import annotations

from typing import Optional, Tuple

from mm_backtester.strategies.base import BaseStrategy
from mm_backtester.types import OrderbookSnapshot

class ConstantSpreadStrategy(BaseStrategy):

    def __init__(
        self,
        *,
        order_size: float,
        quote_interval_us: int,
        half_spread_bps: float = 5.0,
        max_inventory: float = float("inf"),
        warmup_us: int = 0,
    ) -> None:
        super().__init__(
            order_size=order_size,
            quote_interval_us=quote_interval_us,
            warmup_us=warmup_us,
        )
        self.half_spread = half_spread_bps / 1e4
        self.max_inventory = max_inventory

    def compute_quotes(
        self, ts: int, orderbook: OrderbookSnapshot
    ) -> Optional[Tuple[float, float, float, float]]:
        mid = orderbook.mid_price
        bid_price = mid * (1.0 - self.half_spread)
        ask_price = mid * (1.0 + self.half_spread)

        bid_size = self.order_size if self._inventory < self.max_inventory else 0.0
        ask_size = self.order_size if self._inventory > -self.max_inventory else 0.0

        return bid_price, ask_price, bid_size, ask_size
