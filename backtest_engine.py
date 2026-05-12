"""Minimal event-driven backtest loop for top-of-book market making."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pandas as pd

from data_feed import DataFeed
from domain_types import LOBUpdate, Side
from matching_engine import MatchingEngine
from performance_tracker import PerformanceTracker
from strategy import AvellanedaStoikovStrategy, Quote


class QuoteStrategy(Protocol):
    """Strategy interface consumed by ``BacktestEngine``."""

    T: float

    def compute_quotes(
        self,
        current_lob: LOBUpdate,
        inventory: float,
        time_left: float,
    ) -> Quote:
        """Return target bid and ask quotes."""


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    """Backtest controls for order placement cadence and run length."""

    order_size: float
    max_ticks: int | None = None
    quote_every_tick: bool = True


class BacktestEngine:
    """Run the MVP market-making loop over a ``DataFeed``.

    Fills occur only when the market crosses resting user limit orders already
    in the ``MatchingEngine``. New quotes are placed after the current tick has
    been processed and marked, so they cannot fill on the same tick.
    """

    def __init__(
        self,
        data_feed: DataFeed | Iterable[LOBUpdate] | str | Path,
        strategy: AvellanedaStoikovStrategy | QuoteStrategy,
        order_size: float,
        max_ticks: int | None = None,
        quote_every_tick: bool = True,
        matching_engine: MatchingEngine | None = None,
        performance_tracker: PerformanceTracker | None = None,
    ) -> None:
        if order_size <= 0.0:
            raise ValueError("order_size must be positive")
        if max_ticks is not None and max_ticks < 0:
            raise ValueError("max_ticks must be non-negative or None")

        self.data_feed = DataFeed(data_feed) if isinstance(data_feed, (str, Path)) else data_feed
        self.strategy = strategy
        self.config = BacktestConfig(
            order_size=float(order_size),
            max_ticks=max_ticks,
            quote_every_tick=quote_every_tick,
        )
        self.matching_engine = matching_engine or MatchingEngine()
        self.performance_tracker = performance_tracker or PerformanceTracker()
        self._ticks_processed = 0

    def run(self) -> dict[str, float]:
        """Execute the backtest loop and return performance summary."""

        self._reset_feed_if_supported()
        self._ticks_processed = 0

        for lob in self.data_feed:
            if self.config.max_ticks is not None and self._ticks_processed >= self.config.max_ticks:
                break

            trades = self.matching_engine.process_next_tick(lob)
            self.performance_tracker.update_on_trades(trades)
            self.performance_tracker.mark_to_market(lob)

            if self._should_quote():
                quote = self.strategy.compute_quotes(
                    current_lob=lob,
                    inventory=self.performance_tracker.inventory,
                    time_left=self._time_left(),
                )
                self._cancel_active_orders()
                self._place_quotes(quote, lob.timestamp)

            self._ticks_processed += 1

        return self.performance_tracker.summary()

    @property
    def equity_curve(self) -> pd.DataFrame:
        """Marked portfolio equity after each processed tick."""

        return self.performance_tracker.equity_curve

    def equity_curve_frame(self) -> pd.DataFrame:
        """Return marked portfolio equity after each processed tick."""

        return self.performance_tracker.equity_curve

    def trade_log(self) -> pd.DataFrame:
        """Return filled trades as a DataFrame."""

        return self.performance_tracker.trade_log_frame()

    @property
    def ticks_processed(self) -> int:
        return self._ticks_processed

    def _should_quote(self) -> bool:
        if self.config.quote_every_tick:
            return True
        return len(self.matching_engine.active_orders()) == 0

    def _cancel_active_orders(self) -> None:
        for order in self.matching_engine.active_orders():
            self.matching_engine.cancel_order(order.order_id)

    def _place_quotes(self, quote: Quote, timestamp) -> None:
        self.matching_engine.place_order(
            price=quote.bid_price,
            side=Side.BUY,
            qty=self.config.order_size,
            timestamp=timestamp,
        )
        self.matching_engine.place_order(
            price=quote.ask_price,
            side=Side.SELL,
            qty=self.config.order_size,
            timestamp=timestamp,
        )

    def _time_left(self) -> float:
        horizon = float(getattr(self.strategy, "T", 1.0))
        if self.config.max_ticks is None or self.config.max_ticks == 0:
            return horizon

        remaining_ticks = max(self.config.max_ticks - self._ticks_processed, 0)
        return horizon * (remaining_ticks / self.config.max_ticks)

    def _reset_feed_if_supported(self) -> None:
        reset = getattr(self.data_feed, "reset", None)
        if callable(reset):
            reset()
