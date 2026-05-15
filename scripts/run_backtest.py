
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict

import yaml

from mm_backtester import Sim
from mm_backtester.data_loader import load_md
from mm_backtester.metrics import compute_metrics, compute_pnl
from mm_backtester.strategies import (
    AvellanedaStoikov2008,
    AvellanedaStoikovMicroprice,
    ConstantSpreadStrategy,
)

STRATEGY_REGISTRY = {
    "constant_spread": ConstantSpreadStrategy,
    "avellaneda_stoikov_2008": AvellanedaStoikov2008,
    "avellaneda_stoikov_microprice": AvellanedaStoikovMicroprice,
}

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a backtest from a YAML config.")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument(
        "--duration-seconds",
        type=float,
        default=None,
        help="Override duration_seconds from config.",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path("results"),
    )
    return parser.parse_args()

def main() -> None:
    args = parse_args()
    with open(args.config, "r") as fh:
        cfg: Dict[str, Any] = yaml.safe_load(fh)

    data_cfg = cfg["data"]
    sim_cfg = cfg.get("simulator", {})
    strat_cfg = cfg["strategy"]
    pnl_cfg = cfg.get("pnl", {})

    duration_seconds = args.duration_seconds or data_cfg.get("duration_seconds")

    print(f"Loading market data (duration={duration_seconds}s)...")
    md = load_md(
        lob_path=data_cfg["lob_path"],
        trades_path=data_cfg["trades_path"],
        n_levels=data_cfg.get("n_levels", 10),
        duration_seconds=duration_seconds,
        md_latency_us=int(sim_cfg.get("md_latency_us", 0)),
    )
    print(f"Loaded {len(md)} market events.")

    sim = Sim(
        md,
        execution_latency_us=int(sim_cfg.get("execution_latency_us", 0)),
        md_latency_us=int(sim_cfg.get("md_latency_us", 0)),
    )

    strategy_cls_name = strat_cfg.pop("type")
    strategy_cls = STRATEGY_REGISTRY[strategy_cls_name]
    strategy = strategy_cls(**strat_cfg)

    print(f"Running {strategy_cls.__name__} ...")
    result = strategy.run(sim)
    print(f"Trades: {len(result.trades)}, orders placed: {len(result.orders)}")

    pnl_df = compute_pnl(result.updates, fee_bps=float(pnl_cfg.get("fee_bps", 0.0)))
    summary = compute_metrics(pnl_df, result.trades)
    print("Performance summary:")
    for k, v in asdict(summary).items():
        print(f"  {k}: {v}")

    args.results_dir.mkdir(parents=True, exist_ok=True)
    run_name = args.config.stem
    pnl_df.to_csv(args.results_dir / f"{run_name}_pnl.csv", index=False)
    with open(args.results_dir / f"{run_name}_summary.json", "w") as fh:
        json.dump(asdict(summary), fh, indent=2)
    print(f"Saved results to {args.results_dir}/{run_name}_*")

if __name__ == "__main__":
    main()
