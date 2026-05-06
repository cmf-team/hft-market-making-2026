import numpy as np
from order import OrderSide

class AvellanedaStoikov:

    # constructor.
    def __init__(self, gamma, k, window, use_microprice=False):

        # values
        self._gamma = gamma     # risk aversion.
        self._k = k             # order inventory
        self._window = window   # window size for sigma calc.
        self._prices = []       # history of mid_price for sigma calc.
        self._use_microprice = use_microprice

    # r calc.
    def _reservation_price(
        self, 
        mid, 
        inventory, 
        sigma
    ) -> float:
        return mid - inventory * self._gamma * sigma**2 * (1.0)

    # optimal spread calc.
    def _optimal_spread(self, sigma, mid) -> float: 
        return (self._gamma * sigma**2 * (1.0) + (2/self._gamma) * np.log(1 + self._gamma/self._k)) * mid

    # called on every LOB snapshot.
    def on_lob(
        self, 
        snapshot, 
        portfolio
    ) -> list[tuple]:
        """
        Called on every LOB snapshot.
        Returns a list of (side, price, quantity) orders to place.
        """

        # 0.0 
        fair_price = snapshot.microprice if self._use_microprice else snapshot.mid_price

        # 1.0. add mid_price in history.
        self._prices.append(fair_price )

        # 2.0. calc sigma.
        if len(self._prices) < self._window:
            return []
        
        prices = np.array(self._prices[-self._window:])
        log_returns = np.diff(np.log(prices))
        sigma = np.std(log_returns)
        
        if sigma < 1e-8:
            return []

        # 3.0 calc r, spread, bid, ask
        r      = self._reservation_price(fair_price , portfolio._inventory, sigma)
        spread = self._optimal_spread(sigma, fair_price )
        bid = r - spread / 2
        ask = r + spread / 2

        # 4.0 return orders
        quantity = 100
        return [
            (OrderSide.BUY,  bid, quantity),
            (OrderSide.SELL, ask, quantity),
        ]