from order import Order, Fill, OrderSide, OrderStatus

# Vault for Orders.
class OrderBook:
    """
    Vault for Orders:

    - which orders we have placed.
    - which of them are active.
    - which are canceled.
    - which are executed.
    """

    # constructor.
    def __init__(self):
        self._orders: dict[int, Order] = {}
        self._next_id: int = 0

    # get all active Orders.
    @property
    def pending_orders(self) -> list[Order]:
        """
        Return all active Orders.
        """

        return [order for order in self._orders.values() if order.is_active]

    # get all orders.
    @property
    def all_orders(self) -> list[Order]:
        """
        Return all Orders.
        """

        return list(self._orders.values())

    # place order.
    def place_order(
        self,
        side: OrderSide,
        price: float,
        quantity: float,
        timestamp: int
    ) -> Order:
        """
        Create new limit order and add it in book.
        """

        order = Order(
            id          = self._next_id,
            side        = side,
            price       = price,
            quantity    = quantity,
            timestamp   = timestamp,
        )

        self._orders[order.id] = order
        self._next_id += 1

        return order
    
    # cancel Order.
    def cancel_order(
        self,
        order_id: int
    ) -> bool:
        """
        Cancel an order by its ID.
        Returns:
        - True - if the order is found and canceled.
        - False - if the order cannot be canceled.
        """

        order = self._orders.get(order_id)

        if order is None:
            return False
        
        if not order.is_active:
            return False
        
        order.status = OrderStatus.CANCELED
        return True
    
    # cancel all Orders.
    def cancel_all(self) -> int:
        """
        Cancel all active orders.

        Returns the number of canceled orders.
        """

        count = 0
        for order in self._orders.values():
            if order.is_active:
                order.status = OrderStatus.CANCELED
                count += 1

        return count
    
    # execute Order.
    def _execute_order(
        self,
        order: Order,
        execution_price: float,
        availible_volume: float,
        timestamp: int
    ) -> Fill:
        """
        Execute an order fully or partially.
        """

        fill_quantity = min(order.remaining_quantity, availible_volume)

        order.filled_quantity += fill_quantity

        if order.remaining_quantity <= 0:
            order.status = OrderStatus.FILLED
        else:
            order.status = OrderStatus.PARTIALLY_FILLED

        return Fill(
            order_id    = order.id,
            side        = order.side,
            price       = execution_price,
            quantity    = fill_quantity,
            timestamp   = timestamp,
        )

    # check buy limit execution order.
    def _try_match_buy(
        self,
        order: Order,
        snapshot
    ) -> Fill | None:
        """
        Check the execution of a BUY limit order.
        """

        if snapshot.best_ask > order.price:
            return None
        
        execution_price     = snapshot.best_ask
        availible_volume    = snapshot.asks[0].amount

        return self._execute_order(
            order               = order,
            execution_price     = execution_price,
            availible_volume    = availible_volume,
            timestamp           = snapshot.timestamp,
        )
    
    # check sell limit execution order.
    def _try_match_sell(
        self, 
        order: Order, 
        snapshot
    ) -> Fill | None:
        """
        Check the execution of a SELL limit order.
        """

        if snapshot.best_bid < order.price:
            return None

        execution_price     = snapshot.best_bid
        availible_volume    = snapshot.bids[0].amount

        return self._execute_order(
            order               = order,
            execution_price     = execution_price,
            availible_volume    = availible_volume,
            timestamp           = snapshot.timestamp,
        )
    
    # check execution of all orders based on current LOB snapshot.
    def match_orders(
        self,
        snapshot
    ) -> list[Fill]:
        """
        Check the execution of our active orders against the current LOB snapshot.

        Execution logic:

        BUY:
            The order is executed if snapshot.best_ask <= order.price.
            Execution price = snapshot.best_ask.
            Available volume = snapshot.asks[0].amount.

        SELL:
            The order is executed if snapshot.best_bid >= order.price.
            Execution price = snapshot.best_bid.
            Available volume = snapshot.bids[0].amount.
        """

        fills: list[Fill] = []

        for order in self.pending_orders:

            if order.side == OrderSide.BUY:
                fill = self._try_match_buy(order, snapshot)
            elif order.side == OrderSide.SELL:
                fill = self._try_match_sell(order, snapshot)
            else:
                fill = None
            if fill is not None:
                fills.append(fill)

        return fills
    
    # get info.
    def __repr__(self) -> str:
        return (
            f"OrderBook("
            f"total_orders={len(self._orders)}, "
            f"pending_orders={len(self.pending_orders)})"
        )