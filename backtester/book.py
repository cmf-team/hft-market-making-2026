"""Lightweight LOB view backed by snapshot data.

Pandas `.iat[]` is surprisingly expensive (~10us per call on Windows /
Python 3.13 — that's millions of microseconds across a 1M-snapshot run),
so on construction we copy the relevant columns into contiguous numpy
arrays and index those directly in the hot path.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd


class OrderBook:
    """Read-only view onto the most recent LOB snapshot.

    The engine calls `set_snapshot(idx)` to point the view at row `idx` of
    the LOB frame.
    """

    __slots__ = (
        "_depth", "_idx", "_ts",
        "_ts_arr",
        "_ask_p", "_ask_q", "_bid_p", "_bid_q",
    )

    def __init__(self, lob: pd.DataFrame, depth: int) -> None:
        self._depth = depth
        self._idx: int = -1
        self._ts: int = 0
        self._ts_arr = lob["local_timestamp"].to_numpy(dtype=np.int64)
        n = len(lob)
        self._ask_p = np.empty((n, depth), dtype=np.float64)
        self._ask_q = np.empty((n, depth), dtype=np.float64)
        self._bid_p = np.empty((n, depth), dtype=np.float64)
        self._bid_q = np.empty((n, depth), dtype=np.float64)
        for i in range(depth):
            self._ask_p[:, i] = lob[f"ask_p{i}"].to_numpy(dtype=np.float64)
            self._ask_q[:, i] = lob[f"ask_q{i}"].to_numpy(dtype=np.float64)
            self._bid_p[:, i] = lob[f"bid_p{i}"].to_numpy(dtype=np.float64)
            self._bid_q[:, i] = lob[f"bid_q{i}"].to_numpy(dtype=np.float64)

    def set_snapshot(self, idx: int) -> None:
        self._idx = idx
        self._ts = int(self._ts_arr[idx])

    @property
    def ready(self) -> bool:
        return self._idx >= 0

    @property
    def ts(self) -> int:
        return self._ts

    def best_ask(self) -> float:
        return float(self._ask_p[self._idx, 0])

    def best_ask_qty(self) -> float:
        return float(self._ask_q[self._idx, 0])

    def best_bid(self) -> float:
        return float(self._bid_p[self._idx, 0])

    def best_bid_qty(self) -> float:
        return float(self._bid_q[self._idx, 0])

    def mid(self) -> float:
        i = self._idx
        return 0.5 * (float(self._ask_p[i, 0]) + float(self._bid_p[i, 0]))

    def spread(self) -> float:
        i = self._idx
        return float(self._ask_p[i, 0]) - float(self._bid_p[i, 0])

    def microprice(self) -> float:
        """Volume-weighted mid using top-of-book sizes.

        microprice = (ask * bid_qty + bid * ask_qty) / (ask_qty + bid_qty)
        — heavier weight on the side with smaller liquidity, which is where
        the next move is more likely.
        """
        i = self._idx
        a = float(self._ask_p[i, 0])
        b = float(self._bid_p[i, 0])
        aq = float(self._ask_q[i, 0])
        bq = float(self._bid_q[i, 0])
        denom = aq + bq
        if denom <= 0:
            return 0.5 * (a + b)
        return (a * bq + b * aq) / denom

    def asks(self, n: Optional[int] = None) -> np.ndarray:
        n = n or self._depth
        out = np.empty((n, 2), dtype=np.float64)
        out[:, 0] = self._ask_p[self._idx, :n]
        out[:, 1] = self._ask_q[self._idx, :n]
        return out

    def bids(self, n: Optional[int] = None) -> np.ndarray:
        n = n or self._depth
        out = np.empty((n, 2), dtype=np.float64)
        out[:, 0] = self._bid_p[self._idx, :n]
        out[:, 1] = self._bid_q[self._idx, :n]
        return out
