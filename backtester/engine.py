"""Event-driven backtest engine.

Two operating modes:
  * `per_trade=True`  — strategy receives `on_trade` for each public trade.
                        Slower but full per-trade visibility.
  * `per_trade=False` — between two snapshots, all trades are matched in a
                        single vectorised batch and the strategy is *not*
                        notified per trade. AS-style strategies don't need
                        per-trade hooks (they react on snapshots), so this
                        is the default.

Latency is plumbed through the OrderManager: place_latency_us and
cancel_latency_us. The engine sweeps expired cancels at every event
boundary.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .book import OrderBook
from .data import EV_SNAPSHOT, EV_TRADE, EventStream, LOB_DEPTH
from .matching import match_trade, match_trade_batch
from .metrics import Metrics
from .orders import Order, OrderManager
from .strategy import Context, Strategy


@dataclass
class EngineConfig:
    # Matching modes.
    per_trade: bool = False             # if True, call on_trade per trade
    # Latency model (microseconds).
    place_latency_us: int = 0
    cancel_latency_us: int = 0
    # Equity sampling: mark every N snapshots.
    mark_every: int = 100
    # Limits / progress.
    max_events: int | None = None
    progress_every: int = 0
    # Final accounting flag (pure summary semantics — does not generate trades).
    flat_at_end: bool = True
    # Optional dict carried into reports.
    meta: dict = field(default_factory=dict)


class BacktestEngine:
    def __init__(
        self,
        lob: pd.DataFrame,
        trades: pd.DataFrame,
        strategy: Strategy,
        config: EngineConfig | None = None,
        depth: int = LOB_DEPTH,
    ) -> None:
        self.lob = lob
        self.trades = trades
        self.strategy = strategy
        self.config = config or EngineConfig()

        self.book = OrderBook(lob, depth)
        self.orders = OrderManager(
            place_latency_us=self.config.place_latency_us,
            cancel_latency_us=self.config.cancel_latency_us,
        )
        self.metrics = Metrics()
        self.stream = EventStream(lob, trades)

        # Cached numpy views for the inner loop.
        self._tr_side = trades["side"].to_numpy()
        self._tr_price = trades["price"].to_numpy()
        self._tr_amount = trades["amount"].to_numpy()
        self._tr_ts = trades["local_timestamp"].to_numpy()

    def run(self) -> dict:
        cfg = self.config
        ts_arr = self.stream.timestamps
        kind_arr = self.stream.kinds
        idx_arr = self.stream.indices

        n_events = len(ts_arr)
        if cfg.max_events is not None:
            n_events = min(n_events, cfg.max_events)

        ctx = Context(ts=0, book=self.book, orders=self.orders, metrics=self.metrics)
        self.strategy.on_start(ctx)

        on_fill_cb = self._make_fill_cb(ctx)

        t0 = time.time()
        last_print = t0

        if cfg.per_trade:
            self._run_per_trade(ctx, ts_arr, kind_arr, idx_arr, n_events, on_fill_cb, t0, last_print)
        else:
            self._run_batched(ctx, ts_arr, kind_arr, idx_arr, n_events, on_fill_cb, t0, last_print)

        # Final mark.
        if self.book.ready:
            final_mid = self.book.mid()
            self.metrics.mark(int(self.book.ts), final_mid)
        else:
            final_mid = 0.0

        self.strategy.on_finish(ctx)

        summary = self.metrics.summary(final_mid)
        summary["events_processed"] = n_events
        summary["wall_seconds"] = time.time() - t0
        summary["flat_at_end"] = cfg.flat_at_end
        summary["per_trade"] = cfg.per_trade
        summary["place_latency_us"] = cfg.place_latency_us
        summary["cancel_latency_us"] = cfg.cancel_latency_us
        return summary

    # ------------------------------------------------------------------
    # Per-trade loop (slower, full per-trade visibility)
    # ------------------------------------------------------------------
    def _run_per_trade(self, ctx, ts_arr, kind_arr, idx_arr, n, on_fill_cb, t0, last_print):
        cfg = self.config
        snapshots_since_mark = 0
        last_mid = 0.0

        for i in range(n):
            ts = int(ts_arr[i])
            kind = int(kind_arr[i])
            idx = int(idx_arr[i])
            ctx.ts = ts

            # Latency bookkeeping.
            self.orders.sweep_expired_cancels(ts)
            self.orders.promote_active(ts)

            if kind == EV_SNAPSHOT:
                self.book.set_snapshot(idx)
                last_mid = self.book.mid()
                self.strategy.on_snapshot(ctx)
                snapshots_since_mark += 1
                if snapshots_since_mark >= cfg.mark_every:
                    self.metrics.mark(ts, last_mid)
                    snapshots_since_mark = 0
            else:
                side = int(self._tr_side[idx])
                price = float(self._tr_price[idx])
                amount = float(self._tr_amount[idx])
                if self.book.ready:
                    match_trade(self.orders, side, price, amount, ts, on_fill=on_fill_cb)
                self.strategy.on_trade(ctx, side, price, amount)

            self._maybe_print_progress(i, n, t0, last_print, last_mid)

    # ------------------------------------------------------------------
    # Batched loop (default — fast path for snapshot-driven strategies)
    # ------------------------------------------------------------------
    def _run_batched(self, ctx, ts_arr, kind_arr, idx_arr, n, on_fill_cb, t0, last_print):
        """Walk the merged stream, batching consecutive trades into one numpy call.

        Strategy `on_trade` is *not* called in this mode. Strategy reacts on
        snapshots only — which is exactly what AS-style MMs do.
        """
        cfg = self.config
        snapshots_since_mark = 0
        last_mid = 0.0

        # We segment the stream by SNAPSHOT events. Between two snapshots
        # all consecutive TRADE events are run through match_trade_batch.
        i = 0
        while i < n:
            ts = int(ts_arr[i])
            kind = int(kind_arr[i])
            idx = int(idx_arr[i])

            if kind == EV_TRADE:
                # Collect a contiguous run of trades (until next snapshot).
                j = i
                while j < n and int(kind_arr[j]) == EV_TRADE:
                    j += 1
                # Slice trade arrays for this batch.
                trade_idx = idx_arr[i:j]
                if self.book.ready and trade_idx.size > 0:
                    # Sweep expired cancels at the start of the batch ts only —
                    # within a batch the strategy doesn't act, so cancels can
                    # at most expire mid-batch. Approximation: we re-sweep
                    # at every event boundary in the per_trade path; here we
                    # accept a minor error for speed.
                    batch_ts0 = int(ts_arr[i])
                    self.orders.sweep_expired_cancels(batch_ts0)
                    self.orders.promote_active(batch_ts0)

                    sides = self._tr_side[trade_idx]
                    prices = self._tr_price[trade_idx]
                    amounts = self._tr_amount[trade_idx]
                    timestamps = self._tr_ts[trade_idx]
                    match_trade_batch(
                        self.orders, sides, prices, amounts, timestamps,
                        on_fill=on_fill_cb,
                    )
                i = j
                continue

            # SNAPSHOT
            ctx.ts = ts
            self.orders.sweep_expired_cancels(ts)
            self.orders.promote_active(ts)
            self.book.set_snapshot(idx)
            last_mid = self.book.mid()
            self.strategy.on_snapshot(ctx)
            snapshots_since_mark += 1
            if snapshots_since_mark >= cfg.mark_every:
                self.metrics.mark(ts, last_mid)
                snapshots_since_mark = 0

            self._maybe_print_progress(i, n, t0, last_print, last_mid)
            i += 1

    # ------------------------------------------------------------------
    def _maybe_print_progress(self, i, n, t0, last_print, last_mid):
        if not self.config.progress_every or i == 0 or (i % self.config.progress_every) != 0:
            return
        now = time.time()
        if now - last_print > 1.0:
            rate = i / (now - t0) if now > t0 else 0.0
            print(
                f"[engine] {i}/{n} ({100.0*i/n:.1f}%), "
                f"{rate:.0f} ev/s, fills={self.metrics.fills_count}, "
                f"inv={self.metrics.inventory:.2f}, "
                f"equity={self.metrics.equity(last_mid):.6f}"
            )

    def _make_fill_cb(self, ctx: Context):
        metrics = self.metrics
        strategy = self.strategy

        def cb(order: Order, qty: float, price: float, ts: int) -> None:
            metrics.on_fill(order, qty, price, ts)
            strategy.on_fill(ctx, order, qty, price)

        return cb
