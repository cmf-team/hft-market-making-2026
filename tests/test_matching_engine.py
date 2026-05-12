from domain_types import LOBUpdate, OrderStatus, Side
from matching_engine import MatchingEngine


def lob(
    bid_price: float = 99.0,
    ask_price: float = 101.0,
    bid_size: float = 10.0,
    ask_size: float = 10.0,
    timestamp=1,
) -> LOBUpdate:
    return LOBUpdate(
        bid_price=bid_price,
        ask_price=ask_price,
        bid_size=bid_size,
        ask_size=ask_size,
        timestamp=timestamp,
    )


def test_buy_crosses_ask() -> None:
    engine = MatchingEngine()
    order = engine.place_order(price=101.0, side=Side.BUY, qty=5.0)

    trades = engine.process_next_tick(lob(ask_price=100.5, timestamp=10))

    assert len(trades) == 1
    assert order.status is OrderStatus.FILLED
    assert engine.active_orders() == []


def test_sell_crosses_bid() -> None:
    engine = MatchingEngine()
    order = engine.place_order(price=99.0, side=Side.SELL, qty=5.0)

    trades = engine.process_next_tick(lob(bid_price=99.5, timestamp=10))

    assert len(trades) == 1
    assert order.status is OrderStatus.FILLED
    assert engine.active_orders() == []


def test_non_crossing_order_remains_active() -> None:
    engine = MatchingEngine()
    order = engine.place_order(price=100.0, side=Side.BUY, qty=5.0)

    trades = engine.process_next_tick(lob(ask_price=100.5))

    assert trades == []
    assert order.status is OrderStatus.ACTIVE
    assert engine.active_orders() == [order]


def test_cancelled_order_does_not_fill() -> None:
    engine = MatchingEngine()
    order = engine.place_order(price=101.0, side=Side.BUY, qty=5.0)

    assert engine.cancel_order(order.order_id) is True
    trades = engine.process_next_tick(lob(ask_price=100.5))

    assert trades == []
    assert order.status is OrderStatus.CANCELLED
    assert engine.active_orders() == []
    assert engine.cancel_order(order.order_id) is False


def test_multiple_orders_fill_deterministically_in_insertion_order() -> None:
    engine = MatchingEngine()
    first = engine.place_order(price=101.0, side=Side.BUY, qty=1.0)
    second = engine.place_order(price=102.0, side=Side.BUY, qty=2.0)
    third = engine.place_order(price=99.0, side=Side.SELL, qty=3.0)

    trades = engine.process_next_tick(lob(bid_price=100.0, ask_price=100.0, timestamp=20))

    assert [trade.order_id for trade in trades] == [
        first.order_id,
        second.order_id,
        third.order_id,
    ]
    assert [order.status for order in (first, second, third)] == [
        OrderStatus.FILLED,
        OrderStatus.FILLED,
        OrderStatus.FILLED,
    ]


def test_returned_trade_has_correct_fields() -> None:
    engine = MatchingEngine()
    order = engine.place_order(price=101.25, side=Side.BUY, qty=7.5, timestamp=5)

    trade = engine.process_next_tick(lob(ask_price=100.0, timestamp=30))[0]

    assert trade.side is Side.BUY
    assert trade.price == 101.25
    assert trade.quantity == 7.5
    assert trade.timestamp == 30
    assert trade.order_id == order.order_id
