
from __future__ import annotations

import math
from collections import deque
from typing import Deque, Optional, Tuple

import numpy as np

from mm_backtester.strategies.base import BaseStrategy
from mm_backtester.types import MdUpdate, OrderbookSnapshot

SPREAD_FORMULA_FULL = "full"
SPREAD_FORMULA_PRACTICAL = "practical"

class AvellanedaStoikov2008(BaseStrategy):

    def __init__(
        self,
        *,
        order_size: float,
        quote_interval_us: int,
        gamma: float,
        sigma_window_us: int,
        spread_formula: str = SPREAD_FORMULA_PRACTICAL,
        k: Optional[float] = None,
        horizon_us: Optional[int] = None,
        max_inventory: float = float("inf"),
        warmup_us: Optional[int] = None,
    ) -> None:
        if warmup_us is None:
            warmup_us = sigma_window_us
        super().__init__(
            order_size=order_size,
            quote_interval_us=quote_interval_us,
            warmup_us=warmup_us,
        )
        if spread_formula not in (SPREAD_FORMULA_FULL, SPREAD_FORMULA_PRACTICAL):
            raise ValueError(f"Unknown spread_formula: {spread_formula!r}")
        if spread_formula == SPREAD_FORMULA_FULL and (k is None or horizon_us is None):
            raise ValueError("`k` and `horizon_us` are required when spread_formula='full'")

        self.gamma = float(gamma)
        self.k = float(k) if k is not None else None
        self.horizon_us = int(horizon_us) if horizon_us is not None else None
        self.sigma_window_us = int(sigma_window_us)
        self.spread_formula = spread_formula
        self.max_inventory = float(max_inventory)

        self._mid_ts: Deque[int] = deque()
        self._mid_px: Deque[float] = deque()

    def _record_mid(self, ts: int, mid: float) -> None:
        self._mid_ts.append(ts)
        self._mid_px.append(mid)
        cutoff = ts - self.sigma_window_us
        while self._mid_ts and self._mid_ts[0] < cutoff:
            self._mid_ts.popleft()
            self._mid_px.popleft()

    def on_md(self, md: MdUpdate) -> None:
        if md.orderbook is not None:
            self._record_mid(md.exchange_ts, md.orderbook.mid_price)

    def _estimate_theta(self) -> float:
        if len(self._mid_px) < 3:
            return 0.0
        prices = np.fromiter(self._mid_px, dtype=np.float64)
        rets = np.diff(prices)
        if len(rets) < 2:
            return 0.0
        std_per_step = float(rets.std(ddof=1))

        if self.spread_formula == SPREAD_FORMULA_FULL:
            avg_dt_us = (self._mid_ts[-1] - self._mid_ts[0]) / (len(prices) - 1)
            if avg_dt_us <= 0:
                return std_per_step
            assert self.horizon_us is not None
            return std_per_step * math.sqrt(self.horizon_us / avg_dt_us)
        return std_per_step

    def _reference_price(self, orderbook: OrderbookSnapshot) -> float:
        return orderbook.mid_price

    def compute_quotes(
        self, ts: int, orderbook: OrderbookSnapshot
    ) -> Optional[Tuple[float, float, float, float]]:
        theta = self._estimate_theta()
        if theta <= 0:
            return None

        s = self._reference_price(orderbook)
        q = self._inventory / max(self.order_size, 1e-12)

        if self.spread_formula == SPREAD_FORMULA_FULL:
            assert self.k is not None
            theta2 = theta * theta
            inventory_skew = q * self.gamma * theta2
            log_term = math.log(1.0 + self.gamma / max(self.k, 1e-12))
            half_spread = 0.5 * (self.gamma * theta2 + (2.0 / self.gamma) * log_term)
        else:
            inventory_skew = q * self.gamma * theta
            half_spread = 0.5 * (1.0 + self.gamma) * theta

        reservation = s - inventory_skew
        bid_price = reservation - half_spread
        ask_price = reservation + half_spread

        bid_size = self.order_size if self._inventory < self.max_inventory else 0.0
        ask_size = self.order_size if self._inventory > -self.max_inventory else 0.0

        return bid_price, ask_price, bid_size, ask_size
