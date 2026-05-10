"""Streaming data loader for LOB snapshots and trades.

Both files are chunked through pandas; the loader yields a single
time-ordered iterator of events `(ts_us, kind, payload)` where kind is
'lob' or 'trade'. This avoids loading the full multi-GB files into RAM.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional, Tuple
import numpy as np
import pandas as pd


LOB = "lob"
TRADE = "trade"


@dataclass
class LOBEvent:
    ts_us: int
    bid_px: np.ndarray   # shape (L,), descending
    bid_sz: np.ndarray
    ask_px: np.ndarray   # shape (L,), ascending
    ask_sz: np.ndarray


@dataclass
class TradeEvent:
    ts_us: int
    side: str            # 'buy' or 'sell' (aggressor)
    price: float
    amount: float


def _lob_columns(levels: int) -> list[str]:
    cols = ["local_timestamp"]
    for i in range(levels):
        cols += [f"asks[{i}].price", f"asks[{i}].amount",
                 f"bids[{i}].price", f"bids[{i}].amount"]
    return cols


def iter_lob(path: str, levels: int = 5, chunksize: int = 100_000,
             start_us: Optional[int] = None,
             end_us: Optional[int] = None) -> Iterator[LOBEvent]:
    """Yield LOBEvent rows from a Tardis-style snapshot file."""
    cols = _lob_columns(levels)
    for chunk in pd.read_csv(path, usecols=cols, chunksize=chunksize):
        if start_us is not None:
            chunk = chunk[chunk["local_timestamp"] >= start_us]
        if end_us is not None:
            chunk = chunk[chunk["local_timestamp"] <= end_us]
            if len(chunk) == 0 and chunk["local_timestamp"].max() > end_us:
                break
        if len(chunk) == 0:
            continue
        ts = chunk["local_timestamp"].to_numpy()
        ask_px = np.column_stack([chunk[f"asks[{i}].price"].to_numpy()
                                  for i in range(levels)])
        ask_sz = np.column_stack([chunk[f"asks[{i}].amount"].to_numpy()
                                  for i in range(levels)])
        bid_px = np.column_stack([chunk[f"bids[{i}].price"].to_numpy()
                                  for i in range(levels)])
        bid_sz = np.column_stack([chunk[f"bids[{i}].amount"].to_numpy()
                                  for i in range(levels)])
        for i in range(len(chunk)):
            yield LOBEvent(int(ts[i]), bid_px[i], bid_sz[i],
                           ask_px[i], ask_sz[i])
        if end_us is not None and ts[-1] > end_us:
            break


def iter_trades(path: str, chunksize: int = 500_000,
                start_us: Optional[int] = None,
                end_us: Optional[int] = None) -> Iterator[TradeEvent]:
    cols = ["local_timestamp", "side", "price", "amount"]
    for chunk in pd.read_csv(path, usecols=cols, chunksize=chunksize):
        if start_us is not None:
            chunk = chunk[chunk["local_timestamp"] >= start_us]
        if end_us is not None:
            chunk = chunk[chunk["local_timestamp"] <= end_us]
            if len(chunk) == 0 and chunk["local_timestamp"].max() > end_us:
                break
        if len(chunk) == 0:
            continue
        ts = chunk["local_timestamp"].to_numpy()
        side = chunk["side"].to_numpy()
        price = chunk["price"].to_numpy()
        amount = chunk["amount"].to_numpy()
        for i in range(len(chunk)):
            yield TradeEvent(int(ts[i]), str(side[i]),
                             float(price[i]), float(amount[i]))
        if end_us is not None and ts[-1] > end_us:
            break


def merged_event_stream(lob_path: str, trades_path: str, levels: int = 5,
                        start_us: Optional[int] = None,
                        end_us: Optional[int] = None,
                        ) -> Iterator[Tuple[int, str, object]]:
    """Time-ordered merge of LOB + trade events.

    Tie-break: LOB before trade at the same timestamp (book updates before
    trade is matched against it).
    """
    lob_iter = iter_lob(lob_path, levels=levels, start_us=start_us, end_us=end_us)
    tr_iter = iter_trades(trades_path, start_us=start_us, end_us=end_us)
    lob_next = next(lob_iter, None)
    tr_next = next(tr_iter, None)
    while lob_next is not None or tr_next is not None:
        if lob_next is None:
            yield tr_next.ts_us, TRADE, tr_next
            tr_next = next(tr_iter, None)
        elif tr_next is None:
            yield lob_next.ts_us, LOB, lob_next
            lob_next = next(lob_iter, None)
        elif lob_next.ts_us <= tr_next.ts_us:
            yield lob_next.ts_us, LOB, lob_next
            lob_next = next(lob_iter, None)
        else:
            yield tr_next.ts_us, TRADE, tr_next
            tr_next = next(tr_iter, None)


def resampled_event_stream(lob_path: str, trades_path: str, levels: int = 5,
                           bar_us: int = 100_000,
                           start_us: Optional[int] = None,
                           end_us: Optional[int] = None,
                           ) -> Iterator[Tuple[int, str, object]]:
    """Resample raw events into fixed-width bars.

    For each ``bar_us``-microsecond window we emit:

      * One ``LOB`` event with the **last** snapshot received in the window
        (forward-filled if no snapshot arrived in this bar).
      * Up to two synthetic ``TRADE`` events (one per side) carrying the
        sum of trade volumes in the bar at the volume-weighted average
        price.

    The bar timestamp is the bar end (``bar_start + bar_us - 1``). This
    matches the methodology in the reference paper (100 ms resampling)
    and removes sub-bar adverse selection.
    """
    last_lob: Optional[LOBEvent] = None
    bar_start: Optional[int] = None
    sums = {"buy": [0.0, 0.0], "sell": [0.0, 0.0]}   # side -> [vol, notional]

    def _flush(end_ts: int):
        nonlocal sums
        if last_lob is None:
            sums = {"buy": [0.0, 0.0], "sell": [0.0, 0.0]}
            return
        # forward-fill the LOB at the bar boundary
        snap = LOBEvent(end_ts, last_lob.bid_px, last_lob.bid_sz,
                        last_lob.ask_px, last_lob.ask_sz)
        yield end_ts, LOB, snap
        for side in ("buy", "sell"):
            vol, notional = sums[side]
            if vol > 0:
                vwap = notional / vol
                yield end_ts, TRADE, TradeEvent(end_ts, side, vwap, vol)
        sums = {"buy": [0.0, 0.0], "sell": [0.0, 0.0]}

    base = merged_event_stream(lob_path, trades_path, levels=levels,
                               start_us=start_us, end_us=end_us)
    for ts_us, kind, payload in base:
        if bar_start is None:
            bar_start = (ts_us // bar_us) * bar_us
        # advance bars until the current event falls inside the active bar
        while ts_us >= bar_start + bar_us:
            yield from _flush(bar_start + bar_us - 1)
            bar_start += bar_us
        if kind == LOB:
            last_lob = payload
        else:  # TRADE
            if payload.side in sums:
                sums[payload.side][0] += payload.amount
                sums[payload.side][1] += payload.amount * payload.price
    if bar_start is not None:
        yield from _flush(bar_start + bar_us - 1)
