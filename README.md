# HFT Backtesting Engine

Python backtesting engine for replaying historical limit order book data and evaluating market-making strategies. The implementation targets the assignment requirements: top-of-book LOB replay, limit order placement/cancellation, crossing-based execution, basic performance metrics, Avellaneda-Stoikov quoting, and a microprice-enhanced extension.

## Features

- Event-driven historical LOB replay from CSV or ZIP input.
- Top-of-book limit order simulation with active order tracking.
- Limit order placement and cancellation.
- Execution when the market crosses a resting order level.
- Full-fill execution model.
- Performance metrics: PnL, cash, inventory, turnover, trade count, drawdown.
- Avellaneda-Stoikov 2008 inventory-aware quoting.
- Microprice adjustment using an offline Stoikov-style Markov calibration.
- Uses local market data under `MD/` when available. The full supplied CSV files are intentionally not tracked because they exceed GitHub file-size limits.
- Sample simulation outputs under `reports/lob_sample/`.
- Unit tests for feed loading, matching, backtest orchestration, strategy logic, calibration, and metrics.

## Project Structure

```text
.
├── backtest_engine.py          # Event-driven simulation loop
├── matching_engine.py          # User order placement, cancellation, and fills
├── strategy.py                 # Avellaneda-Stoikov strategy with microprice adjustment
├── microprice_calibrator.py    # Offline microprice calibration
├── data_feed.py                # CSV/ZIP market data normalization and validation
├── performance_tracker.py      # PnL, inventory, turnover, equity curve, trade log
├── domain_types.py             # Shared domain dataclasses and enums
├── run_lob_backtest.py         # CLI entry point for experiments
├── reports/lob_sample/         # Example output files
├── tests/                      # Unit tests
└── docs/                       # Technical documentation and results
```

## Setup

Use Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install numpy pandas pytest
```

## Run Tests

```bash
pytest -q
```

Expected result for the current repository:

```text
35 passed
```

## Run a Backtest

Default run, after placing the supplied LOB CSV at `MD/lob.csv`:

```bash
python run_lob_backtest.py
```

Run with explicit parameters and output files:

```bash
python run_lob_backtest.py \
  --data MD/lob.csv \
  --calibration-rows 50000 \
  --backtest-rows 100000 \
  --order-size 1000 \
  --gamma 0.1 \
  --T 1.0 \
  --output-dir reports/lob_sample
```

The command writes:

- `summary.json`: run configuration and aggregate metrics.
- `equity_curve.csv`: marked portfolio state by tick.
- `trade_log.csv`: executed fills.

## Data

The full assignment dataset should be downloaded separately from the provided Google Drive link and placed locally as `MD/lob.csv`. The `MD/` directory is ignored by git because the full CSV files are too large for normal GitHub submission.

The loader uses level-one fields from the full LOB snapshot:

- `local_timestamp`
- `bids[0].price`
- `bids[0].amount`
- `asks[0].price`
- `asks[0].amount`

Additional book levels may be present in the input file, but this implementation currently simulates execution from the best bid/ask only.

## Execution Assumption

Execution follows the assignment assumption:

- A BUY limit order fills when the next market ask is less than or equal to the order price.
- A SELL limit order fills when the next market bid is greater than or equal to the order price.

Trades are recorded at the user's limit price. Partial fills, exchange queue position, fees, latency, and market impact are not modeled in this MVP.

## Strategy

The strategy computes Avellaneda-Stoikov quotes around a microprice-adjusted reference price:

```text
reservation_price = microprice - inventory * gamma * sigma^2 * time_left
half_spread = 0.5 * gamma * sigma^2 * time_left + log(1 + gamma / k) / gamma
bid = reservation_price - half_spread
ask = reservation_price + half_spread
```

The microprice adjustment is calibrated offline from spread and order-book imbalance states. See [docs/model_description.md](docs/model_description.md) for details.

## Current Sample Result

The existing sample report in `reports/lob_sample/summary.json` was generated locally on `MD/lob.csv` using:

- `calibration_rows = 50000`
- `backtest_rows = 100000`
- `order_size = 1000`
- `gamma = 0.1`

Key metrics:

```text
final_pnl:        -174.19718485862404
final_inventory:  -410000.0
turnover:          880421.3678244733
trade_count:       85516
max_drawdown:      175.85190292672291
```

See [docs/performance_report.md](docs/performance_report.md) for interpretation and known limitations.

## Documentation

- [Technical documentation](docs/technical_documentation.md)
- [Model description](docs/model_description.md)
- [Performance report](docs/performance_report.md)
- [Improvement roadmap](docs/roadmap.md)
