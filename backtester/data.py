"""Market data loading and a merged event stream.

The market data we work with comes in two CSVs:
  - lob.csv:    snapshots of the limit order book (top 25 levels per side)
  - trades.csv: tape of public trades (side, price, amount)

Both files are sorted by `local_timestamp` (microseconds since epoch).

For the simulation we need a single chronologically-ordered stream of events.
Snapshot events update the simulated view of the book; trade events drive
matching against our resting orders.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional

import numpy as np
import pandas as pd


# How many levels per side the lob.csv contains.
LOB_DEPTH = 25


# Event "kinds" used by the engine. We use bare ints rather than an Enum to
# keep the inner loop tight — comparing ints is meaningfully faster than
# comparing enum members in CPython.
EV_SNAPSHOT = 0
EV_TRADE = 1


def _lob_columns(depth: int = LOB_DEPTH) -> list[str]:
    cols: list[str] = ["local_timestamp"]
    for i in range(depth):
        cols.append(f"asks[{i}].price")
        cols.append(f"asks[{i}].amount")
        cols.append(f"bids[{i}].price")
        cols.append(f"bids[{i}].amount")
    return cols


def load_lob(
    path: str,
    depth: int = LOB_DEPTH,
    nrows: Optional[int] = None,
) -> pd.DataFrame:
    """Load LOB snapshots.

    Returned frame has columns: local_timestamp, ask_p[0..depth), ask_q[0..depth),
    bid_p[0..depth), bid_q[0..depth) with float dtypes. The leading unnamed
    index column from the CSV is dropped.
    """
    usecols = _lob_columns(depth)
    df = pd.read_csv(path, usecols=usecols, nrows=nrows)
    # Build all columns at once to avoid pandas frame fragmentation.
    cols: dict[str, np.ndarray] = {
        "local_timestamp": df["local_timestamp"].to_numpy(dtype=np.int64),
    }
    for i in range(depth):
        cols[f"ask_p{i}"] = df[f"asks[{i}].price"].to_numpy(dtype=np.float64)
        cols[f"ask_q{i}"] = df[f"asks[{i}].amount"].to_numpy(dtype=np.float64)
        cols[f"bid_p{i}"] = df[f"bids[{i}].price"].to_numpy(dtype=np.float64)
        cols[f"bid_q{i}"] = df[f"bids[{i}].amount"].to_numpy(dtype=np.float64)
    return pd.DataFrame(cols)


def load_trades(path: str, nrows: Optional[int] = None) -> pd.DataFrame:
    """Load the public trade tape.

    Side is encoded as int8: +1 = buy (aggressor lifted ask), -1 = sell
    (aggressor hit bid).
    """
    df = pd.read_csv(
        path,
        usecols=["local_timestamp", "side", "price", "amount"],
        nrows=nrows,
    )
    df["local_timestamp"] = df["local_timestamp"].astype(np.int64)
    df["price"] = df["price"].astype(np.float64)
    df["amount"] = df["amount"].astype(np.float64)
    side = np.where(df["side"].values == "buy", np.int8(1), np.int8(-1))
    df["side"] = side
    return df[["local_timestamp", "side", "price", "amount"]]


@dataclass
class Event:
    """A single event in the merged stream.

    For SNAPSHOT events `idx` is the row index into the LOB frame.
    For TRADE events `idx` is the row index into the trades frame.
    """
    ts: int
    kind: int
    idx: int


class EventStream:
    """Chronologically merged stream of LOB snapshots and trades.

    The merge is done once up-front using numpy. We avoid materialising Event
    objects for the whole stream — instead we yield them lazily.

    Tie-breaking: when an LOB snapshot and a trade share the exact same
    timestamp, the trade is processed FIRST. Rationale: in real exchange
    feeds the trade message reflects state that existed *before* the resting
    order was consumed, and the snapshot reflects state *after*. Matching
    against the pre-trade book is the realistic ordering for a maker.
    """

    def __init__(self, lob: pd.DataFrame, trades: pd.DataFrame) -> None:
        self.lob = lob
        self.trades = trades

        lob_ts = lob["local_timestamp"].to_numpy()
        tr_ts = trades["local_timestamp"].to_numpy()

        # Build a merge plan: for each output position, which source and which
        # row index to take. Trade-first tie-breaking: trades get key (ts, 0),
        # snapshots get key (ts, 1), then we stable-sort.
        n_lob = len(lob_ts)
        n_tr = len(tr_ts)

        all_ts = np.concatenate([tr_ts, lob_ts])
        all_kind = np.concatenate(
            [np.full(n_tr, EV_TRADE, dtype=np.int8),
             np.full(n_lob, EV_SNAPSHOT, dtype=np.int8)]
        )
        all_idx = np.concatenate(
            [np.arange(n_tr, dtype=np.int64),
             np.arange(n_lob, dtype=np.int64)]
        )

        # lexsort: last key is primary. We want primary = ts, secondary = kind
        # (trades=1 before snapshots=0... but we already have TRADE=1, SNAP=0,
        # so we want kind DESC as secondary). Use -kind for that.
        order = np.lexsort((-all_kind, all_ts))
        self._ts = all_ts[order]
        self._kind = all_kind[order]
        self._idx = all_idx[order]

    def __len__(self) -> int:
        return len(self._ts)

    def __iter__(self) -> Iterator[Event]:
        ts = self._ts
        kind = self._kind
        idx = self._idx
        for i in range(len(ts)):
            yield Event(int(ts[i]), int(kind[i]), int(idx[i]))

    @property
    def timestamps(self) -> np.ndarray:
        return self._ts

    @property
    def kinds(self) -> np.ndarray:
        return self._kind

    @property
    def indices(self) -> np.ndarray:
        return self._idx
