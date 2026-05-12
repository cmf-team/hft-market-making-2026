"""Core domain data structures for the market data modules."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class Side(Enum):
    """Order or trade side."""

    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(Enum):
    """Lifecycle state for an order."""

    ACTIVE = "ACTIVE"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"


@dataclass(slots=True)
class Order:
    """Minimal order representation shared by later execution components."""

    order_id: int
    price: float
    side: Side
    quantity: float
    status: OrderStatus
    timestamp: Any | None = None


@dataclass(slots=True)
class Trade:
    """Executed trade event."""

    price: float
    quantity: float
    side: Side
    timestamp: Any
    order_id: int | None = None


@dataclass(slots=True)
class LOBUpdate:
    """Top-of-book snapshot/update consumed by calibration and simulation code."""

    bid_price: float
    ask_price: float
    bid_size: float
    ask_size: float
    timestamp: Any | None = None
