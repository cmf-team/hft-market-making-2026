import pandas as pd
import pytest

from backtest_engine import BacktestEngine
from data_feed import DataFeed
from domain_types import LOBUpdate, Side
from strategy import Quote


class FixedQuoteStrategy:
    T = 1.0

    def __init__(self, bid_price: float, ask_price: float) -> None:
        self.bid_price = bid_price
        self.ask_price = ask_price
        self.calls = []

    def compute_quotes(self, current_lob: LOBUpdate, inventory: float, time_left: float) -> Quote:
        self.calls.append(
            {
                "timestamp": current_lob.timestamp,
                "inventory": inventory,
                "time_left": time_left,
            }
        )
        return Quote(
            bid_price=self.bid_price,
            ask_price=self.ask_price,
            reservation_price=(self.bid_price + self.ask_price) / 2.0,
            microprice=(current_lob.bid_price + current_lob.ask_price) / 2.0,
            half_spread=(self.ask_price - self.bid_price) / 2.0,
        )


def make_lob(
    bid_price: float,
    ask_price: float,
    timestamp: int,
) -> LOBUpdate:
    return LOBUpdate(
        bid_price=bid_price,
        ask_price=ask_price,
        bid_size=10.0,
        ask_size=10.0,
        timestamp=timestamp,
    )


def test_backtest_loop_places_cancels_quotes_and_records_equity(tmp_path) -> None:
    path = tmp_path / "lob.csv"
    pd.DataFrame(
        {
            "timestamp": [1, 2, 3],
            "bid_price": [100.0, 100.0, 100.0],
            "ask_price": [101.0, 101.0, 101.0],
            "bid_size": [10.0, 10.0, 10.0],
            "ask_size": [10.0, 10.0, 10.0],
        }
    ).to_csv(path, index=False)
    strategy = FixedQuoteStrategy(bid_price=99.0, ask_price=102.0)
    engine = BacktestEngine(
        data_feed=DataFeed(path),
        strategy=strategy,
        order_size=2.0,
        max_ticks=3,
    )

    summary = engine.run()

    assert engine.ticks_processed == 3
    assert len(strategy.calls) == 3
    assert len(engine.matching_engine.active_orders()) == 2
    assert [order.order_id for order in engine.matching_engine.active_orders()] == [5, 6]
    assert len(engine.equity_curve) == 3
    assert len(engine.equity_curve_frame()) == 3
    assert engine.trade_log().empty
    assert summary["final_pnl"] == 0.0
    assert summary["final_cash"] == 0.0
    assert summary["trade_count"] == 0
    assert summary["turnover"] == 0.0


def test_backtest_loop_processes_resting_order_fills_before_new_quotes() -> None:
    strategy = FixedQuoteStrategy(bid_price=101.0, ask_price=99.0)
    engine = BacktestEngine(
        data_feed=[
            make_lob(bid_price=100.0, ask_price=101.0, timestamp=1),
            make_lob(bid_price=100.0, ask_price=100.5, timestamp=2),
        ],
        strategy=strategy,
        order_size=1.5,
        max_ticks=2,
    )

    summary = engine.run()
    trades = engine.performance_tracker.trade_log

    assert [trade.side for trade in trades] == [Side.BUY, Side.SELL]
    assert [trade.price for trade in trades] == [101.0, 99.0]
    assert [trade.quantity for trade in trades] == [1.5, 1.5]
    assert [trade.timestamp for trade in trades] == [2, 2]
    assert summary["final_inventory"] == 0.0
    assert summary["final_cash"] == pytest.approx(-3.0)
    assert summary["trade_count"] == 2
    assert summary["turnover"] == pytest.approx(300.0)
    assert engine.equity_curve.iloc[-1]["pnl"] == pytest.approx(-3.0)
    assert engine.trade_log()["order_id"].tolist() == [1, 2]


def test_backtest_quote_every_tick_false_keeps_resting_orders() -> None:
    strategy = FixedQuoteStrategy(bid_price=99.0, ask_price=102.0)
    engine = BacktestEngine(
        data_feed=[
            make_lob(bid_price=100.0, ask_price=101.0, timestamp=1),
            make_lob(bid_price=100.0, ask_price=101.0, timestamp=2),
        ],
        strategy=strategy,
        order_size=1.0,
        max_ticks=2,
        quote_every_tick=False,
    )

    engine.run()

    assert len(strategy.calls) == 1
    assert [order.order_id for order in engine.matching_engine.active_orders()] == [1, 2]
