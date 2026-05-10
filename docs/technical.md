# Backtester — Technical Documentation

## Goal

Replay historical limit-order-book (LOB) snapshots and aggressor-side trade
prints, simulate a market-making strategy that posts and cancels limit
orders, and produce a fair performance report (PnL, inventory, turnover,
risk-adjusted metrics).

## High-level architecture

```
┌──────────────────┐    ┌──────────────────────┐    ┌────────────┐
│ data.py          │───►│ engine.py             │───►│ metrics.py │
│  iter_lob        │    │  BacktestEngine.run() │    │            │
│  iter_trades     │    │  ├─ LOBState.update   │    │            │
│  merged_event_…  │    │  ├─ MatchingEngine    │    │            │
└──────────────────┘    │  └─ Strategy callback │    │            │
                        └──────────────────────┘    └────────────┘
```

The engine consumes a single time-ordered iterator of events. Each event
is either a snapshot update (`LOBEvent`) or a trade print (`TradeEvent`).
At each step the engine:

1. Updates `LOBState` (snapshot) or processes the trade.
2. Runs the matching engine against the new state to fill any of the
   strategy's resting orders that are now in the money.
3. Calls the strategy's `on_lob` / `on_trade` hook to obtain a list of
   `Action` objects (place / cancel / cancel_all / cancel_side).
4. Applies actions: places new resting orders or cancels existing ones.
5. Records `(ts, mid, microprice, inventory, cash, equity)` at a fixed
   wall-clock cadence (default 1 s) so we can produce a tractable
   equity curve without storing every event.

## Data layer (`backtester/data.py`)

The dataset is large (~1 M LOB rows × 25 levels and ~22 M trades, ~2 GB
on disk total). To keep memory bounded we read both files with
`pd.read_csv(chunksize=…)` and stream rows one at a time. We only load
the first `levels` (default 5) levels of the book.

`merged_event_stream(...)` does a streaming time-merge of the two
iterators. Tie-break: a snapshot at time `t` is emitted before a trade
at time `t` (the book updates first, then is matched against).

`resampled_event_stream(...)` (used when `engine.bar_us` is set,
default 100 000 µs) aggregates the merged stream into fixed-width
bars: per bar, one forward-filled LOB snapshot at the bar boundary
plus up to two synthetic trade events (one per side) carrying the bar's
total volume at the per-side VWAP. The resampling step matches the
methodology in the reference paper and removes sub-bar adverse
selection.

Both files use a `local_timestamp` column in microseconds since epoch.
The sample window in `configs/default.yaml` is the first 30 minutes of
the dataset; users can pass `--start_us` / `--end_us` to slice.

## Order book + matching (`backtester/orderbook.py`)

`LOBState` is a thin numpy-backed holder of the latest snapshot plus a
few convenience properties:

* `best_bid`, `best_ask`, `mid`
* `microprice = (B·ask + A·bid) / (A + B)` where `A`, `B` are the
  level-1 sizes.
* `depth_at_or_better(side, price)` — used for queue-position estimation.

`MatchingEngine` keeps a list of the strategy's `OwnOrder` objects.
Two interfaces fill them:

* `on_snapshot(lob)` — sweeps the book against resting orders. A bid
  resting at `p` fills if `best_ask <= p` after the update. The whole
  resting size is filled (the level was crossed in the snapshot, which
  by construction means an aggressor consumed it). This satisfies the
  spec's *"execution occurs when the market price crosses the order
  level."*

* `on_trade(trade, lob)` — handles trade-driven fills. A `sell`
  aggressor printing `qty` at price `p` fills resting bids with price
  `>= p`, in price-then-time priority. Two queue models are supported:

  * `strict` (default) — when the order is placed, it is enqueued at
    the back of its level. Incoming aggressor volume must first
    exhaust the depth that was *ahead* of us before consuming our
    qty. This is realistic but pessimistic.
  * `optimistic` — own orders sit at the front of the queue and any
    crossing trade fills them up to `min(remaining_qty, trade.qty)`.

Partial fills are supported in both models.

The engine also enforces a self-cross guard: a `place` action whose
price would already be marketable (bid `>=` best_ask, ask `<=` best_bid)
is dropped — these would be effectively market orders and would blow PnL.

## Engine (`backtester/engine.py`)

`BacktestEngine.run()` returns a `BacktestResult` containing:

| Field | Description |
|---|---|
| `times_us`     | sampled wall-clock timestamps (µs) |
| `mid`          | sampled mid price |
| `microprice`   | sampled microprice |
| `inventory`    | net position (base units) |
| `cash`         | running cash balance (price × qty) |
| `equity`       | mark-to-mid equity = cash + inventory · mid |
| `turnover`     | cumulative |notional| traded |
| `fills`        | every `Fill` (oid, side, price, qty, ts) |

Equity is marked to **mid** rather than micro/best so that microprice
strategies are not artificially advantaged.

## Metrics (`backtester/metrics.py`)

* **PnL**: `equity[-1] - equity[0]`.
* **Inventory**: final, max-absolute, std (the lower, the safer).
* **Turnover**: cumulative notional traded.
* **PnL per turnover (bps)**: `1e4 * PnL / turnover` — a unit-free
  measure of edge per unit of capital deployed.
* **Annualised Sharpe**: `mean(Δequity) / std(Δequity) * √(seconds_per_year / dt_sample)`.
  Computed on the equity series sampled at the engine's record cadence.
* **Max drawdown**: `min(equity - cummax(equity))`.

## Reproducing the report

```sh
python run_backtest.py --config configs/default.yaml --strategy AS-2008      --tag as2008
python run_backtest.py --config configs/default.yaml --strategy AS-Microprice --tag asmicro
python make_report.py
```

Outputs land in `results/<tag>/` and `results/report/`.

## Caveats / explicit assumptions

* **No latency.** A strategy decision at time `t` is acted on at `t`.
  Queue-model `strict` partly compensates for this.
* **Fees / rebates.** Modelled via `BacktestConfig.fee_bps` (default 0).
  Negative values represent maker rebates. Applied per fill in
  `_ingest_fills` as `cash -= fee_bps · 1e-4 · notional`.
* **Single venue**, single instrument.
* **Snapshot-driven matching** can be optimistic if the data feed
  drops trades that occurred between snapshots — `strict` queue mode
  with our "back-of-queue" assumption is the main mitigation.
* **No self-impact.** Our orders are not added to the visible book; we
  do not affect the next snapshot. Reasonable when our size is small
  vs. resting depth (default `order_size = 5000` vs ~1e5 at L1).
* **Mark-to-mid**, not VWAP-of-liquidation. Open inventory at the end
  of the run is valued at last mid; a more conservative valuation
  would walk the book.
