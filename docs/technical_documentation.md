# Technical Documentation

## Scope

This project is a Python MVP backtester for market-making experiments on historical top-of-book data. It replays normalized LOB updates, maintains user limit orders, applies a crossing-based execution rule, computes strategy quotes, and records portfolio metrics.

The implementation is intentionally compact and testable. It models the behavior required for assignment experiments, but it is not a production exchange simulator.

## Architecture

### `domain_types.py`

Defines shared domain objects:

- `Side`: `BUY` or `SELL`.
- `OrderStatus`: `ACTIVE`, `FILLED`, or `CANCELLED`.
- `Order`: user limit order.
- `Trade`: executed fill.
- `LOBUpdate`: best bid/ask snapshot with displayed sizes.

### `data_feed.py`

Loads CSV or ZIP market data, resolves common column names, validates top-of-book values, sorts by timestamp when available, and yields `LOBUpdate` objects.

Required canonical fields:

- `bid_price`
- `ask_price`
- `bid_size`
- `ask_size`

Optional field:

- `timestamp`

For the supplied dataset, the loader maps:

```text
local_timestamp  -> timestamp
bids[0].price    -> bid_price
asks[0].price    -> ask_price
bids[0].amount   -> bid_size
asks[0].amount   -> ask_size
```

Rows are discarded when prices/sizes are malformed, the spread is locked/crossed, or total displayed size is non-positive.

### `matching_engine.py`

Maintains active user orders and fills them against each incoming top-of-book update.

Fill rules:

```text
BUY fills if market_ask <= order_price
SELL fills if market_bid >= order_price
```

The engine supports:

- placing limit orders,
- cancelling active orders,
- returning active orders,
- processing the next LOB tick.

Current simplifications:

- orders fill fully,
- no queue position,
- no partial fills,
- no exchange-side depth depletion,
- no fees,
- no latency,
- trades execute at the user's limit price.

### `backtest_engine.py`

Coordinates the simulation:

1. Read the next `LOBUpdate`.
2. Process fills for resting user orders.
3. Update cash, inventory, turnover, and trade log.
4. Mark portfolio value to the current mid price.
5. Ask the strategy for new bid/ask quotes.
6. Cancel previous active quotes.
7. Place the new quote pair.

New quotes are placed after the current tick is processed, so an order cannot fill on the same tick on which it was placed.

### `strategy.py`

Implements Avellaneda-Stoikov quoting with a microprice-adjusted reference price. The strategy receives current LOB state, current inventory, and remaining time, then returns target bid/ask prices.

### `microprice_calibrator.py`

Calibrates expected future mid-price adjustment from spread and imbalance states. It builds a finite state model from historical top-of-book transitions and solves for expected adjustment values.

### `performance_tracker.py`

Tracks:

- cash,
- inventory,
- turnover,
- trade log,
- mark-to-market equity curve,
- final PnL,
- max drawdown,
- mean inventory,
- max absolute inventory.

PnL is marked as:

```text
pnl = cash + inventory * mid_price
```

## CLI

`run_lob_backtest.py` is the experiment entry point.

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

Arguments:

- `--data`: LOB CSV path.
- `--calibration-rows`: rows used to fit the microprice model.
- `--backtest-rows`: rows used for simulation after the calibration window.
- `--order-size`: quantity per quote.
- `--gamma`: inventory risk aversion parameter.
- `--k`: order-arrival/liquidity parameter. If omitted, defaults to `1 / tick_size`.
- `--T`: strategy horizon.
- `--output-dir`: optional directory for result artifacts.

## Output Files

When `--output-dir` is provided:

- `summary.json`: configuration and aggregate metrics.
- `equity_curve.csv`: timestamp, prices, cash, inventory, turnover, PnL.
- `trade_log.csv`: timestamp, order id, side, price, quantity, notional.

## Testing

Run:

```bash
pytest -q
```

Current coverage includes:

- data schema inference,
- invalid row filtering,
- chronological ordering,
- order crossing and cancellation,
- backtest loop order of operations,
- PnL/inventory/turnover accounting,
- Avellaneda-Stoikov formula checks,
- microprice calibration state behavior.

## Known Engineering Limitations

- Simulation is top-of-book only.
- The matching engine does not consume displayed volume.
- Partial fills are not implemented.
- No explicit inventory limits are enforced.
- No transaction costs or rebates are modeled.
- No latency or queue priority is modeled.
- The current CLI uses command-line parameters rather than a separate config file.
