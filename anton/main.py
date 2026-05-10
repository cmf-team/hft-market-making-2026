import json
from pathlib import Path

from data_loader import load_lob_data, load_trades_data
from strategy import AvellanedaStoikovStrategy, EnhancedMicropriceASStrategy
from engine import BacktestEngine
from metrics import summarize_run


def load_config(path="backtest_config.json"):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_experiment(name, strategy, lob, trades, steps, execution_cfg, start_index=0):
    # new engine each run so cash inventory and tape pointer start clean
    engine = BacktestEngine(
        lob_data=lob,
        trades_data=trades,
        strategy=strategy,
        maker_fee_bps=execution_cfg["maker_fee_bps"],
        taker_fee_bps=execution_cfg["taker_fee_bps"],
        latency_steps=execution_cfg["latency_steps"],
        queue_fill_ratio=execution_cfg["queue_fill_ratio"],
    )
    result = engine.run(steps=steps, start_index=start_index)
    summary = summarize_run(result)
    print(f"\n{name}:")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    return summary


def run_stability_windows(strategy, lob, trades, cfg):
    """Replay same strategy on disjoint time slices."""
    window_size = cfg["simulation"]["window_size"]
    window_starts = cfg["simulation"]["window_starts"]
    results = []
    for start in window_starts:
        # start_index shifts LOB segment window_starts must fit your data length
        summary = run_experiment(
            name=f"Window@{start}",
            strategy=strategy,
            lob=lob,
            trades=trades,
            steps=window_size,
            execution_cfg=cfg["execution"],
            start_index=start,
        )
        results.append((int(start), float(summary["pnl"])))
    return results


def write_report(report_path, base_summary, enhanced_summary, base_stability, enhanced_stability):
    delta = enhanced_summary["pnl"] - base_summary["pnl"]
    base_wins = sum(1 for _, pnl in base_stability if pnl > 0)
    enh_wins = sum(1 for _, pnl in enhanced_stability if pnl > 0)
    text = (
        "# Performance Report\n\n"
        "## Baseline (AS2008)\n"
        f"- PnL: {base_summary['pnl']}\n"
        f"- Inventory: {base_summary['inventory']}\n"
        f"- Turnover: {base_summary['turnover']}\n"
        f"- Fills: {base_summary['fills']}\n"
        f"- Max Drawdown: {base_summary['max_drawdown']}\n\n"
        "## Enhanced (Microprice + AS extension)\n"
        f"- PnL: {enhanced_summary['pnl']}\n"
        f"- Inventory: {enhanced_summary['inventory']}\n"
        f"- Turnover: {enhanced_summary['turnover']}\n"
        f"- Fills: {enhanced_summary['fills']}\n"
        f"- Max Drawdown: {enhanced_summary['max_drawdown']}\n\n"
        "## Comparison\n"
        f"- PnL delta (Enhanced - Baseline): {delta}\n\n"
        "## Stability Study (Windowed)\n"
        f"- Baseline winning windows: {base_wins}/{len(base_stability)}\n"
        f"- Enhanced winning windows: {enh_wins}/{len(enhanced_stability)}\n"
        f"- Baseline window PnLs: {base_stability}\n"
        f"- Enhanced window PnLs: {enhanced_stability}\n"
    )
    Path(report_path).write_text(text, encoding="utf-8")


def main():
    cfg = load_config()
    lob = load_lob_data(cfg["data"]["lob_path"])
    trades = load_trades_data(cfg["data"]["trades_path"])

    base = AvellanedaStoikovStrategy(**cfg["strategy"]["as2008"])
    enhanced = EnhancedMicropriceASStrategy(**cfg["strategy"]["enhanced"])

    base_summary = run_experiment(
        "AS2008",
        base,
        lob,
        trades,
        steps=cfg["simulation"]["steps"],
        execution_cfg=cfg["execution"],
    )
    enhanced_summary = run_experiment(
        "Enhanced",
        enhanced,
        lob,
        trades,
        steps=cfg["simulation"]["steps"],
        execution_cfg=cfg["execution"],
    )

    base_stability = run_stability_windows(base, lob, trades, cfg)
    enhanced_stability = run_stability_windows(enhanced, lob, trades, cfg)

    write_report(
        cfg["output"]["performance_report"],
        base_summary,
        enhanced_summary,
        base_stability,
        enhanced_stability,
    )
    print(f"\nReport saved to: {cfg['output']['performance_report']}")

if __name__ == "__main__":
    main()
