"""Avellaneda–Stoikov with microprice + 2018 extensions.

Departures from the 2008 baseline:

1.  **Reference price = microprice** instead of mid:

        m = (B * ask + A * bid) / (A + B)

    where A, B are best-level sizes. The microprice incorporates queue
    imbalance and is a better short-horizon predictor of the next mid
    move (see Stoikov 2018, "The Micro-Price").

2.  **Asymmetric quoting around the microprice.** AS-2008 places quotes
    symmetrically around the reservation price `r`, but with a biased
    reference the symmetric spread already captures the imbalance signal.
    We additionally tilt the half-spreads `(delta_b, delta_a)` so that
    when the microprice is above mid (sell pressure cleared, buyers in
    control), our ask is pulled in and our bid is pushed out — and vice
    versa. This emulates the "skew" term in the 2018 closed-form.

3.  **Volatility shrinkage as imbalance grows** — when the book is
    extremely imbalanced the next-tick move is nearly deterministic, so
    we down-scale sigma by `1 - |I|` where `I = (B - A) / (B + A)`. This
    avoids over-widening on imbalance-driven moves.

The base inventory-skew + spread formula from AS-2008 is otherwise
preserved, so the two strategies are directly comparable.
"""
from __future__ import annotations

from typing import List

import numpy as np

from .avellaneda_stoikov_2008 import AvellanedaStoikov2008
from ..orderbook import Side
from ..strategy import Action


class AvellanedaStoikovMicroprice(AvellanedaStoikov2008):
    name = "AS-Microprice"

    def __init__(self, *args, imbalance_skew: float = 0.5,
                 vol_shrink: bool = True, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.imbalance_skew = imbalance_skew
        self.vol_shrink = vol_shrink

    def _reference_price(self, lob) -> float:
        return lob.microprice

    def _compute_quotes(self, lob, inventory: float, ts_us: int):
        if self._t0_us is None:
            self._t0_us = ts_us
        m = lob.microprice
        mid = lob.mid
        sigma = self._estimate_sigma()
        # imbalance in [-1, 1]; +1 = bid-heavy
        B, A = lob.best_bid_size, lob.best_ask_size
        denom = B + A
        I = (B - A) / denom if denom > 0 else 0.0

        if self.vol_shrink:
            sigma = sigma * max(1.0 - abs(I), 0.05)

        k = self._estimate_k()
        elapsed_sec = (ts_us - self._t0_us) / 1e6
        T_minus_t = max(self.T_sec - (elapsed_sec % self.T_sec), 1.0)

        risk = self.gamma * sigma * sigma * T_minus_t
        q_norm = inventory / max(self.inventory_cap, 1e-9)
        r = m - q_norm * risk
        spread = 0.5 * risk + (1.0 / self.gamma) * np.log(1.0 + self.gamma / max(k, 1e-9))

        # Use the imbalance ratio directly as a meaningful skew signal,
        # scaled by the AS spread so the tilt is in the same magnitude
        # regime as the spread itself. (m - mid) in price units is
        # typically << 1 tick on this asset and rounds away.
        skew = self.imbalance_skew * I * spread

        bid = r - spread - skew
        ask = r + spread - skew

        bid = self._round_to_tick(bid, Side.BID)
        ask = self._round_to_tick(ask, Side.ASK)
        return bid, ask, m, sigma, k

    def on_lob(self, lob, engine, inventory: float, ts_us: int) -> List[Action]:
        # update vol with mid (consistent with AS), but compute quotes off microprice
        self._update_vol(lob.mid, ts_us)
        if ts_us - self._last_quote_us < self.quote_throttle_us:
            return []
        self._last_quote_us = ts_us

        bid, ask, *_ = self._compute_quotes(lob, inventory, ts_us)

        actions: List[Action] = [Action(kind="cancel_all")]
        if inventory < self.inventory_cap and bid < lob.best_ask:
            actions.append(Action(kind="place", side=Side.BID,
                                  price=bid, qty=self.order_size))
        if inventory > -self.inventory_cap and ask > lob.best_bid:
            actions.append(Action(kind="place", side=Side.ASK,
                                  price=ask, qty=self.order_size))
        return actions
