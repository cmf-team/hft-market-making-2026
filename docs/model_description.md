# Model Description

## Baseline: Avellaneda-Stoikov 2008

The strategy follows the Avellaneda-Stoikov market-making framework. It shifts quotes according to current inventory and widens quotes according to risk and liquidity parameters.

The reservation price is:

```text
r = s - q * gamma * sigma^2 * tau
```

where:

- `s` is the reference price,
- `q` is current inventory,
- `gamma` is risk aversion,
- `sigma` is event-time mid-price volatility,
- `tau` is remaining time.

The half spread is:

```text
delta = 0.5 * gamma * sigma^2 * tau + log(1 + gamma / k) / gamma
```

Final quotes:

```text
bid = r - delta
ask = r + delta
```

In the code, this logic is implemented in `AvellanedaStoikovStrategy`.

## Microprice Extension

The implemented extension replaces the raw mid price with a calibrated microprice:

```text
microprice = mid_price + calibrated_adjustment
```

The adjustment is estimated from:

- current spread,
- level-one book imbalance,
- empirical next-tick mid-price transitions.

Imbalance is:

```text
imbalance = bid_size / (bid_size + ask_size)
```

## Calibration Method

`MicropriceCalibrator` creates a discrete state space:

```text
state = (spread_bin, imbalance_bin)
```

It estimates:

- `Q`: transitions to another state with no mid-price move,
- `R`: transitions to absorbing non-zero mid-price moves,
- `K`: observed non-zero mid-price move sizes,
- `R @ K`: one-step expected absorbing move.

The calibrated adjustment vector `G` is solved from:

```text
(I - Q) G = R K
```

For unseen states, the model returns an adjustment of `0.0`.

## Parameters

Default experiment parameters:

```text
gamma = 0.1
T = 1.0
order_size = 1000
calibration_rows = 50000
backtest_rows = 100000
k = 1 / tick_size
```

`sigma` is estimated from the standard deviation of event-time mid-price changes in the backtest window. If the estimate is invalid or zero, the inferred tick size is used as a fallback.

## Execution Model

The strategy posts one bid and one ask each quote cycle. With the default settings, the engine cancels active quotes and replaces them on every tick.

Orders are executed only if the next market snapshot crosses the resting order level:

```text
BUY:  next ask <= order bid price
SELL: next bid >= order ask price
```

This matches the assignment's execution assumption. The trade price is the user's limit price.

## Interpretation

Positive inventory lowers both quotes, encouraging selling and discouraging further buying. Negative inventory raises both quotes, encouraging buying and discouraging further selling.

The microprice adjustment shifts the reference price upward when the calibrated state predicts upward mid-price pressure, and downward when it predicts downward pressure.

## Current Simplifications

- The strategy does not enforce hard inventory caps.
- The model uses level-one imbalance only.
- The execution model does not account for queue position.
- The backtest does not include fees, rebates, or latency.
- There is no separate live parameter calibration loop.

