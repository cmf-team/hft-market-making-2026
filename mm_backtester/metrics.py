
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

import numpy as np
import pandas as pd

from mm_backtester.types import MdUpdate, OwnTrade, SIDE_BID

@dataclass
class PerformanceSummary:

    final_pnl: float
    sharpe_per_event: float
    max_drawdown: float
    n_trades: int
    turnover: float
    final_inventory: float
    mean_abs_inventory: float
    bid_fill_count: int
    ask_fill_count: int

def compute_pnl(
    updates: Iterable[object],
    *,
    fee_bps: float = 0.0,
) -> pd.DataFrame:
    fee_rate = fee_bps / 1e4

    records: List[tuple] = []
    base = 0.0
    quote = 0.0
    best_bid = -np.inf
    best_ask = np.inf
    mid = float("nan")

    for upd in updates:
        if isinstance(upd, MdUpdate):
            if upd.orderbook is not None:
                best_bid = upd.orderbook.best_bid
                best_ask = upd.orderbook.best_ask
                mid = 0.5 * (best_bid + best_ask)
            ts = upd.receive_ts
        elif isinstance(upd, OwnTrade):
            notional = upd.price * upd.size
            if upd.side == SIDE_BID:
                base += upd.size
                quote -= notional
            else:
                base -= upd.size
                quote += notional
            quote -= fee_rate * notional
            ts = upd.receive_ts
        else:
            continue

        equity = base * mid + quote
        records.append((ts, base, quote, mid, equity))

    df = pd.DataFrame(records, columns=["receive_ts", "base", "quote", "mid", "equity"])
    return df

def _max_drawdown(equity: np.ndarray) -> float:
    if len(equity) == 0:
        return 0.0
    running_max = np.maximum.accumulate(equity)
    dd = equity - running_max
    return float(dd.min())

def compute_metrics(
    pnl_df: pd.DataFrame,
    trades: List[OwnTrade],
) -> PerformanceSummary:
    equity = pnl_df["equity"].to_numpy()
    if len(equity) > 1:
        rets = np.diff(equity)
        std = rets.std(ddof=0)
        sharpe = float(rets.mean() / std) if std > 0 else 0.0
    else:
        sharpe = 0.0

    turnover = float(sum(t.price * t.size for t in trades))
    bid_fills = sum(1 for t in trades if t.side == SIDE_BID)
    ask_fills = len(trades) - bid_fills
    inv_series = pnl_df["base"].to_numpy()
    mean_abs_inv = float(np.mean(np.abs(inv_series))) if len(inv_series) else 0.0

    return PerformanceSummary(
        final_pnl=float(equity[-1]) if len(equity) else 0.0,
        sharpe_per_event=sharpe,
        max_drawdown=_max_drawdown(equity),
        n_trades=len(trades),
        turnover=turnover,
        final_inventory=float(inv_series[-1]) if len(inv_series) else 0.0,
        mean_abs_inventory=mean_abs_inv,
        bid_fill_count=bid_fills,
        ask_fill_count=ask_fills,
    )
