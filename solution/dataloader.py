import numpy as np
import pandas as pd
from dataclasses import dataclass
from typing import Iterator, Optional


# data structures.
#-------------------
@dataclass
class OrderBookLevel:
    # variables.
    price: float
    amount: float

@dataclass
class LOBSnapshot:

    """
    One Snapshot of Limit Order Book.
    """

    # variables.
    timestamp: int              # microseconds unix
    asks: list[OrderBookLevel]  # asks[0] - best ask
    bids: list[OrderBookLevel]  # bids[0] - best bid

    @property
    def best_ask(self) -> float:
        """
        Return best ask price.
        """
        return self.asks[0].price
    
    @property
    def best_bid(self) -> float:
        """
        Return best bid price.
        """
        return self.bids[0].price
    
    @property
    def mid_price(self) -> float:
        """
        Return mid price.
        """
        return (self.best_ask + self.best_bid) / 2
    
    @property
    def spread(self) -> float:
        """
        Return spread.
        """
        return self.best_ask - self.best_bid
    
    @property
    def microprice(self) -> float:
        """
        Price weighted by volume on the best level.
        """

        # variables.
        bv = self.bids[0].amount
        av = self.asks[0].amount
        total = bv + av

        # zero check.
        if (0 == total) : return self.mid_price

        return (self.best_ask * bv + self.best_bid * av) / total
    
    def __repr__(self):
        return (
            f"LOBSnapshot(ts={self.timestamp}, "
            f"bid={self.best_bid:.7f} x {self.bids[0].amount:.0f}, "
            f"ask={self.best_ask:.7f} x {self.asks[0].amount:.0f}, "
            f"mid={self.mid_price:.7f})"
        )

@dataclass
class Trade:
    """
    Single market trade.
    """

    # variables.
    timestamp: int      # microseconds unix
    side: str           # buy or sell
    price: float
    amount: float

    def __repr__(self):
        return (
            f"Trade(ts={self.timestamp}, "
            f"side={self.side}, "
            f"price={self.price:.7f}, "
            f"amount={self.amount:.0f})"
        )

@dataclass
class MarketEvent:
    """
    A unified event emitted by DataFeed.
    Either a LOB snapshot or a trade (one of them is None).
    """
    timestamp: int
    lob: Optional[LOBSnapshot] = None
    trade: Optional[Trade] = None
 
    @property
    def event_type(self) -> str:
        if self.lob is not None:
            return "lob"
        return "trade"
#-------------------


# data loader.
#-------------------
class DataLoader:
    """
    Loads lob.csv and trades.csv into memory.
    """

    N_LEVELS = 25

    # constructor.
    def __init__(
        self,
        lob_path: str,
        trades_path: str
    ):
        # paths to data.
        self.lob_path = lob_path
        self.trades_path = trades_path

        # dataframes for data.
        self._lob_df: Optional[pd.DataFrame] = None
        self._trades_df: Optional[pd.DataFrame] = None

    # load function.
    def load(self) -> "DataLoader":
        """
        Load and Parse files.
        """

        # LOB data.
        print(f"Loading LOB data from:{self.lob_path}")
        self._lob_df = pd.read_csv(self.lob_path, index_col=0)
        print(f"  → {len(self._lob_df):,} snapshots loaded")

        # Trades data.
        print(f"Loading trades data from: {self.trades_path}")
        self._trades_df = pd.read_csv(self.trades_path, index_col=0)
        print(f"  → {len(self._trades_df):,} trades loaded")
 
        return self

    # LOB.
    def _parse_lob_row(
        self,
        row: pd.Series
    ) -> LOBSnapshot:
        
        # asks.
        asks = [
            OrderBookLevel(
                price = row[f"asks[{i}].price"],
                amount = row[f"asks[{i}].amount"]
            )
            for i in range(self.N_LEVELS)
        ]

        # bids.
        bids = [
            OrderBookLevel(
                price=row[f"bids[{i}].price"],
                amount=row[f"bids[{i}].amount"]
            )
            for i in range(self.N_LEVELS)
        ]

        # create LOBSnapshot.
        return LOBSnapshot(
            timestamp=int(row["local_timestamp"]),
            asks=asks,
            bids=bids
        )
    
    def get_lob_snapshots(
            self, 
            limit: int = None
        ) -> list[LOBSnapshot]:
        """
        Return LOB Snapshot.
        """
        self._check_loaded()
        df = self._lob_df if limit is None else self._lob_df.iloc[:limit]
        return [self._parse_lob_row(row) for _, row in df.iterrows()]

    
    # Trades.
    def _parse_trade_row(
        self, 
        row: pd.Series
    ) -> Trade:

        return Trade(
            timestamp=int(row["local_timestamp"]),
            side=row["side"],
            price=float(row["price"]),
            amount=float(row["amount"])
        )
 
    def get_trades(
            self, limit: 
            int = None
        ) -> list[Trade]:
        """
        Return Trades.
        """
        self._check_loaded()
        df = self._trades_df if limit is None else self._trades_df.iloc[:limit]
        return [self._parse_trade_row(row) for _, row in df.iterrows()]
    
    # Quick test.
    def summary(self):
        self._check_loaded()
        lob = self._lob_df
        trades = self._trades_df
 
        ts_start = lob["local_timestamp"].min()
        ts_end   = lob["local_timestamp"].max()
        duration_sec = (ts_end - ts_start) / 1_000_000
 
        print("=" * 50)
        print("DATASET SUMMARY")
        print("=" * 50)
        print(f"LOB snapshots  : {len(lob):,}")
        print(f"Trades         : {len(trades):,}")
        print(f"Time range     : {ts_start} → {ts_end}")
        print(f"Duration       : {duration_sec:.1f} sec "
              f"({duration_sec/3600:.2f} hours)")
        print(f"Best bid range : {lob['bids[0].price'].min():.7f} "
              f"→ {lob['bids[0].price'].max():.7f}")
        print(f"Best ask range : {lob['asks[0].price'].min():.7f} "
              f"→ {lob['asks[0].price'].max():.7f}")
        print(f"Trade sides    :\n{trades['side'].value_counts().to_string()}")
        print("=" * 50)
 
    def _check_loaded(self):
        if self._lob_df is None or self._trades_df is None:
            raise RuntimeError("Call .load() first before accessing data.")
#-------------------


# dataFeed - unified tick-by-tick iterator.
#-------------------
class DataFeed:
    """
    Merges LOB snapshots and trades into a single
    chronologically sorted stream of MarketEvents.
 
    Usage:
        feed = DataFeed(loader)
        for event in feed:
            if event.event_type == "lob":
                process_lob(event.lob)
            else:
                process_trade(event.trade)
    """
 
    # constructor.
    def __init__(self, loader: DataLoader):
        self._loader = loader
 
    def __iter__(self) -> Iterator[MarketEvent]:

        # 1.0 Load Market data.
        lob_df = self._loader._lob_df
        trades_df = self._loader._trades_df
 
        # 1.1 Create arrays of indices and types.
        lob_ts = lob_df["local_timestamp"].values
        trade_ts = trades_df["local_timestamp"].values
 
        # 1.2 Type labels: 0 = LOB, 1 = trade.
        types = np.concatenate([
            np.zeros(len(lob_ts), dtype=np.int8),
            np.ones(len(trade_ts), dtype=np.int8)
        ])
        timestamps = np.concatenate([lob_ts, trade_ts])

        # 1.3 Sort by time.
        order = np.argsort(timestamps, kind="stable")
 

        # 2.0. Build iterator.
        lob_idx = 0         # index of current raw in lob table.
        trade_idx = 0       # index of current trade in lob table 
        lob_values = lob_df.values
        trade_values = trades_df.values
        lob_columns = list(lob_df.columns)
        trade_columns = list(trades_df.columns)

        for i in order:
            ts = int(timestamps[i])
            if types[i] == 0:
                row = pd.Series(lob_values[lob_idx], index=lob_columns)
                lob_idx += 1
                yield MarketEvent(timestamp=ts, lob=self._loader._parse_lob_row(row))
            else:
                row = pd.Series(trade_values[trade_idx], index=trade_columns)
                trade_idx += 1
                yield MarketEvent(timestamp=ts, trade=self._loader._parse_trade_row(row))
#-------------------
 




