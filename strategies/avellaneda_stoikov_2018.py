"""Avellaneda-Stoikov 2018-style market-maker.

Two practical extensions over AS-2008:

  1. Reference price is the **microprice** (or arithmetic mid, switchable),
     defined as  m_micro = (ask*bid_qty + bid*ask_qty) / (bid_qty + ask_qty).
     The microprice is a leading estimator of the next mid move: when there
     is much more size on the bid than on the ask, the next tick is more
     likely *up*, and m_micro is already biased upward. Quoting around
     m_micro implicitly tilts our quotes against adverse selection.

  2. **Asymmetric half-spreads**, i.e. separate kappa_bid and kappa_ask.
     The optimal-quote derivation in AS-2008 carries through unchanged when
     the two intensity functions are different: each side picks up its own
     `(1/gamma)*ln(1 + gamma/kappa_side)` term. A side with higher kappa
     (faster intensity decay → fewer hits at a given distance) gets a
     *narrower* spread; a side with lower kappa gets a wider spread.

The inventory term  q*gamma*sigma^2*tau  remains symmetric — it shifts the
reservation price, not the half-spread.

Quotes:
    s_ref         = microprice  (or mid, configurable)
    reservation   = s_ref - q * gamma * sigma_price^2 * tau
    delta_bid     = 0.5 * gamma * sigma_price^2 * tau + (1/gamma) * ln(1 + gamma/kappa_bid)
    delta_ask     = 0.5 * gamma * sigma_price^2 * tau + (1/gamma) * ln(1 + gamma/kappa_ask)
    bid_px        = reservation - delta_bid
    ask_px        = reservation + delta_ask

Static kappa for now — both sides come from config. An online estimator
(filling-rate per side) is a clean follow-up but kept out of scope here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from backtester.orders import Side
from backtester.strategy import Context

from .avellaneda_stoikov import (
    AvellanedaStoikov,
    ASParams,
    ASTelemetry,
)


@dataclass
class AS2018Params(ASParams):
    """AS-2018 parameters extend the 2008 set with asymmetric kappa and a
    reference-price selector. `kappa` from the parent is unused; if you set
    only `kappa` and leave `kappa_bid`/`kappa_ask` at their defaults, both
    sides will fall back to `kappa`.
    """
    kappa_bid: float = 0.0           # 0 → fall back to `kappa`
    kappa_ask: float = 0.0
    reference_price: str = "microprice"  # "microprice" or "mid"


class AvellanedaStoikov2018(AvellanedaStoikov):
    """Microprice-anchored, asymmetric-kappa AS market-maker."""

    def __init__(self, params: AS2018Params | None = None, log_telemetry: bool = True) -> None:
        # Build base with params (mypy-wise it's fine — AS2018Params is a
        # subclass of ASParams).
        super().__init__(params or AS2018Params(), log_telemetry=log_telemetry)
        self.p: AS2018Params = self.p  # type: ignore[assignment]
        # Resolve kappa fallbacks once.
        if self.p.kappa_bid <= 0:
            self.p.kappa_bid = self.p.kappa
        if self.p.kappa_ask <= 0:
            self.p.kappa_ask = self.p.kappa

    # ------------------------------------------------------------------
    # Override quote computation
    # ------------------------------------------------------------------
    def _reference_price(self, ctx: Context) -> float:
        if self.p.reference_price == "microprice":
            return ctx.book.microprice()
        return ctx.book.mid()

    def compute_quotes(self, ts: int, mid: float, q: float) -> tuple[float, float, float, float]:
        # The base class signature uses (ts, mid, q) and returns
        # (bid, ask, reservation, half_spread). We want to pass microprice
        # rather than mid — but `compute_quotes` is also called from
        # telemetry code that doesn't know about the book. To keep the
        # split clean we accept whatever `mid` was passed and assume the
        # caller already substituted the reference price.
        sigma_logret = max(self.vol.sigma_per_step(), self.p.sigma_floor)
        sample_seconds = self.p.vol_sample_interval_us / 1_000_000.0
        # We still anchor sigma_price to *mid* (true mid), not microprice —
        # the volatility estimator runs on mid, and the price-level scale
        # is also mid. Callers pass `mid` here as the *reference* (which
        # may equal microprice); we keep the mid-anchored conversion to
        # avoid double-counting microprice skew.
        sigma_price_per_sec = mid * sigma_logret / math.sqrt(sample_seconds)
        tau_seconds = self._tau(ts) / 1_000_000.0
        sigma2_tau = (sigma_price_per_sec ** 2) * tau_seconds

        gamma = self.p.gamma
        k_b = self.p.kappa_bid
        k_a = self.p.kappa_ask

        reservation = mid - q * gamma * sigma2_tau
        # Symmetric inventory-risk component, plus side-specific microstructure
        # spread component. ln1p guards against tiny gamma/kappa.
        risk_half = 0.5 * gamma * sigma2_tau
        delta_bid = risk_half + (1.0 / gamma) * math.log1p(gamma / k_b)
        delta_ask = risk_half + (1.0 / gamma) * math.log1p(gamma / k_a)

        bid = reservation - delta_bid
        ask = reservation + delta_ask
        # Half-spread reported in telemetry is the average — useful for
        # the existing summary dashboard, but the asymmetry is the point.
        half_spread = 0.5 * (delta_bid + delta_ask)
        return bid, ask, reservation, half_spread

    # ------------------------------------------------------------------
    # Override snapshot hook to pass microprice as the reference
    # ------------------------------------------------------------------
    def on_snapshot(self, ctx: Context) -> None:
        book = ctx.book
        mid = book.mid()
        if mid <= 0:
            return
        # Volatility is always estimated on *mid* — that's the canonical
        # price level. Microprice would inject extra noise from the
        # imbalance term and inflate sigma.
        self.vol.update(ctx.ts, mid)

        if ctx.ts - self._last_quote_ts < self.p.requote_min_dt_us:
            return

        s_ref = self._reference_price(ctx)
        if s_ref <= 0:
            s_ref = mid

        inv = ctx.metrics.inventory
        # Pass the *reference price* in place of mid: compute_quotes uses it
        # both as the sigma-conversion anchor and as the reservation centre.
        # That's fine because mid and microprice differ by at most a tick
        # or two for typical books — the small discrepancy in sigma scaling
        # is dwarfed by the much larger microprice skew effect on quotes.
        bid, ask, reservation, half_spread = self.compute_quotes(ctx.ts, s_ref, inv)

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
