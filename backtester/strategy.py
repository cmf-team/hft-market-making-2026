"""Strategy base class and helper types."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, TYPE_CHECKING

from .orderbook import OwnOrder, Side

if TYPE_CHECKING:
    from .orderbook import LOBState, MatchingEngine
    from .data import LOBEvent, TradeEvent


@dataclass
class Action:
    """Strategy returns a list of these each step.

    `kind` in {'place', 'cancel', 'cancel_all', 'cancel_side'}.
    """
    kind: str
    side: Optional[Side] = None
    price: Optional[float] = None
    qty: Optional[float] = None
    oid: Optional[int] = None


class Strategy:
    name: str = "base"

    def on_lob(self, lob: "LOBState", engine: "MatchingEngine",
               inventory: float, ts_us: int) -> List[Action]:
        return []

    def on_trade(self, trade: "TradeEvent", lob: "LOBState",
                 engine: "MatchingEngine", inventory: float,
                 ts_us: int) -> List[Action]:
        return []

    def on_fill(self, fill, lob: "LOBState", inventory: float) -> None:
        return None
