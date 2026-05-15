
from mm_backtester import MdUpdate, Sim
from mm_backtester.types import (
    AnonTrade,
    OrderbookSnapshot,
    OwnTrade,
    SIDE_ASK,
    SIDE_BID,
)

def _snapshot(ts: int, bid: float, ask: float, size: float = 100.0) -> MdUpdate:
    return MdUpdate(
        exchange_ts=ts,
        receive_ts=ts,
        orderbook=OrderbookSnapshot(
            exchange_ts=ts,
            receive_ts=ts,
            asks=[(ask, size)],
            bids=[(bid, size)],
        ),
    )

def _print(ts: int, side: str, price: float, size: float = 1.0) -> MdUpdate:
    return MdUpdate(
        exchange_ts=ts,
        receive_ts=ts,
        trade=AnonTrade(exchange_ts=ts, receive_ts=ts, side=side, size=size, price=price),
    )

def test_bid_fill_on_book_cross() -> None:
    md = [
        _snapshot(0, bid=99.5, ask=100.5),
        _snapshot(2_000, bid=98.5, ask=99.0),
    ]
    sim = Sim(md)

    own_trades: list[OwnTrade] = []

    sim.tick()
    sim.place_order(ts=1_000, side=SIDE_BID, size=1.0, price=100.0)

    while True:
        ts, events = sim.tick()
        if events is None:
            break
        for ev in events:
            if isinstance(ev, OwnTrade):
                own_trades.append(ev)

    assert len(own_trades) == 1
    trade = own_trades[0]
    assert trade.side == SIDE_BID
    assert trade.price == 100.0
    assert trade.execute == "BOOK"

def test_ask_fill_on_trade_cross() -> None:
    md = [
        _snapshot(0, bid=99.5, ask=100.5),
        _print(2_000, side=SIDE_ASK, price=100.5),
    ]
    sim = Sim(md)
    own_trades: list[OwnTrade] = []

    sim.tick()
    sim.place_order(ts=1_000, side=SIDE_ASK, size=1.0, price=100.0)

    while True:
        ts, events = sim.tick()
        if events is None:
            break
        for ev in events:
            if isinstance(ev, OwnTrade):
                own_trades.append(ev)

    assert len(own_trades) == 1
    trade = own_trades[0]
    assert trade.side == SIDE_ASK
    assert trade.price == 100.0

def test_cancel_prevents_fill() -> None:
    md = [
        _snapshot(0, bid=99.5, ask=100.5),
        _snapshot(3_000, bid=98.5, ask=99.0),
    ]
    sim = Sim(md)
    own_trades: list[OwnTrade] = []

    sim.tick()
    order = sim.place_order(ts=1_000, side=SIDE_BID, size=1.0, price=100.0)
    sim.cancel_order(ts=2_000, order_id=order.order_id)

    while True:
        _, events = sim.tick()
        if events is None:
            break
        for ev in events:
            if isinstance(ev, OwnTrade):
                own_trades.append(ev)

    assert len(own_trades) == 0

def test_no_fill_when_book_does_not_cross() -> None:
    md = [
        _snapshot(0, bid=99.5, ask=100.5),
        _snapshot(3_000, bid=99.4, ask=100.4),
    ]
    sim = Sim(md)
    own_trades: list[OwnTrade] = []

    sim.tick()
    sim.place_order(ts=1_000, side=SIDE_BID, size=1.0, price=99.0)

    while True:
        _, events = sim.tick()
        if events is None:
            break
        for ev in events:
            if isinstance(ev, OwnTrade):
                own_trades.append(ev)

    assert len(own_trades) == 0
