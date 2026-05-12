# C++ HFT Backtester
Implementation of market-making backtester

## Performance

On 1M LOB snapshots × 5M trades (≈530MB total CSV):

| Stage | Time | Throughput |
|---|---|---|
| Load lob.csv (1M × 102 cols) | 2.6s | ~400 MB/s |
| Load trades.csv (5M rows) | 2.1s | ~75 MB/s |
| Align trades → LOB | 0.25s | 20M ops/s |
| Backtest single config | 0.05–0.35s | 3M–18M ticks/s |
| **Full pipeline (4 experiments)** | **~5.6s total** | — |


## Build

```bash
make           # release build with -O3 -march=native -flto
make debug     # with sanitizers for debugging
make gen       # build the synthetic data generator
```

## Run

Place your data in `data/`:
```
data/lob.csv 
data/trades.csv  
``

Then:
```bash
./backtester data/lob.csv data/trades.csv
```

## Architecture

```
main.cpp
├── src/data_loader.hpp    # mmap'd CSV → SoA MarketData
├── src/csv_fast.hpp       # mmap + std::from_chars parser
├── src/orderbook.hpp      # LOB + 2 execution models
├── src/strategy.hpp       # AS 2008 + microprice 2018
└── src/backtester.hpp     # event loop, metrics
```

All headers are STL-only.

## What's NOT optimized

- Multi-threading: each experiment is independent and could be `std::async`'d
  trivially, but the bottleneck is CSV loading anyway. Future work.
- Custom allocators: `std::vector` with `reserve()` is fine.
- Add Kernel Bypass (Solarflare/TCPDirect) emulation layer to test network stack overhead.

