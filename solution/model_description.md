# Model Description: Avellaneda-Stoikov

## Background

The Avellaneda-Stoikov (AS) model, introduced in *"High-frequency trading in a limit order book"* (Avellaneda & Stoikov, 2008), provides an optimal market-making strategy that balances:

- **Inventory risk** - exposure to mid-price movement on accumulated position
- **Execution risk** - risk of not getting filled if quotes are too far from the market
- **Adverse selection** - informed traders picking off stale quotes

The strategy derives optimal bid/ask quotes from a stochastic control problem with exponential utility.

## Core Assumptions

1. The mid-price follows arithmetic Brownian motion: `dS = σ dW`
2. Market orders arrive as Poisson processes with rates depending on the distance from mid-price
3. The market maker has exponential utility (risk aversion `γ`)
4. Order arrival intensity decays exponentially with distance: `λ(δ) = A·exp(-k·δ)`

## Reservation Price

The market maker's "indifference price" - the subjective fair value adjusted for inventory:

```
r(s, q, t) = s − q · γ · σ² · (T − t)
```

**In our stationary version (T-t = 1):**

```
r = mid · (1 − q · γ · σ²)
```

**Interpretation:**
- `q > 0` (long inventory) → `r < mid` → we want to sell, so we lower our reference price
- `q < 0` (short inventory) → `r > mid` → we want to buy, so we raise our reference price
- `q = 0` → `r = mid`

The mechanism naturally reduces inventory: if you accumulate too much, your bid drops (less likely to buy more) and your ask drops (more likely to sell).

## Optimal Spread

The half-width of the spread around the reservation price:

```
δ_a + δ_b = γ · σ² · (T − t) + (2/γ) · ln(1 + γ/k)
```

**In our scaled implementation:**

```
spread = [γ · σ² + (2/γ) · ln(1 + γ/k)] · mid
```

We multiply by `mid` to convert from a relative spread to an absolute price spread, making the formula scale-invariant across instruments with different price levels.

**Decomposition:**

The spread has two components:

1. **Inventory component:** `γ · σ²` - increases with risk aversion and volatility. Wider spreads protect against price moves on inventory.

2. **Order-arrival component:** `(2/γ) · ln(1 + γ/k)` - depends on how easily orders arrive. Higher `k` means orders arrive easily (intensity decays slowly with distance), allowing tighter spreads.

## Final Quotes

```
bid = r − spread / 2
ask = r + spread / 2
```

Note that the spread is symmetric around the reservation price `r`, NOT around mid_price. The asymmetry comes from `r` shifting based on inventory.

## AS(2018) Extension: Microprice

The 2018 extension (Stoikov, "The Microprice: A High-Frequency Estimator of Future Prices") replaces `mid_price` with `microprice` as the fair-value estimate.

**Microprice formula:**

```
microprice = ask · (bid_volume / total_volume)
           + bid · (ask_volume / total_volume)
```

where `total_volume = bid_volume + ask_volume` at the best levels.

**Why it works:**

When the bid has more volume than the ask, it suggests buying pressure is being absorbed, and the next price move is more likely upward. The microprice is biased toward the ask side (the thinner side), giving an early signal of price drift.

In our implementation, this is a flag (`use_microprice=True`) that swaps the reference price used for both:
- Adding to the price history for sigma estimation
- Calculating the reservation price `r`

## Parameter Selection

The AS model has three free parameters:

| Parameter | Meaning | Effect of increase |
|---|---|---|
| `γ` | Risk aversion | Tighter inventory control, wider spreads |
| `k` | Order arrival intensity decay | Tighter spreads (easier fills) |
| `window` | Volatility lookback | Smoother sigma, slower adaptation |

For our dataset (price ~0.011), we used `gamma=0.1`, `k=20,000,000`, `window=100`. The large `k` is necessary because the original `k=1.5` from the paper was calibrated for stock prices ~$100; without scaling, the constant component of the spread dominates and produces unreasonably wide quotes.

## Volatility Estimation

We estimate `σ` from log-returns:

```
σ = std(log(P[t]) − log(P[t-1])) over last `window` ticks
```

This is **scale-invariant**: log-returns of a $100 stock and a $0.011 token are comparable in magnitude, allowing the same `gamma` to work across instruments after the spread is multiplied by `mid`.

## Summary

The implemented strategy is the closed-form approximation derived in section 3.2 of the paper, using:
- The "frozen inventory" reservation price (Section 2.2)
- The asymmetric exponential arrival intensity (Section 2.5)
- The first-order asymptotic expansion in `q` (Section 3.2)

This is the standard formulation used in industry implementations.
