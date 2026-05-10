"""Avellaneda & Stoikov (2008) market-making strategy.

Reservation price (mid-anchored):

    r(t) = s(t) - q * gamma * sigma^2 * (T - t)

Optimal half-spread:

    delta = 0.5 * gamma * sigma^2 * (T - t) + (1/gamma) * ln(1 + gamma/k)

Quotes:

    bid = r - delta,  ask = r + delta

Parameters
----------
gamma : float
    Inventory risk aversion. Higher -> tighter inventory control, wider
    skew when inventory grows.
sigma : float | None
    Volatility (price units / sqrt(sec)). If None, estimated online from
    the mid-price using an EWMA.
k : float
    Order-arrival intensity decay. Higher k -> faster decay -> tighter
    spreads. Estimated online from the trade tape if `k` is None.
T_sec : float
    Length of the trading session (seconds). Time-to-close shrinks the
    risk term as we approach T.
order_size : float
    Size of each posted limit order (base-asset units).
quote_throttle_us : int
    Minimum interval between requoting on LOB events.
inventory_cap : float
    Stop placing on a side once inventory crosses this magnitude in that
    direction.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, List, Optional

import numpy as np

from ..orderbook import Side
from ..strategy import Strategy, Action


class AvellanedaStoikov2008(Strategy):
    name = "AS-2008"

    def __init__(self,
                 gamma: float = 0.1,
                 sigma: Optional[float] = None,
                 k: Optional[float] = None,
                 A: Optional[float] = None,
                 T_sec: float = 3600.0,
                 order_size: float = 1.0,
                 quote_throttle_us: int = 250_000,
                 inventory_cap: float = 10.0,
                 vol_halflife_sec: float = 60.0,
                 k_window_sec: float = 60.0,
                 tick_size: float = 1e-7,
                 ) -> None:
        self.gamma = gamma
        self.sigma_param = sigma
        self.k_param = k
        self.A_param = A
        self.T_sec = T_sec
        self.order_size = order_size
        self.quote_throttle_us = quote_throttle_us
        self.inventory_cap = inventory_cap
        self.tick_size = tick_size

        self._t0_us: Optional[int] = None
        self._last_quote_us: int = 0
        self._last_mid: Optional[float] = None
        self._last_mid_ts: Optional[int] = None

        # online sigma (EWMA of squared per-second mid returns)
        alpha = 1.0 - np.exp(-1.0 / vol_halflife_sec)
        self._vol_alpha = alpha
        self._var_per_sec: Optional[float] = None

        # online k: count trades in a sliding window, fit lambda(delta)
        self._k_window_us = int(k_window_sec * 1e6)
        self._trade_log: Deque[tuple[int, float, float]] = deque()  # (ts, delta_from_mid, side)

        self._open_oids: list[int] = []

    # -- helpers ----------------------------------------------------------
    def _estimate_sigma(self) -> float:
        if self.sigma_param is not None:
            return self.sigma_param
        if self._var_per_sec is None or self._var_per_sec <= 0:
            return 1e-6
        return float(np.sqrt(self._var_per_sec))

    def _estimate_k(self) -> float:
        if self.k_param is not None:
            return self.k_param
        # Fit lambda(delta) ≈ A * exp(-k * delta) using bucketed counts.
        # Robust default: take the median |delta| in the window and use
        # 1/median as a proxy for k. (Stoikov original uses an exponential
        # fit; this is a stable approximation when data is sparse.)
        if len(self._trade_log) < 5:
            return 50.0
        deltas = np.array([abs(d) for _, d, _ in self._trade_log])
        deltas = deltas[deltas > 0]
        if deltas.size == 0:
            return 50.0
        med = float(np.median(deltas))
        return max(1.0 / med, 1e-3)

    def _update_vol(self, mid: float, ts_us: int) -> None:
        if self._last_mid is None:
            self._last_mid = mid
            self._last_mid_ts = ts_us
            return
        dt = max((ts_us - self._last_mid_ts) / 1e6, 1e-6)
        # log return per sqrt(sec)
        if self._last_mid > 0:
            r = np.log(mid / self._last_mid) / np.sqrt(dt)
            r2 = r * r * mid * mid   # convert to price-units variance
            if self._var_per_sec is None:
                self._var_per_sec = r2
            else:
                a = self._vol_alpha
                self._var_per_sec = (1 - a) * self._var_per_sec + a * r2
        self._last_mid = mid
        self._last_mid_ts = ts_us

    def _update_k(self, trade, mid: float) -> None:
        # delta = how far the trade was from mid when it printed
        delta = trade.price - mid
        self._trade_log.append((trade.ts_us, delta, trade.side))
        cutoff = trade.ts_us - self._k_window_us
        while self._trade_log and self._trade_log[0][0] < cutoff:
            self._trade_log.popleft()

    def _round_to_tick(self, price: float, side: Side) -> float:
        if self.tick_size <= 0:
            return price
        n = price / self.tick_size
        if side is Side.BID:
            return np.floor(n) * self.tick_size
        return np.ceil(n) * self.tick_size

    def _reference_price(self, lob) -> float:
        return lob.mid

    # -- core quoting -----------------------------------------------------
    def _compute_quotes(self, lob, inventory: float, ts_us: int):
        if self._t0_us is None:
            self._t0_us = ts_us
        s = self._reference_price(lob)
        sigma = self._estimate_sigma()
        k = self._estimate_k()
        elapsed_sec = (ts_us - self._t0_us) / 1e6
        # cycle T: we treat T as a rolling horizon so the model does not
        # collapse near the session end. (T - t) is clamped.
        T_minus_t = max(self.T_sec - (elapsed_sec % self.T_sec), 1.0)

        risk = self.gamma * sigma * sigma * T_minus_t
        # q is normalised to fractional inventory in [-1, 1] so that gamma
        # is dimensionless and asset-agnostic. This is a calibration choice
        # documented in docs/strategy.md — the spread formula is unchanged.
        q_norm = inventory / max(self.inventory_cap, 1e-9)
        r = s - q_norm * risk

        delta = 0.5 * risk + (1.0 / self.gamma) * np.log(1.0 + self.gamma / max(k, 1e-9))
        bid = r - delta
        ask = r + delta

        bid = self._round_to_tick(bid, Side.BID)
        ask = self._round_to_tick(ask, Side.ASK)
        return bid, ask, s, sigma, k

    def on_lob(self, lob, engine, inventory: float, ts_us: int) -> List[Action]:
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

    def on_trade(self, trade, lob, engine, inventory: float,
                 ts_us: int) -> List[Action]:
        self._update_k(trade, lob.mid)
        return []
