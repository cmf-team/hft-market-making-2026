"""Entry point: run a backtest from a YAML config and dump results.

Usage:
    python run_backtest.py --config configs/default.yaml --tag baseline
    python run_backtest.py --config configs/default.yaml --strategy AS-Microprice --tag micro
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np

# light YAML parser to avoid PyYAML dependency
def _load_yaml(path: str) -> dict:
    try:
        import yaml  # type: ignore
        with open(path) as f:
            return yaml.safe_load(f)
    except ImportError:
        # minimal hand parser for our flat-ish config
        out: dict = {}
        stack = [(0, out)]
        with open(path) as f:
            for raw in f:
                line = raw.rstrip()
                if not line or line.lstrip().startswith("#"):
                    continue
                indent = len(line) - len(line.lstrip())
                while stack and indent < stack[-1][0]:
                    stack.pop()
                key, _, val = line.lstrip().partition(":")
                key = key.strip()
                val = val.split("#", 1)[0].strip()
                if val == "":
                    new = {}
                    stack[-1][1][key] = new
                    stack.append((indent + 2, new))
                else:
                    if val.lower() in ("null", "~"):
                        v = None
                    elif val.lower() in ("true", "false"):
                        v = val.lower() == "true"
                    else:
                        try:
                            v = int(val)
                        except ValueError:
                            try:
                                v = float(val)
                            except ValueError:
                                v = val
                    stack[-1][1][key] = v
        return out


from backtester.engine import BacktestConfig, BacktestEngine
from backtester.metrics import compute_metrics
from backtester.strategies import (
    AvellanedaStoikov2008, AvellanedaStoikovMicroprice,
)


STRATEGIES = {
    "AS-2008": AvellanedaStoikov2008,
    "AS-Microprice": AvellanedaStoikovMicroprice,
}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="configs/default.yaml")
    p.add_argument("--strategy", default=None,
                   help="Override strategy.name in config")
    p.add_argument("--tag", default="run",
                   help="Subdirectory under results/ for outputs")
    p.add_argument("--start_us", type=int, default=None)
    p.add_argument("--end_us", type=int, default=None)
    args = p.parse_args()

    cfg = _load_yaml(args.config)

    out_dir = Path("results") / args.tag
    out_dir.mkdir(parents=True, exist_ok=True)

    bcfg = BacktestConfig(
        lob_path=cfg["data"]["lob_path"],
        trades_path=cfg["data"]["trades_path"],
        levels=int(cfg["data"].get("levels", 5)),
        start_us=args.start_us if args.start_us is not None else cfg["data"].get("start_us"),
        end_us=args.end_us if args.end_us is not None else cfg["data"].get("end_us"),
        queue_model=cfg["engine"].get("queue_model", "strict"),
        record_every_us=int(cfg["engine"].get("record_every_us", 1_000_000)),
        bar_us=(int(cfg["engine"]["bar_us"])
                if cfg["engine"].get("bar_us") else None),
        cross_protect=bool(cfg["engine"].get("cross_protect", True)),
        fee_bps=float(cfg["engine"].get("fee_bps", 0.0)),
    )

    sname = args.strategy or cfg["strategy"]["name"]
    if sname not in STRATEGIES:
        raise SystemExit(f"unknown strategy {sname}; have {list(STRATEGIES)}")
    sparams = cfg["strategy"].get("params", {}) or {}
    strat = STRATEGIES[sname](**sparams)

    eng = BacktestEngine(bcfg, strat)
    print(f"[run] strategy={sname} window=[{bcfg.start_us},{bcfg.end_us}]")
    res = eng.run()
    m = compute_metrics(res)

    np.savez_compressed(out_dir / "trace.npz",
                        times_us=res.times_us, mid=res.mid,
                        microprice=res.microprice, inventory=res.inventory,
                        cash=res.cash, equity=res.equity,
                        turnover=res.turnover)

    fills_arr = np.array(
        [(f.ts_us, f.oid, f.side.value, f.price, f.qty) for f in res.fills],
        dtype=[("ts_us", "i8"), ("oid", "i4"), ("side", "U4"),
               ("price", "f8"), ("qty", "f8")],
    )
    np.save(out_dir / "fills.npy", fills_arr, allow_pickle=False)

    summary = {"strategy": sname, **m.as_dict()}
    with open(out_dir / "metrics.json", "w") as f:
        json.dump(summary, f, indent=2)

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
