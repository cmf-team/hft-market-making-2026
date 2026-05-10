# HFT backtesting engine

Small Python backtester that replays historical limit order book snapshots and a trade tape, runs two market-making strategies (Avellaneda–Stoikov baseline and a microprice-enhanced variant), and writes a short performance summary.


## Quick start

Requires Python 3 and `pandas`.

```bash
pip install pandas
python main.py
```
It is also necessary to add the files `lob.csv` and `trades.csv` to the project. They are not included in the project folder due to the 100 MB limit for the final file that can be uploaded to the application form for the educational program

Edit `backtest_config.json` for paths, horizons, execution fees, latency, and strategy parameters.

**Generated output.** The script prints metrics to the console and writes `performance_report.md`. That file is in `.gitignore` so experiment output stays local and is not added to the repository.

**Tests.**

```bash
python -m unittest -v
```

---

## Scope

Entry-level quantitative backtest for LOB replay and maker-style strategy evaluation against `lob.csv` and `trades.csv`.

## Implemented components

- LOB replay from `lob.csv`
- Trade tape replay from `trades.csv`
- Limit order placement and cancellation every simulation step (cancel/replace)
- Crossing-based fills
- Optional partial fills using top-of-book size and tape flow
- Maker and taker fee model (basis points)
- Quote latency modeled as delayed LOB snapshots in event steps
- Queue priority approximated with `queue_fill_ratio`
- Metrics: PnL, inventory, turnover, fill count, max drawdown
- Strategies: Avellaneda–Stoikov (2008) baseline; enhanced variant with microprice skew

## Architecture

`data_loader.py` - load and preprocess LOB and trades  
`strategy.py` - quote logic for both strategies  
`engine.py` - simulation loop, orders, fills, equity path  
`metrics.py` - summaries after a run  
`main.py` - load config, run experiments, write report  
`backtest_config.json` - runtime parameters  
`test_backtester.py` - smoke tests

## Execution assumptions

- Orders are limit orders.
- Each LOB row triggers cancel/replace of working quotes.
- A fill is allowed when the market crosses the quote. Buy side when best ask is at or below the bid quote; sell side when best bid is at or above the ask quote.
- Partial fill size is bounded by L1 liquidity, remaining order size, and `queue_fill_ratio`.
- Fees use maker/taker bps from config.
- Latency shifts which LOB snapshot is used for the cross check.
- True queue position is not simulated; `queue_fill_ratio` is a coarse stand-in.
