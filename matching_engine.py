"""Minimal user limit-order matching against top-of-book market ticks."""

from __future__ import annotations

from domain_types import LOBUpdate, Order, OrderStatus, Side, Trade


class MatchingEngine:
    """Maintain active user limit orders and fill them on crossing LOB updates.

    This MVP intentionally models only full fills against the next market
    top-of-book tick. It does not maintain an exchange book, queue position,
    partial fills, fees, PnL, strategy state, or backtest orchestration.
    """

    def __init__(self) -> None:
        self._next_order_id = 1
        self._active_orders: list[Order] = []

    def place_order(
        self,
        price: float,
        side: Side,
        qty: float,
        timestamp=None,
    ) -> Order:
        """Place an active user limit order and preserve insertion order."""

        if not isinstance(side, Side):
            raise ValueError("side must be a Side enum value")
        if qty <= 0:
            raise ValueError("qty must be positive")

        order = Order(
            order_id=self._next_order_id,
            price=float(price),
            side=side,
            quantity=float(qty),
            status=OrderStatus.ACTIVE,
            timestamp=timestamp,
        )
        self._next_order_id += 1
        self._active_orders.append(order)
        return order

    def cancel_order(self, order_id: int) -> bool:
        """Cancel an active order by id.

        Returns ``True`` only when an ACTIVE order is found and cancelled.
        Cancelled or already-filled orders are not retained in the active list
        and therefore return ``False`` on later cancellation attempts.
        """

        for index, order in enumerate(self._active_orders):
            if order.order_id == order_id and order.status is OrderStatus.ACTIVE:
                order.status = OrderStatus.CANCELLED
                del self._active_orders[index]
                return True
        return False

    def active_orders(self) -> list[Order]:
        """Return active orders in deterministic insertion order."""

        return list(self._active_orders)

    def process_next_tick(self, market_lob: LOBUpdate) -> list[Trade]:
        """Fill all crossing active orders against one market LOB update.

        BUY limit orders fill when ``market_lob.ask_price <= order.price``.
        SELL limit orders fill when ``market_lob.bid_price >= order.price``.
        Trades execute at the user order's limit price, with the user order's
        side, full quantity, tick timestamp, and order id.
        """

        trades: list[Trade] = []
        remaining_orders: list[Order] = []

        for order in self._active_orders:
            if order.status is not OrderStatus.ACTIVE:
                continue

            if self._crosses(order, market_lob):
                order.status = OrderStatus.FILLED
                trades.append(
                    Trade(
                        price=order.price,
                        quantity=order.quantity,
                        side=order.side,
                        timestamp=market_lob.timestamp,
                        order_id=order.order_id,
                    )
                )
            else:
                remaining_orders.append(order)

        self._active_orders = remaining_orders
        return trades

    def _crosses(self, order: Order, market_lob: LOBUpdate) -> bool:
        if order.side is Side.BUY:
            return market_lob.ask_price <= order.price
        if order.side is Side.SELL:
            return market_lob.bid_price >= order.price
        raise ValueError(f"unsupported order side: {order.side!r}")
