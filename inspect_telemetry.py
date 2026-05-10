"""Quick AS-strategy telemetry sanity check.

Runs a tiny AS backtest and prints the first few snapshots' computed
quotes alongside mid/sigma/inventory, so we can verify the model behaves
sensibly (reservation skews with inventory, half-spread > 0, etc).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backtester import BacktestEngine, load_lob, load_trades
from backtester.engine import EngineConfig
from strategies.avellaneda_stoikov import AvellanedaStoikov, ASParams


def main() -> None:
    lob = load_lob(str(ROOT / "MD" / "lob.csv"), nrows=3000)
    trades = load_trades(str(ROOT / "MD" / "trades.csv"), nrows=100_000)
    ts_min = int(lob["local_timestamp"].iloc[0])
    ts_max = int(lob["local_timestamp"].iloc[-1])
    mask = (trades["local_timestamp"] >= ts_min) & (trades["local_timestamp"] <= ts_max)
    trades = trades.loc[mask].reset_index(drop=True)

    p = ASParams(
        gamma=1.0,
        kappa=5_000_000.0,
        order_qty=1000.0,
        tick_size=1e-7,
        max_inventory=50_000,
        vol_min_samples=32,
    )
    strat = AvellanedaStoikov(p)
    engine = BacktestEngine(lob, trades, strat, EngineConfig(
        place_latency_us=1000, cancel_latency_us=1000,
    ))
    s = engine.run()
    print("summary:", s)

    t = strat.telemetry
    print(f"\ntelemetry rows: {len(t.ts)}")
    print(f"mid range:        {min(t.mid):.7f} .. {max(t.mid):.7f}")
    print(f"sigma_logret avg: {sum(t.sigma)/len(t.sigma):.3e}")
    print(f"tau (sec) min:    {min(t.tau)/1e6:.0f}  max: {max(t.tau)/1e6:.0f}")
    print(f"reservation-mid spread (ticks):")
    res_skew = [(r - m) / 1e-7 for r, m in zip(t.reservation, t.mid)]
    print(f"  min={min(res_skew):.1f}  max={max(res_skew):.1f}  "
          f"|mean|={sum(abs(x) for x in res_skew)/len(res_skew):.2f}")
    print(f"half-spread (ticks): "
          f"min={min(t.half_spread)/1e-7:.1f}  "
          f"max={max(t.half_spread)/1e-7:.1f}  "
          f"mean={sum(t.half_spread)/len(t.half_spread)/1e-7:.1f}")
    print(f"inventory range: {min(t.inventory):.0f} .. {max(t.inventory):.0f}")

    print("\nFirst 8 snapshots:")
    print(f"  {'mid':>10s}  {'sigma':>9s}  {'inv':>6s}  {'res-mid':>9s}  {'hs(tk)':>7s}  {'bid':>10s}  {'ask':>10s}")
    for i in range(min(8, len(t.ts))):
        print(f"  {t.mid[i]:.7f}  {t.sigma[i]:.3e}  {t.inventory[i]:>6.0f}  "
              f"{(t.reservation[i] - t.mid[i])/1e-7:>9.2f}  "
              f"{t.half_spread[i]/1e-7:>7.1f}  "
              f"{t.bid[i]:.7f}  {t.ask[i]:.7f}")


if __name__ == "__main__":
    main()
