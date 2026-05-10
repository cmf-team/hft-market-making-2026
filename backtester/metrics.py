"""Performance metrics for a BacktestResult."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict
import numpy as np

from .engine import BacktestResult


@dataclass
class Metrics:
    n_fills: int
    fills_per_min: float
    duration_sec: float
    final_pnl: float
    final_inventory: float
    max_inventory_abs: float
    inventory_std: float
    turnover: float
    pnl_per_turnover_bps: float
    pnl_sharpe_ann: float
    max_drawdown: float

    def as_dict(self) -> Dict[str, float]:
        return asdict(self)


def compute_metrics(res: BacktestResult) -> Metrics:
    if len(res.times_us) < 2:
        return Metrics(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    duration_sec = (res.times_us[-1] - res.times_us[0]) / 1e6
    pnl = res.equity - res.equity[0]
    final_pnl = float(pnl[-1])

    n_fills = len(res.fills)
    fills_per_min = n_fills / max(duration_sec / 60.0, 1e-9)

    final_inv = float(res.inventory[-1])
    max_inv_abs = float(np.max(np.abs(res.inventory)))
    inv_std = float(np.std(res.inventory))

    turnover = float(res.turnover[-1])
    pnl_per_turnover_bps = (final_pnl / turnover * 1e4) if turnover > 0 else 0.0

    # naive Sharpe on returns sampled at the record cadence; annualised
    # assuming 252 * 24 * 3600 trading seconds (crypto continuous market).
    eq = res.equity
    ret = np.diff(eq)
    if ret.std() > 0 and len(ret) > 1:
        dt_sec = max((res.times_us[-1] - res.times_us[0]) / 1e6 / len(ret), 1e-9)
        ann_factor = np.sqrt(252 * 24 * 3600 / dt_sec)
        sharpe = float(ret.mean() / ret.std() * ann_factor)
    else:
        sharpe = 0.0

    running_max = np.maximum.accumulate(eq)
    dd = eq - running_max
    max_drawdown = float(dd.min())

    return Metrics(
        n_fills=n_fills,
        fills_per_min=fills_per_min,
        duration_sec=duration_sec,
        final_pnl=final_pnl,
        final_inventory=final_inv,
        max_inventory_abs=max_inv_abs,
        inventory_std=inv_std,
        turnover=turnover,
        pnl_per_turnover_bps=pnl_per_turnover_bps,
        pnl_sharpe_ann=sharpe,
        max_drawdown=max_drawdown,
    )
