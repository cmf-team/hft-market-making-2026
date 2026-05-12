"""Avellaneda-Stoikov quoting strategy with microprice adjustment."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Protocol

from domain_types import LOBUpdate


class MicropriceModel(Protocol):
    """Minimal calibrator interface consumed by the strategy."""

    def get_adjustment(self, imbalance: float, spread: float) -> float:
        """Return microprice adjustment in price units."""


@dataclass(frozen=True, slots=True)
class Quote:
    """Target bid/ask quote pair."""

    bid_price: float
    ask_price: float
    reservation_price: float
    microprice: float
    half_spread: float


class AvellanedaStoikovStrategy:
    """Compute AS quotes around a calibrated microprice.

    The reservation price follows the 2008 inventory-risk term, replacing the
    raw mid with the calibrated microprice:

    ``R = microprice - inventory * gamma * sigma^2 * time_left``.

    The strategy returns quotes at ``R +/- half_spread`` where:

    ``half_spread = 0.5 * gamma * sigma^2 * time_left
                   + (1 / gamma) * log(1 + gamma / k)``.
    """

    def __init__(
        self,
        gamma: float,
        sigma: float,
        T: float,
        k: float,
        microprice_calibrator: MicropriceModel,
    ) -> None:
        if gamma <= 0.0:
            raise ValueError("gamma must be positive")
        if sigma < 0.0:
            raise ValueError("sigma must be non-negative")
        if T <= 0.0:
            raise ValueError("T must be positive")
        if k <= 0.0:
            raise ValueError("k must be positive")

        self.gamma = float(gamma)
        self.sigma = float(sigma)
        self.T = float(T)
        self.k = float(k)
        self.microprice_calibrator = microprice_calibrator

    def compute_quotes(
        self,
        current_lob: LOBUpdate,
        inventory: float,
        time_left: float,
    ) -> Quote:
        """Return target bid/ask quotes for the current top-of-book state."""

        if current_lob.ask_price <= current_lob.bid_price:
            raise ValueError("current_lob must have ask_price > bid_price")
        if current_lob.bid_size + current_lob.ask_size <= 0.0:
            raise ValueError("current_lob must have positive displayed size")

        clamped_time_left = min(max(float(time_left), 0.0), self.T)
        mid_price = (current_lob.bid_price + current_lob.ask_price) / 2.0
        spread = current_lob.ask_price - current_lob.bid_price
        imbalance = current_lob.bid_size / (current_lob.bid_size + current_lob.ask_size)
        microprice_adjustment = self.microprice_calibrator.get_adjustment(
            imbalance=imbalance,
            spread=spread,
        )
        microprice = mid_price + microprice_adjustment

        inventory_penalty = inventory * self.gamma * self.sigma**2 * clamped_time_left
        reservation_price = microprice - inventory_penalty
        half_spread = self._half_spread(clamped_time_left)

        return Quote(
            bid_price=reservation_price - half_spread,
            ask_price=reservation_price + half_spread,
            reservation_price=reservation_price,
            microprice=microprice,
            half_spread=half_spread,
        )

    def _half_spread(self, time_left: float) -> float:
        risk_component = 0.5 * self.gamma * self.sigma**2 * time_left
        liquidity_component = math.log1p(self.gamma / self.k) / self.gamma
        return risk_component + liquidity_component
