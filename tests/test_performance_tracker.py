import pytest

from domain_types import LOBUpdate, Side, Trade
from performance_tracker import PerformanceTracker


def lob(mid: float, timestamp=1) -> LOBUpdate:
    return LOBUpdate(
        bid_price=mid - 0.5,
        ask_price=mid + 0.5,
        bid_size=10.0,
        ask_size=10.0,
        timestamp=timestamp,
    )


def test_buy_sell_trades_update_cash_and_inventory_correctly() -> None:
    tracker = PerformanceTracker()

    tracker.update_on_trades(
        [
            Trade(price=100.0, quantity=2.0, side=Side.BUY, timestamp=1, order_id=1),
            Trade(price=101.0, quantity=1.0, side=Side.SELL, timestamp=2, order_id=2),
        ]
    )

    assert tracker.inventory == 1.0
    assert tracker.cash == -99.0
    assert tracker.trade_log[0].order_id == 1
    assert tracker.trade_log[1].order_id == 2


def test_pnl_is_cash_plus_inventory_marked_at_mid() -> None:
    tracker = PerformanceTracker()
    tracker.update_on_trades(
        [Trade(price=100.0, quantity=2.0, side=Side.BUY, timestamp=1, order_id=1)]
    )

    mark = tracker.mark_to_market(lob(mid=103.0, timestamp=2))

    assert mark["pnl"] == 6.0
    assert tracker.equity_curve.iloc[-1]["pnl"] == 6.0


def test_turnover_accumulates_absolute_traded_notional() -> None:
    tracker = PerformanceTracker()

    tracker.update_on_trades(
        [
            Trade(price=100.0, quantity=2.0, side=Side.BUY, timestamp=1, order_id=1),
            Trade(price=101.0, quantity=3.0, side=Side.SELL, timestamp=2, order_id=2),
        ]
    )

    assert tracker.turnover == 503.0
    assert tracker.summary()["turnover"] == 503.0


def test_max_drawdown_calculation() -> None:
    tracker = PerformanceTracker()
    tracker.update_on_trades(
        [Trade(price=100.0, quantity=1.0, side=Side.BUY, timestamp=1, order_id=1)]
    )

    tracker.mark_to_market(lob(mid=110.0, timestamp=2))
    tracker.mark_to_market(lob(mid=104.0, timestamp=3))
    tracker.mark_to_market(lob(mid=112.0, timestamp=4))

    summary = tracker.summary()

    assert summary["max_drawdown"] == pytest.approx(6.0)
    assert summary["final_pnl"] == pytest.approx(12.0)
    assert summary["final_cash"] == pytest.approx(-100.0)
    assert summary["trade_count"] == 1
    assert summary["mean_inventory"] == pytest.approx(1.0)
    assert summary["max_abs_inventory"] == pytest.approx(1.0)


def test_trade_log_frame_contains_fills() -> None:
    tracker = PerformanceTracker()
    tracker.update_on_trades(
        [Trade(price=100.0, quantity=2.0, side=Side.BUY, timestamp=1, order_id=7)]
    )

    trades = tracker.trade_log_frame()

    assert trades.to_dict("records") == [
        {
            "timestamp": 1,
            "order_id": 7,
            "side": "BUY",
            "price": 100.0,
            "quantity": 2.0,
            "notional": 200.0,
        }
    ]
