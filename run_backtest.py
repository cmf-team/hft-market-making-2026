"""Backtest runner with config support.

Usage:
    python run_backtest.py --config configs/as_default.yaml
    python run_backtest.py --strategy naive   # quick smoke test
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backtester import BacktestEngine, load_lob, load_trades
from backtester.engine import EngineConfig
from backtester.reporting import write_report


def _load_yaml(path: Path) -> dict:
    """Tiny YAML loader. We don't want to add PyYAML as a hard dep, but the
    config file uses a simple subset (key: value, indented blocks). If PyYAML
    is available, prefer it; otherwise fall back to a minimal parser."""
    try:
        import yaml  # type: ignore
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    except ImportError:
        return _parse_simple_yaml(path.read_text(encoding="utf-8"))


def _parse_simple_yaml(text: str) -> dict:
    """Minimal YAML parser for nested key:value blocks.

    Supports:
      - top-level and one-level-nested mappings (2-space indent)
      - scalar values: int, float (incl. 1e6), bool, null, string
      - line comments (#)
    Doesn't support: lists, multi-line strings, anchors, quoted strings.
    """
    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, _, value = line.lstrip().partition(":")
        key = key.strip()
        value = value.strip()
        # Pop stack until we find the right parent.
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if value == "":
            new_d: dict = {}
            parent[key] = new_d
            stack.append((indent, new_d))
        else:
            parent[key] = _coerce_scalar(value)
    return root


def _coerce_scalar(s: str):
    if s.lower() in ("null", "none", "~"):
        return None
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    # Strip optional surrounding quotes.
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    return s


def build_strategy(name: str, params: dict):
    if name == "naive":
        from strategies.naive_mm import NaiveMMStrategy
        return NaiveMMStrategy(
            half_spread_bps=params.get("half_spread_bps", 5.0),
            order_qty=params.get("order_qty", 1000.0),
            requote_min_dt_us=params.get("requote_min_dt_us", 1_000_000),
        )
    if name == "as":
        from strategies.avellaneda_stoikov import AvellanedaStoikov, ASParams
        known = {f for f in ASParams.__dataclass_fields__}
        clean = {k: v for k, v in params.items() if k in known}
        return AvellanedaStoikov(ASParams(**clean))
    if name == "as2018":
        from strategies.avellaneda_stoikov_2018 import (
            AvellanedaStoikov2018,
            AS2018Params,
        )
        known = {f for f in AS2018Params.__dataclass_fields__}
        clean = {k: v for k, v in params.items() if k in known}
        return AvellanedaStoikov2018(AS2018Params(**clean))
    raise ValueError(f"unknown strategy: {name}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--config", default=str(ROOT / "configs" / "as_default.yaml"))
    p.add_argument("--strategy", default="as", choices=["as", "as2018", "naive"])
    p.add_argument("--lob-rows", type=int, default=None,
                   help="override config")
    p.add_argument("--trade-rows", type=int, default=None)
    p.add_argument("--report", default=None,
                   help="optional path to write JSON summary")
    p.add_argument("--report-dir", default=None,
                   help="directory for full report (json + png plots). "
                        "If set, an artifact dir is created here.")
    p.add_argument("--label", default=None,
                   help="label used in plots/filenames; defaults to strategy name")
    args = p.parse_args()

    cfg = _load_yaml(Path(args.config))

    data_cfg = cfg.get("data", {})
    eng_cfg = cfg.get("engine", {})
    strat_cfg = cfg.get("strategy", {})

    lob_path = ROOT / data_cfg.get("lob_path", "MD/lob.csv")
    trades_path = ROOT / data_cfg.get("trades_path", "MD/trades.csv")
    lob_rows = args.lob_rows if args.lob_rows is not None else data_cfg.get("lob_rows")
    trade_rows = args.trade_rows if args.trade_rows is not None else data_cfg.get("trade_rows")

    print(f"[load] LOB    {lob_path} (nrows={lob_rows})")
    t0 = time.time()
    lob = load_lob(str(lob_path), nrows=lob_rows)
    print(f"[load]   {len(lob):,} snapshots in {time.time() - t0:.2f}s")

    print(f"[load] Trades {trades_path} (nrows={trade_rows})")
    t0 = time.time()
    trades = load_trades(str(trades_path), nrows=trade_rows)
    print(f"[load]   {len(trades):,} trades in {time.time() - t0:.2f}s")

    ts_min = int(lob["local_timestamp"].iloc[0])
    ts_max = int(lob["local_timestamp"].iloc[-1])
    mask = (trades["local_timestamp"] >= ts_min) & (trades["local_timestamp"] <= ts_max)
    trades = trades.loc[mask].reset_index(drop=True)
    print(f"[load]   {len(trades):,} trades after windowing to LOB span")

    strategy = build_strategy(args.strategy, strat_cfg)

    engine_config = EngineConfig(
        per_trade=eng_cfg.get("per_trade", False),
        place_latency_us=eng_cfg.get("place_latency_us", 0),
        cancel_latency_us=eng_cfg.get("cancel_latency_us", 0),
        mark_every=eng_cfg.get("mark_every", 200),
        progress_every=eng_cfg.get("progress_every", 0),
    )

    engine = BacktestEngine(lob, trades, strategy, engine_config)
    print(f"[run]  strategy={args.strategy} events={len(engine.stream):,}")
    summary = engine.run()

    print()
    print("=== summary ===")
    for k, v in summary.items():
        if isinstance(v, float):
            print(f"  {k:18s} {v:.6g}")
        else:
            print(f"  {k:18s} {v}")

    if args.report:
        Path(args.report).write_text(json.dumps(summary, indent=2, default=str))
        print(f"[out]  wrote {args.report}")

    if args.report_dir:
        label = args.label or args.strategy
        out_dir = Path(args.report_dir) / f"{label}_{int(time.time())}"
        write_report(out_dir, label, summary, engine.metrics,
                     strategy=strategy, fill_log=engine.orders.fills)
        print(f"[out]  full report written to {out_dir}")


if __name__ == "__main__":
    main()
