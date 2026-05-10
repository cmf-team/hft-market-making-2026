import math


class AvellanedaStoikovStrategy:
    """Baseline Avellaneda-Stoikov (2008) market making."""

    def __init__(
        self,
        gamma=0.2,
        sigma=0.002,
        horizon_steps=200,
        k=1.5,
        tick_size=1e-6,
        order_size=1.0,
    ):
        self.gamma = gamma
        self.sigma = sigma
        self.horizon_steps = horizon_steps
        self.k = k
        self.tick_size = tick_size
        self.order_size = order_size

    def _optimal_half_spread(self, t):
        remaining = max(1, self.horizon_steps - t)
        # inventory and volatility widen spread as horizon shrinks AS style lump
        risk_term = 0.5 * self.gamma * (self.sigma ** 2) * remaining
        # higher k lowers this term tighter quotes if market is deep
        liq_term = (1.0 / self.gamma) * math.log(1.0 + self.gamma / self.k)
        return max(self.tick_size, risk_term + liq_term)

    def quote(self, mid_price, inventory, t, context=None):
        # t matches engine row index only a coarse clock here
        remaining = max(1, self.horizon_steps - t)
        # inventory skew pushes quotes to unload position
        reservation_price = mid_price - inventory * self.gamma * (self.sigma ** 2) * remaining
        half_spread = self._optimal_half_spread(t)

        bid = max(self.tick_size, reservation_price - half_spread)
        # keep at least one tick gap so bid and ask never collapse
        ask = max(bid + self.tick_size, reservation_price + half_spread)
        return bid, ask, self.order_size


class EnhancedMicropriceASStrategy(AvellanedaStoikovStrategy):
    """AS quotes shifted by clipped microprice minus mid."""

    def __init__(self, microprice_weight=0.6, max_signal_skew=5e-6, **kwargs):
        super().__init__(**kwargs)
        self.microprice_weight = microprice_weight
        self.max_signal_skew = max_signal_skew

    def quote(self, mid_price, inventory, t, context=None):
        context = context or {}
        microprice = context.get("microprice", mid_price)
        signal = microprice - mid_price
        # clip so microprice noise does not blow past tick realism
        clamped_signal = max(-self.max_signal_skew, min(self.max_signal_skew, signal))

        bid, ask, size = super().quote(mid_price, inventory, t, context=context)
        skew = self.microprice_weight * clamped_signal
        return max(self.tick_size, bid + skew), max(self.tick_size, ask + skew), size
