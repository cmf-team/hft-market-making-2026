# Improvement Roadmap

## Priority 1: Submission Polish

- Add a config-file runner in addition to CLI flags.
- Add a separate pure Avellaneda-Stoikov baseline experiment.
- Add comparison output for baseline versus microprice-enhanced strategy.
- Add charts for PnL and inventory from `equity_curve.csv`.

## Priority 2: Execution Realism

- Add partial fills using available displayed best-level size.
- Track remaining order quantity.
- Add fees and rebates.
- Add latency between quote decision and order placement.
- Add queue-position approximation.

## Priority 3: Risk Controls

- Add hard max-inventory limits.
- Scale bid/ask sizes based on inventory.
- Stop quoting on one side when inventory is outside risk limits.
- Add forced liquidation or terminal inventory penalty.

## Priority 4: Model Improvements

- Calibrate `k` from observed fill intensities instead of defaulting to `1 / tick_size`.
- Estimate volatility on a rolling basis.
- Use multi-level imbalance instead of level-one imbalance only.
- Add walk-forward calibration.
- Test sensitivity to `gamma`, `k`, order size, and calibration window.

## Priority 5: Reporting

- Generate plots for equity, inventory, turnover, and drawdown.
- Export a single HTML or Markdown experiment report.
- Include parameter sweeps and comparison tables.
- Add reproducibility metadata such as Git commit hash and data window.

