from order import Fill, OrderSide


# portfolio class.
class Portfolio:

    # constructor.
    def __init__(self, initial_cash: float):

        # variables.
        self._cash = initial_cash   # Current cash.
        self._inventory = 0.0       # The current position in the base asset, it can be negative.
        self._initial_cash = initial_cash
        self._turnover = 0.0
        self._n_fills = 0

    # update cash and inventory.
    def process_fill(self, fill: Fill):
        """
        Update cash and inventory after an order execution.
        """

        self._turnover += fill.price * fill.quantity
        self._n_fills += 1

        if OrderSide.BUY == fill.side:
            self._inventory += fill.quantity
            self._cash -= fill.price * fill.quantity

        if OrderSide.SELL == fill.side:
            self._inventory -= fill.quantity
            self._cash += fill.price * fill.quantity

    # get current pnl.
    def pnl(self, mid_price: float) -> float:
        """
        Current PNL (unrealized + realized).
        """

        return self._cash + self._inventory * mid_price - self._initial_cash

    # get info.
    def __repr__(self):
        return (
            f"Portfolio("
            f"cash={self._cash:.2f}, "
            f"inventory={self._inventory:.0f}, "
            f"turnover={self._turnover:.2f}, "
            f"n_fills={self._n_fills})"
        )



