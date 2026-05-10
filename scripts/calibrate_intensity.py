"""GLF (Guéant-Lehalle-Fernandez-Tapia) calibration of A and k.

Procedure (per the reference paper §3.3 and §6.2):

  1. Walk through trades. For each, compute delta = |trade.price - mid|
     using the most recent LOB snapshot.
  2. Bin deltas into buckets (default tick-sized).
  3. Empirical intensity per bucket:  lambda(delta) = count / window_seconds.
  4. Fit  ln(lambda) = ln(A) - k * delta  by OLS on bucket centres.

Outputs:
  * Prints the fitted A and k.
  * Optionally writes them into a YAML config file.

Usage:
  python scripts/calibrate_intensity.py \
      --lob lob.csv --trades trades.csv \
      --start_us 1722470400000000 --end_us 1722472200000000 \
      --tick_size 1e-7 --bins 30 --out configs/calibrated.yaml
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backtester.data import (LOB, TRADE, merged_event_stream)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--lob", default="lob.csv")
    p.add_argument("--trades", default="trades.csv")
    p.add_argument("--start_us", type=int, default=None)
    p.add_argument("--end_us", type=int, default=None)
    p.add_argument("--tick_size", type=float, default=1e-7)
    p.add_argument("--bins", type=int, default=30,
                   help="number of equal-width d bins (covers 1..bins ticks)")
    p.add_argument("--out", default=None,
                   help="path to write A,k as YAML (optional)")
    args = p.parse_args()

    last_mid: float | None = None
    deltas: list[float] = []
    n_trades = 0
    first_ts: int | None = None
    last_ts: int | None = None

    for ts_us, kind, payload in merged_event_stream(
        args.lob, args.trades, levels=1,
        start_us=args.start_us, end_us=args.end_us,
    ):
        if first_ts is None:
            first_ts = ts_us
        last_ts = ts_us
        if kind == LOB:
            if payload.bid_px.size and payload.ask_px.size:
                last_mid = 0.5 * (float(payload.bid_px[0])
                                  + float(payload.ask_px[0]))
        else:
            if last_mid is None:
                continue
            d = abs(payload.price - last_mid)
            if d > 0:
                deltas.append(d)
            n_trades += 1

    if not deltas or first_ts is None or last_ts is None:
        raise SystemExit("no data; check inputs and window")

    duration_sec = (last_ts - first_ts) / 1e6
    arr = np.asarray(deltas)
    print(f"[calib] window {duration_sec:.1f} s, {n_trades:,} trades, "
          f"{len(arr):,} non-zero d")
    print(f"[calib] d percentiles (ticks): "
          f"p50={np.median(arr)/args.tick_size:.2f}, "
          f"p90={np.percentile(arr,90)/args.tick_size:.2f}, "
          f"p99={np.percentile(arr,99)/args.tick_size:.2f}")

    # bucket on a tick grid up to args.bins ticks
    edges = np.arange(1, args.bins + 1) * args.tick_size
    centres = (edges[:-1] + edges[1:]) / 2
    counts, _ = np.histogram(arr, bins=edges)
    # rate per second per bucket
    rates = counts / duration_sec
    valid = rates > 0
    if valid.sum() < 3:
        raise SystemExit("not enough non-empty bins; widen window or bins")

    x = centres[valid]
    y = np.log(rates[valid])

    # OLS: y = ln A - k x
    A_mat = np.column_stack([np.ones_like(x), -x])
    coefs, *_ = np.linalg.lstsq(A_mat, y, rcond=None)
    ln_A, k = coefs
    A = float(np.exp(ln_A))
    k = float(k)

    print(f"[calib] fit:  ln(lam(d)) = {ln_A:.4f} - {k:.4g} * d")
    print(f"[calib] A = {A:.4f}   k = {k:.4f}")

    # AS optimal half-spread for various g:
    for gamma in (0.1, 1.0, 10.0, 100.0):
        # spread term only (ignore vol term for this report)
        spread_term = (1.0 / gamma) * np.log(1.0 + gamma / max(k, 1e-12))
        in_ticks = spread_term / args.tick_size
        print(f"[calib]   g={gamma:>6}: spread term = {spread_term:.3e} "
              f"({in_ticks:.2f} ticks)")

    if args.out:
        out_path = Path(args.out)
        out_path.write_text(
            "# GLF-calibrated intensity parameters\n"
            f"A: {A}\n"
            f"k: {k}\n"
            f"window_us: [{first_ts}, {last_ts}]\n"
            f"n_trades: {n_trades}\n"
        )
        print(f"[calib] wrote {out_path}")


if __name__ == "__main__":
    main()
