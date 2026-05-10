"""Backtest engine: drives the merged event stream, dispatches to the
strategy, executes its actions, runs the matching engine, and records
state for metrics.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional
import numpy as np

from .data import (merged_event_stream, resampled_event_stream,
                   LOB, TRADE, LOBEvent, TradeEvent)
from .orderbook import LOBState, MatchingEngine, OwnOrder, Side, Fill
from .strategy import Strategy, Action


@dataclass
class BacktestConfig:
    lob_path: str
    trades_path: str
    levels: int = 5
    start_us: Optional[int] = None
    end_us: Optional[int] = None
    queue_model: str = "strict"          # 'strict' | 'optimistic'
    record_every_us: int = 1_000_000     # snapshot the equity curve at this cadence
    log_every_events: int = 200_000
    bar_us: Optional[int] = None         # if set, resample to this bar width
    cross_protect: bool = True           # drop placements that would self-execute
    fee_bps: float = 0.0                 # per-fill cost in bps (negative = maker rebate)


@dataclass
class BacktestResult:
    fills: List[Fill]
    times_us: np.ndarray
    mid: np.ndarray
    microprice: np.ndarray
    inventory: np.ndarray
    cash: np.ndarray
    equity: np.ndarray         # cash + inventory * mid
    turnover: np.ndarray       # cumulative |notional|

    @property
    def pnl(self) -> np.ndarray:
        return self.equity - self.equity[0] if len(self.equity) else np.empty(0)


class BacktestEngine:
    def __init__(self, config: BacktestConfig, strategy: Strategy) -> None:
        self.cfg = config
        self.strategy = strategy
        self.lob = LOBState()
        self.match = MatchingEngine(queue_model=config.queue_model)
        self.cash: float = 0.0
        self.inventory: float = 0.0
        self.turnover: float = 0.0
        self._records: list[tuple[int, float, float, float, float, float]] = []
        self._next_record_us: int = 0

    # -- action execution -------------------------------------------------
    def _apply_actions(self, actions: List[Action], ts_us: int) -> None:
        for a in actions:
            if a.kind == "cancel_all":
                self.match.cancel_all()
            elif a.kind == "cancel_side":
                self.match.cancel_side(a.side)
            elif a.kind == "cancel":
                self.match.cancel(a.oid)
            elif a.kind == "place":
                if a.qty is None or a.qty <= 0 or a.price is None:
                    continue
                if self.cfg.cross_protect:
                    if a.side is Side.BID and a.price >= self.lob.best_ask:
                        continue
                    if a.side is Side.ASK and a.price <= self.lob.best_bid:
                        continue
                order = OwnOrder(side=a.side, price=float(a.price),
                                 qty=float(a.qty), placed_ts=ts_us)
                self.match.place(order, self.lob)
            else:
                raise ValueError(f"unknown action: {a.kind}")

    def _ingest_fills(self, fills: List[Fill]) -> None:
        for f in fills:
            sign = +1 if f.side is Side.BID else -1
            notional = f.price * f.qty
            self.cash -= sign * notional
            self.cash -= self.cfg.fee_bps * 1e-4 * notional
            self.inventory += sign * f.qty
            self.turnover += notional
            self.strategy.on_fill(f, self.lob, self.inventory)

    def _maybe_record(self, ts_us: int) -> None:
        if ts_us < self._next_record_us:
            return
        if self.lob.bid_px.size == 0:
            return
        mid = self.lob.mid
        mp = self.lob.microprice
        equity = self.cash + self.inventory * mid
        self._records.append((ts_us, mid, mp, self.inventory, self.cash,
                              equity))
        self._next_record_us = ts_us + self.cfg.record_every_us

    # -- main loop --------------------------------------------------------
    def run(self) -> BacktestResult:
        c = self.cfg
        nev = 0
        if c.bar_us:
            stream = resampled_event_stream(
                c.lob_path, c.trades_path, levels=c.levels,
                bar_us=c.bar_us, start_us=c.start_us, end_us=c.end_us,
            )
        else:
            stream = merged_event_stream(
                c.lob_path, c.trades_path, levels=c.levels,
                start_us=c.start_us, end_us=c.end_us,
            )
        for ts_us, kind, payload in stream:
            if self._next_record_us == 0:
                self._next_record_us = ts_us

            if kind == LOB:
                self.lob.update(payload)
                # match against the new top-of-book (e.g. our level just got swept)
                fills = self.match.on_snapshot(self.lob)
                if fills:
                    self._ingest_fills(fills)
                actions = self.strategy.on_lob(self.lob, self.match,
                                               self.inventory, ts_us)
                self._apply_actions(actions, ts_us)
            else:  # TRADE
                fills = self.match.on_trade(payload, self.lob)
                if fills:
                    self._ingest_fills(fills)
                actions = self.strategy.on_trade(payload, self.lob,
                                                 self.match, self.inventory,
                                                 ts_us)
                self._apply_actions(actions, ts_us)

            self._maybe_record(ts_us)
            nev += 1
            if c.log_every_events and nev % c.log_every_events == 0:
                print(f"[engine] {nev:>10,} events processed @ ts={ts_us} "
                      f"inv={self.inventory:+.2f} eq={self.cash + self.inventory*self.lob.mid:+.4f} "
                      f"open_orders={len(self.match.active_orders())}")

        # final snapshot
        if self.lob.bid_px.size:
            mid = self.lob.mid
            mp = self.lob.microprice
            equity = self.cash + self.inventory * mid
            self._records.append((self.lob.ts_us, mid, mp, self.inventory,
                                  self.cash, equity))

        rec = np.array(self._records, dtype=float)
        if rec.size == 0:
            empty = np.empty(0)
            return BacktestResult(self.match.fills, empty, empty, empty,
                                  empty, empty, empty, empty)
        # turnover series
        # we recompute turnover at record times by linear interpolation of
        # cumulative fill notionals.
        if self.match.fills:
            ftimes = np.array([f.ts_us for f in self.match.fills], dtype=float)
            fnot = np.cumsum([f.price * f.qty for f in self.match.fills])
            t_turnover = np.interp(rec[:, 0], ftimes, fnot, left=0.0)
        else:
            t_turnover = np.zeros(len(rec))

        return BacktestResult(
            fills=self.match.fills,
            times_us=rec[:, 0].astype(np.int64),
            mid=rec[:, 1],
            microprice=rec[:, 2],
            inventory=rec[:, 3],
            cash=rec[:, 4],
            equity=rec[:, 5],
            turnover=t_turnover,
        )
