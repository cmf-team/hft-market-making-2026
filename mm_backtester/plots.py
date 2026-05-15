
from __future__ import annotations

from typing import Iterable, List, Optional, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from mm_backtester.strategies.base import StrategyResult

def _to_seconds(ts_us: pd.Series, t0: int) -> pd.Series:
    return (ts_us - t0) / 1_000_000

def plot_equity(
    pnl_df: pd.DataFrame,
    *,
    label: str = "equity",
    ax: Optional[plt.Axes] = None,
    color: Optional[str] = None,
) -> plt.Axes:
    if ax is None:
        _, ax = plt.subplots(figsize=(10, 4))
    if pnl_df.empty:
        return ax
    t0 = int(pnl_df["receive_ts"].iloc[0])
    seconds = _to_seconds(pnl_df["receive_ts"], t0)
    ax.plot(seconds, pnl_df["equity"], label=label, color=color, linewidth=1)
    ax.set_xlabel("time, s")
    ax.set_ylabel("equity (quote)")
    ax.set_title("Equity curve")
    ax.grid(alpha=0.3)
    ax.legend()
    return ax

def plot_inventory(
    pnl_df: pd.DataFrame,
    *,
    label: str = "inventory",
    ax: Optional[plt.Axes] = None,
    color: Optional[str] = None,
) -> plt.Axes:
    if ax is None:
        _, ax = plt.subplots(figsize=(10, 3))
    if pnl_df.empty:
        return ax
    t0 = int(pnl_df["receive_ts"].iloc[0])
    seconds = _to_seconds(pnl_df["receive_ts"], t0)
    ax.plot(seconds, pnl_df["base"], label=label, color=color, linewidth=1)
    ax.axhline(0, color="black", linewidth=0.5)
    ax.set_xlabel("time, s")
    ax.set_ylabel("inventory (base)")
    ax.set_title("Inventory over time")
    ax.grid(alpha=0.3)
    ax.legend()
    return ax

def plot_quotes(
    quote_log: dict,
    *,
    ax: Optional[plt.Axes] = None,
    sample: int = 1,
) -> plt.Axes:
    if ax is None:
        _, ax = plt.subplots(figsize=(12, 5))
    if not quote_log or not quote_log.get("ts"):
        return ax
    ts = np.asarray(quote_log["ts"], dtype=np.int64)[::sample]
    bid = np.asarray(quote_log["bid"])[::sample]
    ask = np.asarray(quote_log["ask"])[::sample]
    mid = np.asarray(quote_log["mid"])[::sample]
    t0 = int(ts[0])
    seconds = (ts - t0) / 1_000_000
    ax.plot(seconds, mid, label="mid", color="black", linewidth=0.8)
    ax.plot(seconds, ask, label="ask quote", color="tab:red", linewidth=0.6, alpha=0.7)
    ax.plot(seconds, bid, label="bid quote", color="tab:green", linewidth=0.6, alpha=0.7)
    ax.set_xlabel("time, s")
    ax.set_ylabel("price")
    ax.set_title("Strategy quotes vs mid price")
    ax.grid(alpha=0.3)
    ax.legend()
    return ax

def plot_summary(
    pnl_df: pd.DataFrame,
    quote_log: dict,
    *,
    title: Optional[str] = None,
    sample: int = 1,
) -> plt.Figure:
    fig, axes = plt.subplots(3, 1, figsize=(12, 10), sharex=False)
    plot_equity(pnl_df, ax=axes[0])
    plot_inventory(pnl_df, ax=axes[1])
    plot_quotes(quote_log, ax=axes[2], sample=sample)
    if title:
        fig.suptitle(title)
    fig.tight_layout()
    return fig

def plot_compare_equity(
    runs: Iterable[Tuple[str, pd.DataFrame]],
    *,
    ax: Optional[plt.Axes] = None,
) -> plt.Axes:
    if ax is None:
        _, ax = plt.subplots(figsize=(10, 5))
    for name, df in runs:
        if df.empty:
            continue
        t0 = int(df["receive_ts"].iloc[0])
        seconds = _to_seconds(df["receive_ts"], t0)
        ax.plot(seconds, df["equity"], label=name, linewidth=1)
    ax.set_xlabel("time, s")
    ax.set_ylabel("equity (quote)")
    ax.set_title("Equity comparison")
    ax.grid(alpha=0.3)
    ax.legend()
    return ax
