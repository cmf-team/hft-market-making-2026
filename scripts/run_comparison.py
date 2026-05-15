
from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
from typing import List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from mm_backtester import Sim
from mm_backtester.data_loader import load_md
from mm_backtester.metrics import compute_metrics, compute_pnl
from mm_backtester.plots import plot_compare_equity, plot_summary
from mm_backtester.strategies import (
    AvellanedaStoikov2008,
    AvellanedaStoikovMicroprice,
    ConstantSpreadStrategy,
)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lob", type=Path, default=Path("data/lob.csv"))
    parser.add_argument("--trades", type=Path, default=Path("data/trades.csv"))
    parser.add_argument("--duration-seconds", type=float, default=600.0)
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--gamma", type=float, default=0.5)
    parser.add_argument("--sigma-window-us", type=int, default=5_000_000)
    parser.add_argument("--quote-interval-us", type=int, default=100_000)
    parser.add_argument("--order-size", type=float, default=1000.0)
    parser.add_argument("--max-inventory", type=float, default=200_000.0)
    parser.add_argument("--n-levels", type=int, default=5)
    parser.add_argument("--fee-bps", type=float, default=0.0)
    parser.add_argument("--const-half-spread-bps", type=float, default=5.0)
    return parser.parse_args()

def main() -> None:
    args = parse_args()
    args.results_dir.mkdir(parents=True, exist_ok=True)

    print(f"Loading market data ({args.duration_seconds}s)...")
    md = load_md(
        lob_path=args.lob,
        trades_path=args.trades,
        n_levels=args.n_levels,
        duration_seconds=args.duration_seconds,
    )
    print(f"Loaded {len(md)} market events.")

    common = dict(
        order_size=args.order_size,
        quote_interval_us=args.quote_interval_us,
        max_inventory=args.max_inventory,
    )
    as_params = dict(
        gamma=args.gamma,
        sigma_window_us=args.sigma_window_us,
        spread_formula="practical",
    )

    factories = [
        ("ConstantSpread", lambda: ConstantSpreadStrategy(
            **common, half_spread_bps=args.const_half_spread_bps,
        )),
        ("AS_2008_mid", lambda: AvellanedaStoikov2008(**common, **as_params)),
        ("AS_microprice", lambda: AvellanedaStoikovMicroprice(**common, **as_params)),
    ]

    runs: List[dict] = []
    for name, factory in factories:
        print(f"  running {name} ...")
        sim = Sim(md)
        strategy = factory()
        result = strategy.run(sim)
        pnl_df = compute_pnl(result.updates, fee_bps=args.fee_bps)
        summary = compute_metrics(pnl_df, result.trades)
        runs.append({
            "name": name,
            "result": result,
            "pnl_df": pnl_df,
            "summary": summary,
        })
        pnl_df.to_csv(args.results_dir / f"{name}_pnl.csv", index=False)
        fig = plot_summary(pnl_df, result.quote_log, title=name, sample=5)
        fig.savefig(args.results_dir / f"{name}_summary.png", dpi=120)
        plt.close(fig)
        print(f"    -> {summary}")

    summary_df = pd.DataFrame([
        {"strategy": r["name"], **asdict(r["summary"])} for r in runs
    ])
    summary_df.to_csv(args.results_dir / "comparison_summary.csv", index=False)
    print(summary_df.to_string(index=False))

    fig, ax = plt.subplots(figsize=(12, 5))
    plot_compare_equity([(r["name"], r["pnl_df"]) for r in runs], ax=ax)
    fig.tight_layout()
    fig.savefig(args.results_dir / "comparison_equity.png", dpi=120)
    plt.close(fig)
    print(f"Saved artifacts to {args.results_dir}")

if __name__ == "__main__":
    main()
