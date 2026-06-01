# Python market-making backtester

Companion Python implementation for the CMF HFT 2026 project.
The C++ tree at the repository root is unchanged; this directory hosts
the Python backtester.

## Layout

```
python/
├── src/hft_mm/      core library (types, lob, data, orders, execution, strategy, backtester, metrics)
├── configs/         yaml configs for backtest runs
├── scripts/         CLI entry points (prepare_data.py, run_backtest.py)
├── tests/           pytest suite
└── data/            input parquet (gitignored)
```

## Setup

```
cd python
uv venv
uv pip install -e ".[dev]"
```

## Quick start

```
uv run python scripts/prepare_data.py ~/Downloads/MD/   # one-shot CSV -> parquet
uv run python scripts/run_backtest.py --strategy symmetric --max-events 100000
uv run pytest -v
```

## Status

Phases 0–4 done: scaffold + data layer + L2 LOB + order/execution simulator
+ backtest engine + metrics + a placeholder symmetric quoter for smoke testing.

Phases 5+ (Avellaneda–Stoikov 2008, calibration, microprice extension, full
report) come in subsequent iterations.
