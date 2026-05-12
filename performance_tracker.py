"""Performance accounting for filled trades and top-of-book marks."""

from __future__ import annotations

from typing import Iterable

import pandas as pd

from domain_types import LOBUpdate, Side, Trade


class PerformanceTracker:
    """Track cash, inventory, turnover, trade log, and equity curve."""

    def __init__(self) -> None:
        self.cash = 0.0
        self.inventory = 0.0
        self.turnover = 0.0
        self.trade_log: list[Trade] = []
        self._equity_records: list[dict[str, float | object]] = []

    def update_on_trades(self, trades: Iterable[Trade]) -> None:
        """Apply filled trades to cash, inventory, and turnover."""

        for trade in trades:
            notional = float(trade.price) * float(trade.quantity)
            if trade.side is Side.BUY:
                self.inventory += float(trade.quantity)
                self.cash -= notional
            elif trade.side is Side.SELL:
                self.inventory -= float(trade.quantity)
                self.cash += notional
            else:
                raise ValueError(f"unsupported trade side: {trade.side!r}")

            self.turnover += abs(notional)
            self.trade_log.append(trade)

    def mark_to_market(self, lob: LOBUpdate) -> dict[str, float | object]:
        """Mark portfolio equity using current mid-price.

        PnL/equity is defined as ``cash + inventory * mid_price``.
        """

        mid_price = (float(lob.bid_price) + float(lob.ask_price)) / 2.0
        pnl = self.cash + self.inventory * mid_price
        record = {
            "timestamp": lob.timestamp,
            "bid_price": float(lob.bid_price),
            "ask_price": float(lob.ask_price),
            "mid_price": mid_price,
            "cash": self.cash,
            "inventory": self.inventory,
            "turnover": self.turnover,
            "pnl": pnl,
        }
        self._equity_records.append(record)
        return record

    @property
    def equity_curve(self) -> pd.DataFrame:
        """Return marked portfolio state as a DataFrame."""

        return pd.DataFrame(self._equity_records)

    def trade_log_frame(self) -> pd.DataFrame:
        """Return filled trades as a DataFrame."""

        return pd.DataFrame(
            [
                {
                    "timestamp": trade.timestamp,
                    "order_id": trade.order_id,
                    "side": trade.side.value,
                    "price": float(trade.price),
                    "quantity": float(trade.quantity),
                    "notional": float(trade.price) * float(trade.quantity),
                }
                for trade in self.trade_log
            ]
        )

    def summary(self) -> dict[str, float]:
        """Return final performance metrics."""

        equity_curve = self.equity_curve
        if equity_curve.empty:
            final_pnl = self.cash
            max_drawdown = 0.0
            mean_inventory = self.inventory
            max_abs_inventory = abs(self.inventory)
        else:
            pnl = equity_curve["pnl"]
            drawdowns = pnl.cummax() - pnl
            final_pnl = float(pnl.iloc[-1])
            max_drawdown = float(drawdowns.max())
            mean_inventory = float(equity_curve["inventory"].mean())
            max_abs_inventory = float(equity_curve["inventory"].abs().max())

        return {
            "final_pnl": final_pnl,
            "final_cash": float(self.cash),
            "final_inventory": float(self.inventory),
            "turnover": float(self.turnover),
            "trade_count": float(len(self.trade_log)),
            "max_drawdown": max_drawdown,
            "mean_inventory": mean_inventory,
            "max_abs_inventory": max_abs_inventory,
        }
