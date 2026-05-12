# Performance Report

## Experiment

Sample experiment from `reports/lob_sample/summary.json`:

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

The first 50,000 valid LOB rows are used for microprice calibration. The next 100,000 rows are used for simulation.

The full assignment dataset is kept outside git under `MD/` because the CSV files exceed normal GitHub file-size limits.

## Parameters

```text
tick_size:       9.999999999940612e-08
sigma:           1.7584512931139793e-06
gamma:           0.1
k:               10000000.000059389
order_size:      1000
```

## Results

```text
final_pnl:          -174.19718485862404
final_cash:          4042.222315141376
final_inventory:    -410000.0
turnover:            880421.3678244733
trade_count:         85516
max_drawdown:        175.85190292672291
mean_inventory:     -73403.42
max_abs_inventory:   482000.0
```

## Interpretation

The simulation completed successfully and produced the required metrics. The strategy generated high turnover and many fills under the crossing-based execution model.

The main weakness is inventory control. The sample run ends with a large short inventory and negative marked PnL. This indicates that the current parameterization and execution assumptions are too aggressive for balanced inventory management on this sample window.

Important contributors:

- No hard inventory cap.
- No quote size adjustment based on inventory.
- No transaction costs or rebates.
- Full fills whenever a crossing occurs.
- No queue position or available market depth constraint.

## Artifacts

Generated files:

- `reports/lob_sample/summary.json`
- `reports/lob_sample/equity_curve.csv`
- `reports/lob_sample/trade_log.csv`

## Correctness Checks

Automated test suite:

```text
35 passed
```

Additional smoke run:

```bash
python run_lob_backtest.py \
  --data MD/lob.csv \
  --calibration-rows 1000 \
  --backtest-rows 2000 \
  --output-dir /tmp/hft_backtest_check
```

Smoke result:

```text
final_pnl:          1.390802810255309
final_inventory:   -63000.0
turnover:           18974.781027431978
trade_count:        1717
max_drawdown:       2.340316703306769
```

## Conclusion

The backtester is functional and satisfies the core MVP requirements. The current strategy implementation is suitable for demonstrating Avellaneda-Stoikov plus microprice calibration, but the performance results show that inventory risk controls should be added before treating the model as production-grade.
