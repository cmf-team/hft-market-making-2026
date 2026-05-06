# Improvement Roadmap

This document outlines prioritized next steps for both the backtester engine and the AS strategy, based on observations from initial experiments.

## Strategy Improvements

### 1. Parameter Calibration 

**Problem:** Current `gamma=0.1`, `k=20,000,000` are hand-tuned. Both strategies show negative PnL.

**Approach:**
- Run grid search over `(gamma, k)` on a training subsample
- Score by Sharpe ratio of PnL, not raw PnL (variance matters as much as mean)
- Out-of-sample validation on a held-out segment
- Walk-forward optimization for non-stationary markets

### 2. Adaptive `k` (AS 2018 extension, full version)

**Problem:** We use a fixed `k`, but real order arrival intensity changes over time.

**Approach:**
- Track empirical fill rate at different distances from mid
- Fit `λ(δ) = A·exp(-k·δ)` over rolling window
- Update `k` every N ticks

### 3. Order Flow Imbalance (OFI) features

**Problem:** AS treats buy/sell flow symmetrically. In practice, flow asymmetry predicts short-term price drift.

**Approach:**
- Compute OFI from trades data (which is currently ignored)
- Skew quotes asymmetrically: shift both bid and ask in the direction of expected drift
- Combine with microprice for richer fair-value estimate

### 4. Position Limits and Hard Stops

**Problem:** No hard limits on inventory - relying purely on the reservation price mechanism.

**Approach:**
- Hard limit: `|inventory| <= max_position`
- When at limit, only quote the direction that reduces inventory
- Daily PnL stop-loss to prevent runaway losses

### 5. Variable Order Sizes

**Problem:** Fixed `quantity=100` regardless of confidence or volatility.

**Approach:**
- Scale order size inversely with volatility
- Larger quotes when confidence is high (low recent fill rate at the touch)
- Per-side sizing based on inventory (larger fills on the inventory-reducing side)

### 6. Multiple Quote Levels

**Problem:** Currently only one bid and one ask. Real market makers ladder quotes.

**Approach:**
- Place multiple bids at decreasing prices and increasing sizes
- Same for asks
- Captures more flow at the cost of more inventory risk

## Engine Improvements

### 1. Performance Optimization 

**Problem:** ~6,500 events/second is too slow for production use. The full dataset (23M events) would take ~hours.

**Bottleneck:** `pd.Series` creation per row in `DataFeed.__iter__`.

**Approach:**
- Replace `pd.Series` row access with raw numpy array indexing
- Pre-extract typed numpy arrays for each LOB column
- Build `LOBSnapshot` directly from arrays without pandas
- Expected speedup: 50-100x

Alternative: use Cython or numba for the hot path; or rewrite the DataFeed in C++ with Python bindings.

### 2. Realistic Execution Model

**Problem:** Current model assumes liquidity refreshes every tick; consumed volume not tracked.

**Approach:**
- Track resting volume on each book level across snapshots
- When our limit order would be matched, check FIFO position
- Account for queue position: orders placed at the same price as existing orders execute later

### 3. Latency Modeling

**Problem:** Strategy quotes are placed instantly. Real systems have latency.

**Approach:**
- Add configurable `latency_us` (microseconds)
- Strategy decisions made at tick `t` are placed at tick `t + latency`
- Accept/reject orders based on whether the snapshot has changed

### 4. Trade Stream Integration

**Problem:** `trades.csv` is loaded but not used in the backtester.

**Approach:**
- Use trades to estimate order flow imbalance
- Use trade size distribution to estimate `k` empirically
- Use trades to validate fills (cross-check our hypothetical fills against real ones)

### 5. Persistence Across Snapshots

**Problem:** Currently we cancel and re-place orders on every LOB tick - overkill if quotes haven't changed.

**Approach:**
- Diff old quotes vs new quotes
- Only cancel/place if change exceeds a threshold (e.g., one tick)
- Reduces order cancellation rate (often penalized by exchanges)

### 6. Configuration System

**Problem:** Parameters hardcoded in scripts.

**Approach:**
- YAML config file for all parameters (data paths, strategy params, risk limits)
- CLI for running specific configs
- Versioned configs alongside experiment results

## Reporting Improvements

### 1. Standard Risk Metrics

Currently reporting only basic metrics. Add:
- **Sharpe ratio**: `mean(returns) / std(returns) * sqrt(annualization_factor)`
- **Max drawdown**: largest peak-to-trough decline
- **Sortino ratio**: like Sharpe but using downside deviation
- **Information ratio** vs. benchmark (e.g., naive symmetric strategy)

### 2. Live Visualization

Real-time PnL chart, inventory chart, and quote ladder during backtest run.

### 3. Strategy Diagnostics

For debugging:
- Histogram of fill prices vs. mid_price (adverse selection indicator)
- Fill rate per side over time
- Time-in-position distribution

## Priority Order

1. **Performance optimization** - unlock full-dataset backtests (engine)
2. **Parameter calibration** - get to positive PnL (strategy)
3. **Standard risk metrics** - Sharpe, drawdown (reporting)
4. **Adaptive k + OFI features** - strategy v2 (strategy)
5. **Realistic execution model** - queue position (engine)
6. Everything else.

## Long-Term Updates

The current implementation is a clean educational baseline. A production system would need:

- **Live trading bridge** - connect to exchange WebSocket and REST APIs
- **Risk system** - position limits, kill switches, real-time monitoring
- **Strategy ensemble** - multiple AS variants + alternative strategies (Glosten-Milgrom, Cartea-Jaimungal) running in parallel
- **Machine learning layer** - learn `gamma` and `k` from data, predict short-term price moves
- **Multi-instrument support** - correlated quoting across related pairs
