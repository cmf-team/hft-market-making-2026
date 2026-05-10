# CMF HFT Market-Making Backtester (Python)

Python implementation of the CMF Advanced Quantitative Analytics 2026
entrance task: an event-driven LOB backtester and two market-making
strategies (Avellaneda–Stoikov 2008 and the 2018 microprice extension).

Full architectural and performance write-up: [REPORT.md](REPORT.md).

## Layout

```
.
├── backtester/                  # engine library
│   ├── data.py                  # CSV loaders + merged event stream
│   ├── book.py                  # numpy-backed snapshot view
│   ├── orders.py                # Order, OrderManager, latency-aware lifecycle
│   ├── matching.py              # price-cross matching (scalar + vectorised)
│   ├── volatility.py            # rolling log-return std estimator
│   ├── metrics.py               # cash, inventory, turnover, equity
│   ├── strategy.py              # Strategy base + Context
│   ├── engine.py                # event loop (per-trade and batched modes)
│   └── reporting.py             # derived metrics + matplotlib plots
├── strategies/
│   ├── naive_mm.py              # fixed-spread MM (smoke tests)
│   ├── avellaneda_stoikov.py    # AS-2008
│   └── avellaneda_stoikov_2018.py  # microprice + asymmetric kappa
├── configs/
│   ├── as_default.yaml
│   └── as2018_default.yaml
├── run_backtest.py              # single-strategy runner
├── compare.py                   # A/B AS-2008 vs AS-2018 on identical data
├── inspect_telemetry.py         # AS quote sanity check
├── reports/                     # generated per-run artifacts (committed)
└── REPORT.md                    # full technical report
```

## Requirements

- Python 3.10+
- `numpy`, `pandas`, `matplotlib`
- `pyyaml` (optional — `run_backtest.py` ships with a minimal fallback parser)

```bash
pip install numpy pandas matplotlib pyyaml
```

## Data

The configs reference market data under `MD/`:

```
MD/lob.csv      # LOB snapshots, top 25 levels per side
MD/trades.csv   # public trades (side, price, amount)
```

`MD/` is gitignored — drop the supplied dataset there before running, or
override paths in the config (`data.lob_path`, `data.trades_path`).

## Run

Single backtest:

```bash
python run_backtest.py --config configs/as_default.yaml
python run_backtest.py --config configs/as2018_default.yaml
```

Smoke test with the trivial fixed-spread MM:

```bash
python run_backtest.py --strategy naive
```

A/B comparison of AS-2008 vs AS-2018 on identical data:

```bash
python compare.py
```

Quote-shape sanity check:

```bash
python inspect_telemetry.py
```

## Reports

Each run writes to `reports/<tag>/`:

- `summary.json` — final metrics (PnL, turnover, max inventory, fills, …)
- `equity.png`, `inventory.png`, `quotes.png` — diagnostic plots
- `events.csv` — per-fill trace

Pre-computed runs from the supplied dataset are checked into [reports/](reports/).

## License

MIT (inherited from the upstream `cmf-team/hft-market-making-2026` repo).
