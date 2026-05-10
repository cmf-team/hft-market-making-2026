"""Backtest performance metrics.

We track the strategy's cash, inventory, turnover, and equity curve.

Conventions:
  - cash:      base currency balance (negative when we've bought, positive when we've sold).
  - inventory: position in the traded asset (positive = long, negative = short).
  - turnover:  cumulative notional traded, sum of |qty * price| across all fills.
  - equity:    cash + inventory * mark_price (mark_price = mid by default).

PnL realisation:
  - At each fill we update cash and inventory.
  - Equity is sampled periodically (e.g. on each LOB snapshot) so we can
    plot the curve and compute drawdowns / sharpe later.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .orders import Order, Side


@dataclass
class EquityPoint:
    ts: int
    cash: float
    inventory: float
    mark: float
    equity: float


@dataclass
class Metrics:
    cash: float = 0.0
    inventory: float = 0.0
    turnover: float = 0.0
    fills_count: int = 0
    buy_qty: float = 0.0
    sell_qty: float = 0.0

    equity_curve: list[EquityPoint] = field(default_factory=list)

    def on_fill(self, order: Order, qty: float, price: float, ts: int) -> None:
        notional = qty * price
        self.turnover += notional
        self.fills_count += 1
        if order.side == Side.BUY:
            self.cash -= notional
            self.inventory += qty
            self.buy_qty += qty
        else:
            self.cash += notional
            self.inventory -= qty
            self.sell_qty += qty

    def mark(self, ts: int, mark_price: float) -> None:
        eq = self.cash + self.inventory * mark_price
        self.equity_curve.append(
            EquityPoint(ts=ts, cash=self.cash, inventory=self.inventory,
                        mark=mark_price, equity=eq)
        )

    def equity(self, mark_price: float) -> float:
        return self.cash + self.inventory * mark_price

    def summary(self, final_mark: float) -> dict:
        eq = self.equity(final_mark)
        return {
            "final_cash": self.cash,
            "final_inventory": self.inventory,
            "final_mark": final_mark,
            "final_equity": eq,
            "turnover": self.turnover,
            "fills": self.fills_count,
            "buy_qty": self.buy_qty,
            "sell_qty": self.sell_qty,
        }
