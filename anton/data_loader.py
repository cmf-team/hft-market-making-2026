import pandas as pd


def load_lob_data(path="lob.csv"):
    """Load CSV LOB snapshots. Engine uses level 1 only."""
    lob = pd.read_csv(path)
    data = lob[
        [
            "local_timestamp",
            "bids[0].price",
            "bids[0].amount",
            "asks[0].price",
            "asks[0].amount",
        ]
    ].copy()

    data = data.dropna().sort_values("local_timestamp").reset_index(drop=True)
    data["mid_price"] = (data["bids[0].price"] + data["asks[0].price"]) / 2.0
    # volume weights pull microprice toward the side with more resting size
    denom = data["bids[0].amount"] + data["asks[0].amount"]
    data["microprice"] = (
        data["asks[0].price"] * data["bids[0].amount"]
        + data["bids[0].price"] * data["asks[0].amount"]
    ) / denom.replace(0, pd.NA)
    data["microprice"] = data["microprice"].fillna(data["mid_price"])
    return data


def load_trades_data(path="trades.csv"):
    """Load trade tape sorted by timestamp for optional tape fills."""
    trades = pd.read_csv(path)
    required = ["local_timestamp", "side", "price", "amount"]
    trades = trades[required].copy()
    trades = trades.dropna().sort_values("local_timestamp").reset_index(drop=True)
    return trades
