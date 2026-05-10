"""Avellaneda-Stoikov (2008) market-making strategy.

Reference: Avellaneda & Stoikov, "High-frequency trading in a limit order
book", Quantitative Finance 8(3), 2008.

Model
-----
Given mid `s`, inventory `q`, risk aversion `gamma`, instantaneous
volatility `sigma`, intensity decay `kappa` (called `k` in the paper),
and remaining time-to-horizon `tau = T - t`:

    reservation_price  r = s - q * gamma * sigma^2 * tau
    optimal_half_spread delta = 0.5 * gamma * sigma^2 * tau
                              + (1/gamma) * ln(1 + gamma / kappa)

    bid = r - delta
    ask = r + delta

Notes on time horizon
---------------------
The paper assumes a finite trading session with `tau -> 0` at the close,
which drives the inventory term to zero (the MM stops accumulating risk
near close). Crypto trades 24/7 — there's no natural close. We support
two policies via `horizon_mode`:
  * "session_daily" (default): tau resets every UTC day. Realistic
    interpretation: the MM rebalances / books PnL daily.
  * "fixed":        tau = horizon_us, constant for the whole run. Simpler;
                    used for stress-testing the unitless inventory term.

Inventory units
---------------
`q` is raw inventory (in base asset units). The product
`q * gamma * sigma^2 * tau` carries units of price, which is what we want
for a price shift. Pick `gamma` accordingly: for typical MM datasets
where inventory is in the thousands and sigma is order 1e-3 of mid, a
`gamma` around 1e-6 ... 1e-4 of inverse-(price * inventory) gives
sensible quote skews.

Implementation choices
----------------------
* Quotes are clamped to be *inside* the visible top-of-book +/- a few ticks
  buffer if they would otherwise cross the opposite best. This handles the
  case where AS computes a bid above the current best ask (would behave
  as a market order). Configurable via `cross_safe`.
* New quotes are placed only if the absolute price change vs. the resting
  quote exceeds `min_requote_ticks` * tick_size, to avoid churn.
* Tick size is configurable; if 0, no rounding is applied.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from backtester.orders import Order, Side
from backtester.strategy import Context, Strategy
from backtester.volatility import RollingVol


# Microseconds per UTC day, used for the "session_daily" horizon mode.
_USEC_PER_DAY = 86_400 * 1_000_000


@dataclass
class ASParams:
    gamma: float = 0.1                # risk aversion (inverse of utility units)
    kappa: float = 1.5                # intensity decay (1/price)
    order_qty: float = 1000.0         # qty per quote (base asset units)
    horizon_mode: str = "session_daily"  # "session_daily" or "fixed"
    horizon_us: float = float(_USEC_PER_DAY)  # used for both modes
    requote_min_dt_us: int = 200_000  # 200 ms — don't requote faster than this
    tick_size: float = 0.0            # 0 disables rounding
    min_requote_ticks: float = 1.0    # only requote if price moves >= this many ticks
    max_inventory: float = 1e9        # cap absolute inventory by skipping the side that would worsen it
    cross_safe: bool = True           # never quote at or beyond opposite best
    cross_safe_buffer_ticks: float = 1.0
    # Volatility estimator config.
    vol_sample_interval_us: int = 1_000_000
    vol_window: int = 1024
    vol_min_samples: int = 64
    # Floor for sigma when estimator hasn't warmed up — small but nonzero,
    # so we still place quotes during burn-in.
    sigma_floor: float = 1e-6


@dataclass
class ASTelemetry:
    """Lightweight log of strategy decisions, for analysis after the run."""
    ts: list[int] = field(default_factory=list)
    mid: list[float] = field(default_factory=list)
    sigma: list[float] = field(default_factory=list)
    tau: list[float] = field(default_factory=list)
    inventory: list[float] = field(default_factory=list)
    reservation: list[float] = field(default_factory=list)
    half_spread: list[float] = field(default_factory=list)
    bid: list[float] = field(default_factory=list)
    ask: list[float] = field(default_factory=list)


class AvellanedaStoikov(Strategy):
    def __init__(self, params: ASParams | None = None, log_telemetry: bool = True) -> None:
        self.p = params or ASParams()
        self.vol = RollingVol(
            sample_interval_us=self.p.vol_sample_interval_us,
            window=self.p.vol_window,
            min_samples=self.p.vol_min_samples,
        )
        self._buy_id: int | None = None
        self._sell_id: int | None = None
        self._buy_px: float = 0.0
        self._sell_px: float = 0.0
        self._last_quote_ts: int = 0
        self.log_telemetry = log_telemetry
        self.telemetry = ASTelemetry() if log_telemetry else None

    # ------------------------------------------------------------------
    # AS quote computation
    # ------------------------------------------------------------------
    def _tau(self, ts: int) -> float:
        if self.p.horizon_mode == "fixed":
            return self.p.horizon_us
        # session_daily: tau decays linearly within each UTC day, then resets.
        day_progress = ts % _USEC_PER_DAY
        tau = _USEC_PER_DAY - day_progress
        return float(max(tau, 1.0))

    def _round(self, px: float, side: Side) -> float:
        if self.p.tick_size <= 0:
            return px
        # Round bids DOWN, asks UP — never cross by accident due to rounding.
        if side == Side.BUY:
            return math.floor(px / self.p.tick_size) * self.p.tick_size
        return math.ceil(px / self.p.tick_size) * self.p.tick_size

    def compute_quotes(self, ts: int, mid: float, q: float) -> tuple[float, float, float, float]:
        """Return (bid_px, ask_px, reservation, half_spread).

        AS-2008 assumes the mid follows arithmetic Brownian motion with
        instantaneous price volatility sigma_price (units: price). Our
        estimator gives log-return stdev per sample step, so we convert:

            sigma_price ~= mid * sigma_logret_per_step
                          / sqrt(sample_interval_seconds)        (per-second)

        Then sigma_price^2 * tau_seconds is the variance of the price level
        over the remaining horizon, in price^2 units — which is exactly what
        the AS formula needs.
        """
        sigma_logret = max(self.vol.sigma_per_step(), self.p.sigma_floor)
        sample_seconds = self.p.vol_sample_interval_us / 1_000_000.0
        # Convert log-return-per-step stdev → price-level stdev per second.
        sigma_price_per_sec = mid * sigma_logret / math.sqrt(sample_seconds)
        tau_seconds = self._tau(ts) / 1_000_000.0
        sigma2_tau = (sigma_price_per_sec ** 2) * tau_seconds

        gamma = self.p.gamma
        kappa = self.p.kappa

        reservation = mid - q * gamma * sigma2_tau
        # Avoid log of non-positive: gamma/kappa is positive by config.
        half_spread = 0.5 * gamma * sigma2_tau + (1.0 / gamma) * math.log1p(gamma / kappa)

        bid = reservation - half_spread
        ask = reservation + half_spread
        return bid, ask, reservation, half_spread

    # ------------------------------------------------------------------
    # Strategy hooks
    # ------------------------------------------------------------------
    def on_snapshot(self, ctx: Context) -> None:
        book = ctx.book
        mid = book.mid()
        if mid <= 0:
            return
        self.vol.update(ctx.ts, mid)

        if ctx.ts - self._last_quote_ts < self.p.requote_min_dt_us:
            return

        inv = ctx.metrics.inventory
        bid, ask, reservation, half_spread = self.compute_quotes(ctx.ts, mid, inv)

        # Cross-safety: clamp to one buffer-tick inside the opposite best.
        if self.p.cross_safe:
            best_ask = book.best_ask()
            best_bid = book.best_bid()
            tick = self.p.tick_size if self.p.tick_size > 0 else (best_ask - best_bid) * 0.5
            tick = tick if tick > 0 else 1e-9
            buffer = self.p.cross_safe_buffer_ticks * tick
            if bid >= best_ask:
                bid = best_ask - buffer
            if ask <= best_bid:
                ask = best_bid + buffer
            # Also don't sit *at* the opposite best — that would be a taker.
            if bid > best_ask - buffer:
                bid = best_ask - buffer
            if ask < best_bid + buffer:
                ask = best_bid + buffer

        bid = self._round(bid, Side.BUY)
        ask = self._round(ask, Side.SELL)

        self._maybe_replace(ctx, Side.BUY, bid, inv)
        self._maybe_replace(ctx, Side.SELL, ask, inv)

        self._last_quote_ts = ctx.ts

        if self.telemetry is not None:
            t = self.telemetry
            t.ts.append(ctx.ts)
            t.mid.append(mid)
            t.sigma.append(self.vol.sigma_per_step())
            t.tau.append(self._tau(ctx.ts))
            t.inventory.append(inv)
            t.reservation.append(reservation)
            t.half_spread.append(half_spread)
            t.bid.append(bid)
            t.ask.append(ask)

    def _maybe_replace(self, ctx: Context, side: Side, price: float, inv: float) -> None:
        # Inventory cap: skip the side that would push us further from flat.
        if side == Side.BUY and inv >= self.p.max_inventory:
            self._cancel_side(ctx, side)
            return
        if side == Side.SELL and inv <= -self.p.max_inventory:
            self._cancel_side(ctx, side)
            return

        cur_id = self._buy_id if side == Side.BUY else self._sell_id
        cur_px = self._buy_px if side == Side.BUY else self._sell_px

        # Skip if existing quote is close enough.
        if cur_id is not None:
            existing = ctx.orders.get(cur_id)
            if existing is not None and existing.is_open:
                if self.p.tick_size > 0 and self.p.min_requote_ticks > 0:
                    threshold = self.p.tick_size * self.p.min_requote_ticks
                    if abs(price - cur_px) < threshold:
                        return
                else:
                    # No tick size → use a tiny relative threshold.
                    if abs(price - cur_px) / max(cur_px, 1e-12) < 1e-5:
                        return
                # Cancel before re-placing. With cancel-latency, the old quote
                # may still be hit during the in-flight window.
                ctx.orders.cancel(cur_id, ctx.ts)

        new = ctx.orders.place(side, price, self.p.order_qty, ctx.ts)
        if side == Side.BUY:
            self._buy_id = new.id
            self._buy_px = price
        else:
            self._sell_id = new.id
            self._sell_px = price

    def _cancel_side(self, ctx: Context, side: Side) -> None:
        cur_id = self._buy_id if side == Side.BUY else self._sell_id
        if cur_id is None:
            return
        existing = ctx.orders.get(cur_id)
        if existing is not None and existing.is_open:
            ctx.orders.cancel(cur_id, ctx.ts)
        if side == Side.BUY:
            self._buy_id = None
            self._buy_px = 0.0
        else:
            self._sell_id = None
            self._sell_px = 0.0

    def on_fill(self, ctx: Context, order: Order, qty: float, price: float) -> None:
        if order.id == self._buy_id and not order.is_open:
            self._buy_id = None
            self._buy_px = 0.0
        if order.id == self._sell_id and not order.is_open:
            self._sell_id = None
            self._sell_px = 0.0
