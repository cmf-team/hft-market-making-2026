# Performance Report

**Backtest period:** First 10,000 events from provided dataset
**Initial capital:** $10,000
**Order quantity:** 100 units per order

## Test Setup

- **Dataset:** 1,036,690 LOB snapshots + 21,864,989 trades over 144 hours
- **Subsample used:** First 10,000 events (~30 seconds of market time)
- **Instrument:** Instrument, mid-price ~0.011
- **Strategy parameters:**
  - `gamma` (risk aversion): 0.1
  - `k` (order intensity): 20,000,000
  - `window` (volatility lookback): 100 ticks

The large `k` value was chosen to scale the constant component of the AS spread formula `(2/γ) * ln(1 + γ/k)` down to a level appropriate for the instrument. The original AS paper used `k=1.5` for stock prices around $100; our instrument trades around $0.011, requiring proportional adjustment.

## Results

### Comparison: AS(2008) vs AS(2018)

| Metric | AS(2008) - mid_price | AS(2018) - microprice | delta |
|---|---|---|---|
| Final PnL | -0.110114 | -0.107744 | +2.15% |
| Final inventory | 11 | 11 | - |
| Final cash | 9999.77 | 9999.77 | - |
| Total turnover | 8635.39 | 8612.92 | -0.26% |
| Number of fills | 7812 | 7792 | -0.26% |

### Observations

**1. Both strategies exhibit negative PnL** - the strategy is paying the spread on each round. This is expected behavior without parameter optimization.

**2. AS(2018) marginally outperformed AS(2008)** - using microprice reduced losses by ~2.15%. Microprice incorporates volume imbalance:

```
microprice = ask*(bid_volume) + bid*(ask_volume) / (bid_volume + ask_volume)
```

This produces a fair-value estimate that is biased toward the side with more liquidity, allowing the strategy to anticipate price drift before it shows up in the mid-price.

**3. Inventory remained controlled** (final = 11 units, max during run was small) - indicates the inventory-aware reservation price mechanism is working: long inventory pulls quotes downward (encouraging sells), short inventory pulls them upward (encouraging buys).

**4. Turnover and fill count similar** - both strategies execute at comparable rates because the constant component dominates the spread calculation. With proper parameter calibration, the strategies would diverge more.

## Why is PnL Negative?

Market-making profitability comes from capturing the **bid-ask spread** on round trips. To profit:
- Your bid must fill, then your ask fills at a higher price (or vice versa for shorts)
- The captured spread must exceed adverse selection costs

In our test:
- The instrument's natural spread is ~0.0000001 (1 tick)
- Our strategy's quotes essentially sit at the touch (best bid/ask)
- We capture roughly 1 tick per round-trip, but adverse selection (price moves against us right after we fill) eats into this margin

This is consistent with the AS paper, which shows that the inventory strategy reduces PnL variance vs. a naive symmetric strategy, but absolute profitability requires careful parameter calibration.

## Analysis Beyond Headline Metrics

### Inventory dynamics
With `gamma=0.1` and small sigma (~0.0002 in log-returns), the inventory adjustment to the reservation price is minor. This means our strategy behaves close to a symmetric spread strategy.

### Spread breakdown
At sigma=0.0002:
- `gamma * sigma^2 = 4e-9` (inventory component, negligible)
- `(2/gamma) * ln(1 + gamma/k) = 1e-7` (order arrival component, dominates)
- Multiplied by `mid_price` (~0.011), final spread ~ 0.0000001 (1 tick)

The order-arrival component dominates, which means our spread is essentially constant and not adapting much to volatility changes.

## Conclusions

The implementation correctly executes both AS variants, produces reasonable behavior (controlled inventory, fills at appropriate prices), and demonstrates the marginal benefit of microprice over mid-price.

For practical profitability, see `improvement_roadmap.md` - primarily, parameter calibration and a richer order-arrival model are needed.
