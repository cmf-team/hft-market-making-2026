# avellaneda-stoikov-backtester

Event-driven HFT backtester with three market-making strategies: a
fixed-spread baseline, Avellaneda–Stoikov 2008 on the mid, and AS with the
Stoikov microprice as fair value. Resting limit orders fill when the market
price crosses their level.

## Results

Run on the first 600 seconds of an altcoin perp dataset
(mid ≈ 0.011, book spread ≈ 0.1 bps). Common knobs: `order_size=1000`,
`quote_interval=100ms`, no fees, no latency. AS uses `gamma=0.5`,
`sigma_window=5s`. Reproduced by:

```bash
python scripts/run_comparison.py --duration-seconds 600
```

| | trades | final PnL | turnover | mean\|inv\| | max DD | bid/ask |
|---|---:|---:|---:|---:|---:|---:|
| ConstantSpread (5 bps) | 14 | −0.15 | 155 | 2108 | −0.26 | 7 / 7 |
| AS 2008 | 973 | −0.62 | 10 773 | 978 | −0.63 | 487 / 486 |
| AS + microprice | 953 | −0.63 | 10 552 | 983 | −0.64 | 477 / 476 |

![](results/comparison_equity.png)

AS quotes around 1.5 bps from the mid versus 5 bps for the baseline, which
is why it gets ~70× more fills and a near-perfect bid/ask split (487/486).
Inventory stays around one `order_size` thanks to the AS reservation-price
skew; the baseline has no inventory feedback and drifts roughly twice as
far.

PnL is mildly negative for all three. Two main reasons: adverse selection
(we get filled exactly when the mid has just moved against us) and
`fees=0` — a typical −1 bps maker rebate on ~10k turnover already covers
the loss. On this data microprice tracks the mid almost exactly because
top-of-book imbalance is close to 0.5, so AS-mid and AS-micro overlap.

![](results/AS_2008_mid_summary.png)

## What's implemented

- **Event-driven simulator** (`mm_backtester/simulator.py`) with three FIFO
  queues (market data, strategy actions, strategy-side updates), strict
  timestamp ordering, and optional execution / feed latency.
- **Matching engine** with two fill triggers: BOOK (best opposite price
  crosses the level) and TRADE (a print goes through the level). Partial
  fills are not modelled.
- **Three strategies** under `mm_backtester/strategies/`:
  `ConstantSpreadStrategy`, `AvellanedaStoikov2008` (with both the original
  paper formula and a CMF-cohort-style practical form), and
  `AvellanedaStoikovMicroprice`.
- **Metrics**: PnL, max drawdown, turnover, inventory stats, per-event
  Sharpe.
- **CLI runners** (`scripts/run_backtest.py` for a single YAML-config run,
  `scripts/run_comparison.py` for the three-way comparison and plots).
- **4 sanity tests** covering BID/ASK fills via both BOOK and TRADE
  triggers and a cancel-prevents-fill case.

## Run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e .
pytest -q
python scripts/run_comparison.py --duration-seconds 600
```

`data/lob.csv` and `data/trades.csv` (tardis.dev format) are not committed
— place them yourself.

## AS formulae

Two spread forms in code. Default is the practical one:

```
r       = s − q·γ·θ
spread  = (1 + γ)·θ
```

`θ` is the rolling stdev of mid increments over `sigma_window_us`. Same
shape as AS 2008 but collapses the unobservable arrival-distribution
constants `(A, k)` into a single multiplier.

Full AS 2008 form (toggle with `spread_formula="full"`):

```
r       = s − q·γ·σ²·(T − t)
spread  = γ·σ²·(T − t) + (2/γ)·ln(1 + γ/k)
```

`AvellanedaStoikovMicroprice` is the same thing but `s` (and `θ`) are
computed from the microprice `(Q_b·a + Q_a·b) / (Q_a + Q_b)` instead of
the mid.

## Next steps

- fees and maker rebates in PnL — without them a market-making backtest
  is barely informative;
- a real vol estimator (EWMA / Yang–Zhang) instead of a flat rolling stdev;
- calibrate `(A, k)` from the empirical fill-distance distribution and
  switch to the full form;
- a queue-position model — the current "price crosses level" rule
  systematically over-estimates fills;
- liquidation-cascade signal from the tape.

## References

- Avellaneda, M. & Stoikov, S. *High-frequency trading in a limit order
  book*, Quantitative Finance 8(3), 2008.
- Stoikov, S. *The micro-price*, Quantitative Finance 18(12), 2018.
