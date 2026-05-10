"""Post-run reporting: derived metrics + plots.

Inputs:
  * Metrics object (equity_curve, fills, etc.)
  * Strategy (optional, for AS telemetry plots)

Outputs (written to a per-run directory):
  * summary.json        — engine summary + derived metrics
  * equity.png          — equity over time, with mid normalised on a 2nd axis
  * inventory.png       — inventory(t)
  * quotes.png          — only for AS strategies: mid / microprice / bid / ask /
                          reservation over a randomly-chosen 30-minute window
  * fills.csv (opt)     — full fill log

Design notes
------------
* All equity-curve metrics are computed from the per-snapshot mark, which
  the engine samples every `mark_every` snapshots. We treat each sample as
  one observation; that's a coarse approximation of the true high-frequency
  PnL but it's the standard HFT-backtest convention and avoids reading
  every event.
* Sharpe is annualised by the empirical samples-per-day rate of the
  equity curve, so it works regardless of the sampling cadence.
* Max drawdown is computed in absolute equity units (not %) — equity can
  cross zero or be negative for a partially-filled MM, which makes
  percentage drawdown ill-defined.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from .metrics import Metrics


# ----------------------------------------------------------------------
# Derived metrics
# ----------------------------------------------------------------------
@dataclass
class DerivedMetrics:
    n_marks: int
    samples_per_day: float
    mean_return_per_sample: float
    std_return_per_sample: float
    sharpe_annualised: float
    max_drawdown_abs: float
    max_drawdown_relative_to_turnover: float  # |maxDD| / turnover
    fills_per_minute: float
    avg_holding_time_seconds: float | None
    inventory_p95: float
    inventory_p05: float
    inventory_max_abs: float


def derive_metrics(metrics: Metrics, summary: dict, fill_log=None) -> DerivedMetrics:
    """Derive HFT-style metrics from the equity curve and an optional fill log.

    `fill_log` should be a list of (ts, order_id, qty, price, side) tuples,
    typically `OrderManager.fills`. If None, fills/min and holding-time metrics
    fall back to coarser estimates from the equity curve.
    """
    eq = metrics.equity_curve
    n = len(eq)
    if n < 2:
        return DerivedMetrics(
            n_marks=n, samples_per_day=0.0,
            mean_return_per_sample=0.0, std_return_per_sample=0.0,
            sharpe_annualised=0.0,
            max_drawdown_abs=0.0,
            max_drawdown_relative_to_turnover=0.0,
            fills_per_minute=0.0,
            avg_holding_time_seconds=None,
            inventory_p95=0.0, inventory_p05=0.0, inventory_max_abs=0.0,
        )

    ts = np.asarray([p.ts for p in eq], dtype=np.int64)
    equity = np.asarray([p.equity for p in eq], dtype=np.float64)
    inventory = np.asarray([p.inventory for p in eq], dtype=np.float64)

    # Per-sample equity differences (we use absolute diffs, not log returns,
    # because equity passes through zero).
    diffs = np.diff(equity)

    span_us = float(ts[-1] - ts[0]) if ts[-1] > ts[0] else 0.0
    span_days = span_us / 86_400_000_000.0
    samples_per_day = (n / span_days) if span_days > 0 else 0.0

    mean_d = float(diffs.mean())
    std_d = float(diffs.std(ddof=1)) if len(diffs) > 1 else 0.0
    sharpe = (mean_d / std_d) * math.sqrt(samples_per_day) if std_d > 0 else 0.0

    # Max drawdown in equity units.
    running_max = np.maximum.accumulate(equity)
    dd = equity - running_max
    max_dd_abs = float(dd.min()) if len(dd) else 0.0
    turnover = float(summary.get("turnover", 0.0))
    max_dd_rel = abs(max_dd_abs) / turnover if turnover > 0 else 0.0

    # Fills per minute, using fill timestamps if a fill log was passed.
    if fill_log is not None and len(fill_log) >= 2:
        first_ts = fill_log[0][0]
        last_ts = fill_log[-1][0]
        minutes = (last_ts - first_ts) / 60_000_000.0
        fpm = (len(fill_log) / minutes) if minutes > 0 else 0.0
    else:
        # Fallback: fills_count / equity-curve span.
        n_fills = int(summary.get("fills", 0))
        if span_us > 0 and n_fills > 0:
            fpm = n_fills / (span_us / 60_000_000.0)
        else:
            fpm = 0.0

    # Approximate avg holding time: time inventory crosses zero / round trips.
    holding = _avg_holding_time_seconds(ts, inventory)

    inv_max_abs = float(np.max(np.abs(inventory)))
    inv_p95 = float(np.percentile(inventory, 95))
    inv_p05 = float(np.percentile(inventory, 5))

    return DerivedMetrics(
        n_marks=n,
        samples_per_day=samples_per_day,
        mean_return_per_sample=mean_d,
        std_return_per_sample=std_d,
        sharpe_annualised=sharpe,
        max_drawdown_abs=max_dd_abs,
        max_drawdown_relative_to_turnover=max_dd_rel,
        fills_per_minute=fpm,
        avg_holding_time_seconds=holding,
        inventory_p95=inv_p95,
        inventory_p05=inv_p05,
        inventory_max_abs=inv_max_abs,
    )


def _avg_holding_time_seconds(ts: np.ndarray, inventory: np.ndarray) -> float | None:
    """Mean wall-clock seconds spent on the same side of inventory=0.

    Crude but useful: split the inventory series into runs where sign is
    constant; report the mean run duration. Returns None if inventory
    never moves off zero.
    """
    sign = np.sign(inventory)
    if not np.any(sign != 0):
        return None
    # Edges of constant-sign runs.
    change = np.where(np.diff(sign) != 0)[0] + 1
    boundaries = np.concatenate([[0], change, [len(sign)]])
    durations = []
    for a, b in zip(boundaries[:-1], boundaries[1:]):
        if sign[a] == 0:
            continue
        durations.append(float(ts[b - 1] - ts[a]) / 1_000_000.0)
    if not durations:
        return None
    return float(np.mean(durations))


# ----------------------------------------------------------------------
# Plots
# ----------------------------------------------------------------------
def _import_mpl():
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # noqa
        return plt
    except ImportError:
        return None


def plot_equity(metrics: Metrics, out_path: Path, title: str = "Equity") -> bool:
    plt = _import_mpl()
    if plt is None:
        return False
    eq = metrics.equity_curve
    if len(eq) < 2:
        return False
    ts = np.asarray([p.ts for p in eq])
    equity = np.asarray([p.equity for p in eq])
    mark = np.asarray([p.mark for p in eq])
    # Convert ts (us since epoch) to hours from start.
    hours = (ts - ts[0]) / 3_600_000_000.0

    fig, ax1 = plt.subplots(figsize=(10, 5))
    ax1.plot(hours, equity, color="tab:blue", linewidth=1.0, label="equity")
    ax1.axhline(0.0, color="grey", linewidth=0.5, linestyle="--")
    ax1.set_xlabel("Hours from start")
    ax1.set_ylabel("Equity (quote ccy)", color="tab:blue")
    ax1.tick_params(axis="y", labelcolor="tab:blue")

    ax2 = ax1.twinx()
    ax2.plot(hours, mark, color="tab:red", linewidth=0.7, alpha=0.6, label="mid")
    ax2.set_ylabel("Mid price", color="tab:red")
    ax2.tick_params(axis="y", labelcolor="tab:red")

    plt.title(title)
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)
    return True


def plot_inventory(metrics: Metrics, out_path: Path, title: str = "Inventory") -> bool:
    plt = _import_mpl()
    if plt is None:
        return False
    eq = metrics.equity_curve
    if len(eq) < 2:
        return False
    ts = np.asarray([p.ts for p in eq])
    inv = np.asarray([p.inventory for p in eq])
    hours = (ts - ts[0]) / 3_600_000_000.0

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(hours, inv, color="tab:green", linewidth=0.7)
    ax.axhline(0.0, color="grey", linewidth=0.5, linestyle="--")
    ax.set_xlabel("Hours from start")
    ax.set_ylabel("Inventory (base ccy units)")
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)
    return True


def plot_quotes(strategy, out_path: Path, title: str = "Quote behaviour",
                window_minutes: int = 30, seed: int = 17) -> bool:
    """Plot AS quote telemetry over a random 30-minute window."""
    plt = _import_mpl()
    if plt is None:
        return False
    tel = getattr(strategy, "telemetry", None)
    if tel is None or len(tel.ts) < 100:
        return False
    ts = np.asarray(tel.ts)
    mid = np.asarray(tel.mid)
    bid = np.asarray(tel.bid)
    ask = np.asarray(tel.ask)
    res = np.asarray(tel.reservation)

    # Pick a random window of `window_minutes`.
    rng = np.random.default_rng(seed)
    win_us = window_minutes * 60_000_000
    if ts[-1] - ts[0] < win_us:
        start_idx = 0
        end_idx = len(ts)
    else:
        max_start = ts[-1] - win_us
        start_ts = int(rng.integers(ts[0], max_start))
        start_idx = int(np.searchsorted(ts, start_ts))
        end_idx = int(np.searchsorted(ts, start_ts + win_us))
        if end_idx <= start_idx + 10:
            return False

    sl = slice(start_idx, end_idx)
    minutes = (ts[sl] - ts[start_idx]) / 60_000_000.0

    fig, ax = plt.subplots(figsize=(11, 5))
    ax.plot(minutes, mid[sl], color="black", linewidth=0.8, label="mid")
    ax.plot(minutes, res[sl], color="tab:orange", linewidth=0.8, alpha=0.7,
            label="reservation")
    ax.plot(minutes, bid[sl], color="tab:green", linewidth=0.6, alpha=0.7, label="our bid")
    ax.plot(minutes, ask[sl], color="tab:red", linewidth=0.6, alpha=0.7, label="our ask")
    ax.set_xlabel(f"Minutes (window of {window_minutes} min)")
    ax.set_ylabel("Price")
    ax.set_title(title)
    ax.legend(loc="best", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)
    return True


# ----------------------------------------------------------------------
# Top-level driver
# ----------------------------------------------------------------------
def write_report(
    out_dir: Path,
    label: str,
    summary: dict,
    metrics: Metrics,
    strategy=None,
    fill_log=None,
    write_fills_csv: bool = False,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)

    derived = derive_metrics(metrics, summary, fill_log=fill_log)
    payload = {
        "label": label,
        "summary": _to_jsonable(summary),
        "derived": {
            "n_marks": derived.n_marks,
            "samples_per_day": derived.samples_per_day,
            "mean_return_per_sample": derived.mean_return_per_sample,
            "std_return_per_sample": derived.std_return_per_sample,
            "sharpe_annualised": derived.sharpe_annualised,
            "max_drawdown_abs": derived.max_drawdown_abs,
            "max_drawdown_relative_to_turnover": derived.max_drawdown_relative_to_turnover,
            "fills_per_minute": derived.fills_per_minute,
            "avg_holding_time_seconds": derived.avg_holding_time_seconds,
            "inventory_p95": derived.inventory_p95,
            "inventory_p05": derived.inventory_p05,
            "inventory_max_abs": derived.inventory_max_abs,
        },
    }

    (out_dir / "summary.json").write_text(json.dumps(payload, indent=2))

    plot_equity(metrics, out_dir / "equity.png", title=f"{label}: equity & mid")
    plot_inventory(metrics, out_dir / "inventory.png", title=f"{label}: inventory")
    if strategy is not None:
        plot_quotes(strategy, out_dir / "quotes.png", title=f"{label}: quote behaviour")

    if write_fills_csv and fill_log:
        path = out_dir / "fills.csv"
        with open(path, "w", encoding="utf-8") as f:
            f.write("ts,order_id,qty,price,side\n")
            for ts, oid, qty, price, side in fill_log:
                f.write(f"{ts},{oid},{qty},{price},{int(side)}\n")

    return payload


def _to_jsonable(d):
    """Recursively coerce numpy scalars to plain Python for json.dumps."""
    if isinstance(d, dict):
        return {k: _to_jsonable(v) for k, v in d.items()}
    if isinstance(d, (list, tuple)):
        return [_to_jsonable(v) for v in d]
    if isinstance(d, (np.integer,)):
        return int(d)
    if isinstance(d, (np.floating,)):
        return float(d)
    return d
