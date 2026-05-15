
from __future__ import annotations

from pathlib import Path
from typing import Iterator, List, Optional

import numpy as np
import pandas as pd

from mm_backtester.types import (
    AnonTrade,
    MdUpdate,
    OrderbookSnapshot,
    SIDE_ASK,
    SIDE_BID,
)

def _aggressor_to_side(side: str) -> str:
    s = side.lower()
    if s == "buy":
        return SIDE_ASK
    if s == "sell":
        return SIDE_BID
    raise ValueError(f"Unknown trade side: {side!r}")

def _iter_csv_chunks(
    path: str | Path,
    chunksize: int,
    ts_column: str,
    ts_start: Optional[int],
    ts_end: Optional[int],
) -> Iterator[pd.DataFrame]:
    for chunk in pd.read_csv(path, chunksize=chunksize):
        ts = chunk[ts_column].values
        if ts_start is not None:
            chunk = chunk[ts >= ts_start]
            if chunk.empty:
                continue
            ts = chunk[ts_column].values
        if ts_end is not None and ts[0] > ts_end:
            break
        if ts_end is not None:
            chunk = chunk[ts <= ts_end]
            if chunk.empty:
                continue
        yield chunk

def load_orderbook(
    path: str | Path,
    *,
    n_levels: int = 10,
    ts_start: Optional[int] = None,
    ts_end: Optional[int] = None,
    chunksize: int = 100_000,
    md_latency_us: int = 0,
) -> List[OrderbookSnapshot]:
    snapshots: List[OrderbookSnapshot] = []
    ask_p_cols = [f"asks[{i}].price" for i in range(n_levels)]
    ask_q_cols = [f"asks[{i}].amount" for i in range(n_levels)]
    bid_p_cols = [f"bids[{i}].price" for i in range(n_levels)]
    bid_q_cols = [f"bids[{i}].amount" for i in range(n_levels)]

    for chunk in _iter_csv_chunks(path, chunksize, "local_timestamp", ts_start, ts_end):
        ts_arr = chunk["local_timestamp"].to_numpy(dtype=np.int64)
        ask_p = chunk[ask_p_cols].to_numpy(dtype=np.float64)
        ask_q = chunk[ask_q_cols].to_numpy(dtype=np.float64)
        bid_p = chunk[bid_p_cols].to_numpy(dtype=np.float64)
        bid_q = chunk[bid_q_cols].to_numpy(dtype=np.float64)

        for i in range(len(ts_arr)):
            ts = int(ts_arr[i])
            asks = list(zip(ask_p[i].tolist(), ask_q[i].tolist()))
            bids = list(zip(bid_p[i].tolist(), bid_q[i].tolist()))
            snapshots.append(
                OrderbookSnapshot(
                    exchange_ts=ts,
                    receive_ts=ts + md_latency_us,
                    asks=asks,
                    bids=bids,
                )
            )
    return snapshots

def load_trades(
    path: str | Path,
    *,
    ts_start: Optional[int] = None,
    ts_end: Optional[int] = None,
    chunksize: int = 500_000,
    md_latency_us: int = 0,
) -> List[AnonTrade]:
    trades: List[AnonTrade] = []
    for chunk in _iter_csv_chunks(path, chunksize, "local_timestamp", ts_start, ts_end):
        ts_arr = chunk["local_timestamp"].to_numpy(dtype=np.int64)
        side_arr = chunk["side"].to_numpy()
        price_arr = chunk["price"].to_numpy(dtype=np.float64)
        amt_arr = chunk["amount"].to_numpy(dtype=np.float64)

        for i in range(len(ts_arr)):
            ts = int(ts_arr[i])
            trades.append(
                AnonTrade(
                    exchange_ts=ts,
                    receive_ts=ts + md_latency_us,
                    side=_aggressor_to_side(str(side_arr[i])),
                    size=float(amt_arr[i]),
                    price=float(price_arr[i]),
                )
            )
    return trades

def merge_to_md(
    orderbooks: List[OrderbookSnapshot],
    trades: List[AnonTrade],
) -> List[MdUpdate]:
    by_ts: dict[int, MdUpdate] = {}
    for ob in orderbooks:
        by_ts[ob.exchange_ts] = MdUpdate(
            exchange_ts=ob.exchange_ts,
            receive_ts=ob.receive_ts,
            orderbook=ob,
        )
    for tr in trades:
        upd = by_ts.get(tr.exchange_ts)
        if upd is None:
            by_ts[tr.exchange_ts] = MdUpdate(
                exchange_ts=tr.exchange_ts,
                receive_ts=tr.receive_ts,
                trade=tr,
            )
        else:
            upd.trade = tr
            upd.receive_ts = max(upd.receive_ts, tr.receive_ts)

    return [by_ts[ts] for ts in sorted(by_ts)]

def load_md(
    lob_path: str | Path,
    trades_path: str | Path,
    *,
    n_levels: int = 10,
    duration_seconds: Optional[float] = None,
    ts_start: Optional[int] = None,
    md_latency_us: int = 0,
) -> List[MdUpdate]:
    if ts_start is None:
        first = pd.read_csv(lob_path, usecols=["local_timestamp"], nrows=1)
        ts_start = int(first["local_timestamp"].iloc[0])

    ts_end: Optional[int] = None
    if duration_seconds is not None:
        ts_end = ts_start + int(duration_seconds * 1_000_000)

    obs = load_orderbook(
        lob_path,
        n_levels=n_levels,
        ts_start=ts_start,
        ts_end=ts_end,
        md_latency_us=md_latency_us,
    )
    trs = load_trades(
        trades_path,
        ts_start=ts_start,
        ts_end=ts_end,
        md_latency_us=md_latency_us,
    )
    return merge_to_md(obs, trs)
