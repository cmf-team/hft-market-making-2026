"""Aggregate metrics + plots across all `results/<tag>/` directories.

Output:
  results/report/comparison.png      side-by-side equity, inventory, etc.
  results/report/summary.md          human-readable performance table
  results/report/summary.json        raw metrics
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


RESULTS = Path("results")
OUT = RESULTS / "report"
OUT.mkdir(parents=True, exist_ok=True)


def _load(tag: str):
    d = RESULTS / tag
    metrics = json.loads((d / "metrics.json").read_text())
    trace = np.load(d / "trace.npz")
    return metrics, trace


def main():
    runs = sorted([p for p in RESULTS.iterdir() if p.is_dir() and p.name not in ("report",)])
    if not runs:
        raise SystemExit("no results to report")
    loaded = [(p.name, *_load(p.name)) for p in runs]

    # equity, inventory, drawdown plots
    fig, axes = plt.subplots(3, 1, figsize=(11, 10), sharex=True)
    for tag, m, tr in loaded:
        t = (tr["times_us"] - tr["times_us"][0]) / 1e6 / 60.0  # minutes
        eq = tr["equity"] - tr["equity"][0]
        axes[0].plot(t, eq, label=f"{tag} (PnL={eq[-1]:+.4f})")
        axes[1].plot(t, tr["inventory"], label=tag)
        run_max = np.maximum.accumulate(tr["equity"])
        dd = tr["equity"] - run_max
        axes[2].plot(t, dd, label=tag)

    axes[0].set_title("Equity (PnL since start)")
    axes[0].set_ylabel("PnL (price units)")
    axes[1].set_title("Inventory")
    axes[1].set_ylabel("base units")
    axes[2].set_title("Drawdown")
    axes[2].set_ylabel("DD (price units)")
    axes[2].set_xlabel("minutes since start")
    for ax in axes:
        ax.grid(alpha=0.3)
        ax.legend(loc="best", fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "comparison.png", dpi=130)
    plt.close(fig)

    # microprice-vs-mid sanity plot using the first run
    name0, m0, tr0 = loaded[0]
    fig2, ax = plt.subplots(figsize=(11, 4))
    t = (tr0["times_us"] - tr0["times_us"][0]) / 1e6 / 60.0
    ax.plot(t, tr0["mid"], label="mid", alpha=0.8)
    ax.plot(t, tr0["microprice"], label="microprice", alpha=0.8)
    ax.set_title("Mid vs Microprice")
    ax.set_xlabel("minutes since start"); ax.set_ylabel("price")
    ax.legend(); ax.grid(alpha=0.3)
    fig2.tight_layout(); fig2.savefig(OUT / "mid_vs_microprice.png", dpi=130)
    plt.close(fig2)

    # markdown table
    cols = ["strategy", "n_fills", "fills_per_min", "duration_sec",
            "final_pnl", "final_inventory", "max_inventory_abs",
            "inventory_std", "turnover", "pnl_per_turnover_bps",
            "pnl_sharpe_ann", "max_drawdown"]
    lines = ["# Performance Report", "",
             f"Runs: {', '.join(t for t,_,_ in loaded)}", "",
             "| " + " | ".join(cols) + " |",
             "|" + "|".join(["---"] * len(cols)) + "|"]
    for tag, m, _ in loaded:
        row = [tag if c == "strategy" else m[c] for c in cols]
        formatted = []
        for v in row:
            if isinstance(v, float):
                formatted.append(f"{v:.6g}")
            else:
                formatted.append(str(v))
        lines.append("| " + " | ".join(formatted) + " |")
    (OUT / "summary.md").write_text("\n".join(lines))

    summary = {tag: m for tag, m, _ in loaded}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    print((OUT / "summary.md").read_text())


if __name__ == "__main__":
    main()
