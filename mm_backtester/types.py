
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

Side = str
SIDE_BID: Side = "BID"
SIDE_ASK: Side = "ASK"

@dataclass
class Order:

    place_ts: int
    exchange_ts: int
    order_id: int
    side: Side
    size: float
    price: float

@dataclass
class CancelOrder:

    place_ts: int
    exchange_ts: int
    order_id_to_cancel: int

@dataclass
class AnonTrade:

    exchange_ts: int
    receive_ts: int
    side: Side
    size: float
    price: float

@dataclass
class OwnTrade:

    place_ts: int
    exchange_ts: int
    receive_ts: int
    trade_id: int
    order_id: int
    side: Side
    size: float
    price: float
    execute: str

@dataclass
class OrderbookSnapshot:

    exchange_ts: int
    receive_ts: int
    asks: List[Tuple[float, float]]
    bids: List[Tuple[float, float]]

    @property
    def best_ask(self) -> float:
        return self.asks[0][0]

    @property
    def best_bid(self) -> float:
        return self.bids[0][0]

    @property
    def best_ask_size(self) -> float:
        return self.asks[0][1]

    @property
    def best_bid_size(self) -> float:
        return self.bids[0][1]

    @property
    def mid_price(self) -> float:
        return 0.5 * (self.best_ask + self.best_bid)

    @property
    def spread(self) -> float:
        return self.best_ask - self.best_bid

    @property
    def microprice(self) -> float:
        a, qa = self.asks[0]
        b, qb = self.bids[0]
        total = qa + qb
        if total <= 0.0:
            return self.mid_price
        return (qb * a + qa * b) / total

@dataclass
class MdUpdate:

    exchange_ts: int
    receive_ts: int
    orderbook: Optional[OrderbookSnapshot] = None
    trade: Optional[AnonTrade] = None
