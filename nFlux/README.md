# nFlux

**A high-performance pipelined framework for market making backtesting on orderbook data**

nFlux is a simple trading framework that implements a pipelined approach to backtesting market making strategies on Level 2 orderbook data. Built with Cython for maximum performance, it provides realistic simulation of trading conditions including latency, fees, and order execution.

##  Features

- **High-Performance Pipeline**: Cython-optimized components for fast backtesting
- **Realistic Market Simulation**: L2 orderbook backtesting with latency and fee modeling
- **Interactive Visualization**: Real-time pipeline flow diagrams and spread charts
- **Historical Data Support**: Compressed Binance orderbook data processing
- **Market Making Focus**: Specialized components for market making strategies
- **Parallel Processing**: Multi-threaded data processing for large datasets
- **Shared Memory**: Efficient memory management for concurrent access

## Getting Started

Use Docker Compose to build and run JupyterLab with all project dependencies preinstalled.

```bash
# 1) Build and start container in foreground
docker compose up --build

# 2) Get access URL with token
docker compose exec jupyter jupyter server list

# 3) Check service logs
docker compose logs -f jupyter

# 4) Stop container
docker compose stop
```

## 📦 Installation

### Prerequisites

- Python 3.9+
- Cython
- 7z command-line utility (for historical data files extraction) - https://www.7-zip.org/download.html

### Install from Source

```bash
cd nFlux
pip install -r requirements.txt
pip install -e .
```

### Dependencies

- `numpy` - Array operations and  structures
- `cython` - Python to C/C++ compilation engine
- `numba` - JIT compilation for numerical functions
- `tqdm` - Progress bars
- `joblib` - Parallel processing
- `posix_ipc` - POSIX inter-process communication
- `plotly` - Interactive visualizations
- `plotly-resampler` - Efficient resampling for large sets

## ️ Architecture

nFlux implements a modular pipeline architecture with the following components:

### Core Components

1. **TFeedBook** - Historical  feed from compressed archives
2. **TMakingStrategy** - Market making strategy implementation
3. **TMakingExecutor** - Order execution and management
4. **TBacktestL2** - L2 orderbook backtesting engine
5. **TPipeline** - Orchestrates the entire trading pipeline

## 📊 Usage

### Basic Pipeline Example

```python
from nFlux.simulator import TFeedBook, TMakingStrategy, TMakingExecutor, TPipeline, TBacktestL2
from nFlux.chart import chartPipeline

# Define market making strategy
def fix_spread_strategy(broker, book, spread=5, limit=10):
    """Simplest market making strategy without any alpha"""
    mid_price = (book[0].BidPrice + book[0].AskPrice) / 2
    bid_price = mid_price - spread
    ask_price = mid_price + spread
    return broker.DateTime, bid_price, ask_price

# Create pipeline components
feed = TFeedBook('data/binance/20240301.binance.7z', 'BTCUSDT')
strategy = TMakingStrategy(pyfunc=fix_spread_strategy, spread=2.0, limit=5)
executor = TMakingExecutor(limit=10, post_only=True)
broker = TBacktestL2(latency=5000, fee=0.1)

# Build and run pipeline
pipeline = TPipeline([feed, strategy, executor, broker])
pipeline.run()

# Get results
report = broker.getReport()
print(f"Profit: {report['Profit']:.2f}")
print(f"Sharpe Ratio: {report['Sharpe']:.2f}")
```

### Interactive Visualization

```python
from nFlux.chart import chartPipeline

# Visualize pipeline dataflow
chartPipeline(pipeline)
```
![Flux chart](doc/Flux.png)

```python
from nFlux.chart import chartEquity

# Visualize equity curve
deals = broker.getDeals()
chartEquity(deals, height=600, title="Trading Performance")
```
![chartEquity](doc/chartEquity.png)

### Historical Data Processing

```python
from nFlux.histarc import npSnap, getTick

# Load orderbook snapshots
ts, A, vA, B, vB = npSnap('data/binance/20240301.binance.7z', 'BTCUSDT', height=10)
chartSnap(ts, A, vA*1000, B, vB*1000)
```
![chartSnap](doc/chartSnap.png)

```
# Load trade data
T = getTick('data/binance/20240301.binance.7z', 'BTCUSDT')
```

## 📈 Performance Metrics

The framework provides comprehensive performance analysis:

- **Profit/Loss**: Total and percentage returns
- **Sharpe Ratio**: Risk-adjusted returns
- **Trade Statistics**: Win rate, profit factor, fill rate
- **Risk Metrics**: Maximum drawdown, volatility
- **Execution Metrics**: Order count, turnover, fees
