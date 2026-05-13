# CMF HFT Backtesting Project Submission

This submission uses the Python Alternative Path described in the submission instructions.

Main project repository:

https://github.com/Nuwandau/cmf-hft-backtester

The project contains:
- event-driven limit order book replay backtester;
- limit order placement, cancellation, and crossing-based execution;
- partial-fill approximation using visible top-of-book size;
- portfolio accounting: cash, inventory, turnover, fills, mark-to-market PnL;
- Avellaneda-Stoikov (2008) market-making strategy with mid-price reference;
- Stoikov (2018) finite-state microprice estimator;
- Avellaneda-Stoikov strategy enhanced with microprice reference;
- chronological train/validation/test split;
- calibration and sensitivity analysis;
- historical backtest performance report;
- Monte Carlo simulation experiments;
- technical documentation and improvement roadmap.

Author: Sergei Smirnov


The current pre-commit hooks do the following:
- format and lint C++ code with `clang-format`;
- format and lint Python code with `ruff`;
- strip outputs from Jupyter notebooks.
