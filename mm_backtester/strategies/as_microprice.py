
from __future__ import annotations

from mm_backtester.strategies.avellaneda_stoikov import AvellanedaStoikov2008
from mm_backtester.types import MdUpdate, OrderbookSnapshot

class AvellanedaStoikovMicroprice(AvellanedaStoikov2008):

    def on_md(self, md: MdUpdate) -> None:
        if md.orderbook is not None:
            self._record_mid(md.exchange_ts, md.orderbook.microprice)

    def _reference_price(self, orderbook: OrderbookSnapshot) -> float:
        return orderbook.microprice
