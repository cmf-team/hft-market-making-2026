"""Run the MVP Avellaneda-Stoikov backtest on uploaded LOB data."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from backtest_engine import BacktestEngine
from data_feed import DataFeed
from domain_types import LOBUpdate
from microprice_calibrator import MicropriceCalibrator
from strategy import AvellanedaStoikovStrategy


def dataframe_to_lob_updates(frame: pd.DataFrame) -> Iterable[LOBUpdate]:
    """Yield ``LOBUpdate`` objects from a normalized DataFeed frame."""

    for row in frame.itertuples(index=False):
        yield LOBUpdate(
            bid_price=float(row.bid_price),
            ask_price=float(row.ask_price),
            bid_size=float(row.bid_size),
            ask_size=float(row.ask_size),
            timestamp=row.timestamp,
        )


def estimate_sigma(frame: pd.DataFrame, fallback_tick_size: float) -> float:
    """Estimate event-time mid-price volatility from the backtest window."""

    mid = (frame["bid_price"] + frame["ask_price"]) / 2.0
    sigma = float(mid.diff().dropna().std())
    if not np.isfinite(sigma) or sigma <= 0.0:
        return fallback_tick_size
    return sigma


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="MD/lob.csv", help="LOB CSV path")
    parser.add_argument("--calibration-rows", type=int, default=50_000)
    parser.add_argument("--backtest-rows", type=int, default=100_000)
    parser.add_argument("--order-size", type=float, default=1_000.0)
    parser.add_argument("--gamma", type=float, default=0.1)
    parser.add_argument("--k", type=float, default=None)
    parser.add_argument("--T", type=float, default=1.0)
    parser.add_argument("--output-dir", default=None)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.calibration_rows <= 1:
        raise ValueError("--calibration-rows must be greater than 1")
    if args.backtest_rows <= 0:
        raise ValueError("--backtest-rows must be positive")

    total_rows = args.calibration_rows + args.backtest_rows
    frame = DataFeed(args.data).load_dataframe(limit=total_rows)
    if len(frame) < total_rows:
        raise ValueError(
            f"not enough LOB rows: requested {total_rows}, loaded {len(frame)}"
        )

    calibration_frame = frame.iloc[: args.calibration_rows].reset_index(drop=True)
    backtest_frame = frame.iloc[args.calibration_rows : total_rows].reset_index(drop=True)

    calibrator = MicropriceCalibrator().fit(calibration_frame)
    tick_size = float(calibrator.tick_size_)
    sigma = estimate_sigma(backtest_frame, fallback_tick_size=tick_size)
    k = args.k if args.k is not None else 1.0 / tick_size

    strategy = AvellanedaStoikovStrategy(
        gamma=args.gamma,
        sigma=sigma,
        T=args.T,
        k=k,
        microprice_calibrator=calibrator,
    )
    engine = BacktestEngine(
        data_feed=dataframe_to_lob_updates(backtest_frame),
        strategy=strategy,
        order_size=args.order_size,
        max_ticks=args.backtest_rows,
    )

    summary = engine.run()
    result = {
        "data": str(args.data),
        "calibration_rows": args.calibration_rows,
        "backtest_rows": engine.ticks_processed,
        "tick_size": tick_size,
        "sigma": sigma,
        "gamma": args.gamma,
        "k": k,
        "order_size": args.order_size,
        "summary": summary,
    }

    print(json.dumps(result, indent=2, sort_keys=True))

    if args.output_dir:
        output_dir = Path(args.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        engine.equity_curve.to_csv(output_dir / "equity_curve.csv", index=False)
        engine.trade_log().to_csv(output_dir / "trade_log.csv", index=False)
        (output_dir / "summary.json").write_text(
            json.dumps(result, indent=2, sort_keys=True),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
