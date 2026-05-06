# Market-Making Backtester

Backtesting engine and Avellaneda-Stoikov market-making strategy implementation.

## Project Structure

```
.
├── dataloader.py              # CSV loading + DataFeed iterator
├── order.py                   # Order, Fill, OrderSide, OrderStatus
├── order_book.py              # Strategy's order management + execution
├── portfolio.py               # Cash, inventory, PnL, turnover
├── strategy.py                # Avellaneda-Stoikov (2008 + 2018)
├── backtester.py              # Main event loop
├── backtest_demo.ipynb        # Jupyter notebook with experiments
│
├── technical_documentation.md # Architecture and code reference
├── model_description.md       # Mathematical description of AS
├── performance_report.md      # Experiment results and analysis
├── improvement_roadmap.md     # Future work
└── README.md                  # This file
```

## Quick Start

Open `backtest_demo.ipynb` in Jupyter for interactive exploration.

## Documentation

- **`technical_documentation.md`** - system architecture, module reference, usage examples
- **`model_description.md`** - math behind Avellaneda-Stoikov and the 2018 microprice extension
- **`performance_report.md`** - backtest results comparing AS(2008) vs AS(2018)
- **`improvement_roadmap.md`** - prioritized list of future enhancements

## Requirements

- Python 3.10+
- numpy
- pandas
- matplotlib (for notebook only)

## Dataset Format

Place `lob.csv` and `trades.csv` in `MD/` directory.

**lob.csv columns:** `local_timestamp, asks[0..24].price, asks[0..24].amount, bids[0..24].price, bids[0..24].amount`

**trades.csv columns:** `local_timestamp, side, price, amount`
