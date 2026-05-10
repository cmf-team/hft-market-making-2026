"""A/B comparison harness for AS-2008 vs AS-2018.

Loads one slice of market data, runs each strategy on a *fresh* engine
(matching engine, latency, data are identical between runs), then prints a
side-by-side table of metrics.

Usage:
    python compare.py --lob-rows 50000 --trade-rows 1000000

Both strategies share the same `gamma`, `kappa` (used as kappa_bid/ask
fallback for AS-2018), `order_qty`, horizon, and inventory cap so the
delta in performance reflects the microprice anchoring + (optionally)
asymmetric kappa, not parameter differences.
"""
from __future__ import annotations

import argparse
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backtester import BacktestEngine, load_lob, load_trades
from backtester.engine import EngineConfig
from backtester.reporting import write_report
from strategies.avellaneda_stoikov import AvellanedaStoikov, ASParams
from strategies.avellaneda_stoikov_2018 import AvellanedaStoikov2018, AS2018Params


@dataclass
class CommonKnobs:
    gamma: float = 0.5
    kappa: float = 5_000_000.0
    order_qty: float = 1000.0
    horizon_mode: str = "fixed"
    horizon_us: float = 300_000_000.0
    requote_min_dt_us: int = 200_000
    tick_size: float = 1e-7
    min_requote_ticks: float = 1.0
    max_inventory: float = 50_000.0
    cross_safe: bool = True
    cross_safe_buffer_ticks: float = 1.0
    vol_sample_interval_us: int = 1_000_000
    vol_window: int = 1024
    vol_min_samples: int = 64
    sigma_floor: float = 1e-6


def build_2008(k: CommonKnobs) -> AvellanedaStoikov:
    return AvellanedaStoikov(ASParams(**asdict(k)))


def build_2018(k: CommonKnobs, kappa_bid: float = 0.0, kappa_ask: float = 0.0,
               reference_price: str = "microprice") -> AvellanedaStoikov2018:
    return AvellanedaStoikov2018(AS2018Params(
        **asdict(k),
        kappa_bid=kappa_bid,
        kappa_ask=kappa_ask,
        reference_price=reference_price,
    ))


def run_one(lob, trades, strategy, engine_cfg: EngineConfig, label: str,
            report_dir: Path | None = None) -> tuple[dict, BacktestEngine]:
    engine = BacktestEngine(lob, trades, strategy, engine_cfg)
    print(f"[run]  {label}")
    t0 = time.time()
    summary = engine.run()
    print(f"[run]  {label} done in {time.time()-t0:.2f}s")
    summary["label"] = label
    summary["strategy_class"] = type(strategy).__name__
    if report_dir is not None:
        out = report_dir / label.replace(" ", "_").replace("(", "").replace(")", "")
        write_report(out, label, summary, engine.metrics,
                     strategy=strategy, fill_log=engine.orders.fills)
        print(f"[out]  {label} report -> {out}")
    return summary, engine


def fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def print_table(rows: list[dict]) -> None:
    if not rows:
        return
    keys_order = [
        "label",
        "final_equity",
        "final_cash",
        "final_inventory",
        "final_mark",
        "turnover",
        "fills",
        "buy_qty",
        "sell_qty",
        "wall_seconds",
        "events_processed",
    ]
    keys = [k for k in keys_order if k in rows[0]]
    col_w = max(18, *(len(str(r.get("label", ""))) for r in rows))
    # Header
    head = " | ".join(f"{k:>16s}" for k in keys)
    print(head)
    print("-" * len(head))
    for r in rows:
        line = " | ".join(f"{fmt(r.get(k, '')):>16s}" for k in keys)
        print(line)


def delta(a: dict, b: dict, key: str) -> str:
    av = a.get(key)
    bv = b.get(key)
    if isinstance(av, (int, float)) and isinstance(bv, (int, float)):
        d = bv - av
        sign = "+" if d >= 0 else ""
        return f"{sign}{d:.6g}"
    return "-"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--lob", default=str(ROOT / "MD" / "lob.csv"))
    p.add_argument("--trades", default=str(ROOT / "MD" / "trades.csv"))
    p.add_argument("--lob-rows", type=int, default=50_000)
    p.add_argument("--trade-rows", type=int, default=1_000_000)
    p.add_argument("--place-latency-us", type=int, default=1000)
    p.add_argument("--cancel-latency-us", type=int, default=1000)
    # Allow overriding the asymmetric kappas to study their effect.
    p.add_argument("--kappa-bid", type=float, default=0.0)
    p.add_argument("--kappa-ask", type=float, default=0.0)
    p.add_argument("--reference-price", default="microprice", choices=["microprice", "mid"])
    p.add_argument("--report-dir", default=None,
                   help="if set, write per-strategy reports under this dir")
    args = p.parse_args()

    print(f"[load] LOB    {args.lob} (nrows={args.lob_rows})")
    t0 = time.time()
    lob = load_lob(args.lob, nrows=args.lob_rows)
    print(f"[load]   {len(lob):,} snapshots in {time.time()-t0:.2f}s")
    print(f"[load] Trades {args.trades} (nrows={args.trade_rows})")
    t0 = time.time()
    trades = load_trades(args.trades, nrows=args.trade_rows)
    print(f"[load]   {len(trades):,} trades in {time.time()-t0:.2f}s")

    ts_min = int(lob["local_timestamp"].iloc[0])
    ts_max = int(lob["local_timestamp"].iloc[-1])
    mask = (trades["local_timestamp"] >= ts_min) & (trades["local_timestamp"] <= ts_max)
    trades = trades.loc[mask].reset_index(drop=True)
    print(f"[load]   {len(trades):,} trades after windowing")
    print(f"[span] mid: {lob['ask_p0'].iloc[0]:.7f} -> {lob['ask_p0'].iloc[-1]:.7f}")

    knobs = CommonKnobs()
    engine_cfg = EngineConfig(
        per_trade=False,
        place_latency_us=args.place_latency_us,
        cancel_latency_us=args.cancel_latency_us,
        mark_every=200,
    )

    report_dir = Path(args.report_dir) if args.report_dir else None
    if report_dir is not None:
        report_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    s1, _ = run_one(lob, trades, build_2008(knobs), engine_cfg, "AS-2008", report_dir)
    rows.append(s1)
    s2, _ = run_one(
        lob, trades,
        build_2018(knobs, args.kappa_bid, args.kappa_ask, args.reference_price),
        engine_cfg, f"AS-2018 ({args.reference_price})", report_dir,
    )
    rows.append(s2)

    print()
    print("=== comparison ===")
    print_table(rows)
    print()
    print("=== delta (AS-2018 vs AS-2008) ===")
    a, b = rows[0], rows[1]
    for k in ["final_equity", "final_inventory", "turnover", "fills", "buy_qty", "sell_qty"]:
        print(f"  {k:18s} {delta(a, b, k)}")


if __name__ == "__main__":
    main()
