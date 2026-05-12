from __future__ import annotations

import zipfile

import pandas as pd
import pytest

from data_feed import DataFeed, LOBUpdate, Order, OrderStatus, Side, Trade


def test_core_types_are_available() -> None:
    order = Order(
        order_id=1,
        price=100.0,
        side=Side.BUY,
        quantity=5.0,
        status=OrderStatus.ACTIVE,
        timestamp=10,
    )
    trade = Trade(
        price=100.5,
        quantity=2.0,
        side=Side.SELL,
        timestamp=11,
        order_id=order.order_id,
    )

    assert order.side is Side.BUY
    assert order.status is OrderStatus.ACTIVE
    assert trade.order_id == 1


def test_csv_loading(tmp_path) -> None:
    path = tmp_path / "lob.csv"
    pd.DataFrame(
        {
            "timestamp": [2, 1],
            "bid_price": [100.0, 99.0],
            "ask_price": [101.0, 100.0],
            "bid_size": [10.0, 11.0],
            "ask_size": [12.0, 13.0],
        }
    ).to_csv(path, index=False)

    feed = DataFeed(path)
    updates = list(feed)

    assert all(isinstance(update, LOBUpdate) for update in updates)
    assert [update.timestamp for update in updates] == [1, 2]
    assert [update.bid_price for update in updates] == [99.0, 100.0]


def test_zip_with_csv_loading(tmp_path) -> None:
    archive_path = tmp_path / "lob.zip"
    first = tmp_path / "b.csv"
    second = tmp_path / "a.csv"
    pd.DataFrame(
        {
            "timestamp": [3],
            "bid_price": [102.0],
            "ask_price": [103.0],
            "bid_size": [10.0],
            "ask_size": [10.0],
        }
    ).to_csv(first, index=False)
    pd.DataFrame(
        {
            "timestamp": [1],
            "bid_price": [100.0],
            "ask_price": [101.0],
            "bid_size": [20.0],
            "ask_size": [20.0],
        }
    ).to_csv(second, index=False)

    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.write(first, arcname="b.csv")
        archive.write(second, arcname="a.csv")

    updates = list(DataFeed(archive_path))

    assert [update.timestamp for update in updates] == [1, 3]
    assert [update.bid_price for update in updates] == [100.0, 102.0]


def test_column_mapping_and_schema_peek(tmp_path) -> None:
    path = tmp_path / "custom.csv"
    pd.DataFrame(
        {
            "ts": [1],
            "bp": [100.0],
            "ap": [101.0],
            "bq": [10.0],
            "aq": [15.0],
        }
    ).to_csv(path, index=False)
    mapping = {
        "timestamp": "ts",
        "bid_price": "bp",
        "ask_price": "ap",
        "bid_size": "bq",
        "ask_size": "aq",
    }

    feed = DataFeed(path, column_mapping=mapping)
    schema = feed.peek_schema()
    update = next(iter(feed))

    assert schema["columns"] == ["ts", "bp", "ap", "bq", "aq"]
    assert schema["resolved_mapping"] == mapping
    assert update.bid_price == 100.0
    assert update.ask_size == 15.0


def test_infers_uploaded_md_lob_column_names(tmp_path) -> None:
    path = tmp_path / "lob.csv"
    pd.DataFrame(
        {
            "local_timestamp": [10],
            "bids[0].price": [100.0],
            "asks[0].price": [101.0],
            "bids[0].amount": [12.0],
            "asks[0].amount": [13.0],
            "bids[1].price": [99.0],
            "asks[1].price": [102.0],
        }
    ).to_csv(path, index=False)

    feed = DataFeed(path)
    schema = feed.peek_schema()
    update = next(iter(feed))

    assert schema["resolved_mapping"] == {
        "bid_price": "bids[0].price",
        "ask_price": "asks[0].price",
        "bid_size": "bids[0].amount",
        "ask_size": "asks[0].amount",
        "timestamp": "local_timestamp",
    }
    assert update.timestamp == 10
    assert update.bid_price == 100.0
    assert update.ask_size == 13.0


def test_missing_mapping_error_lists_available_columns(tmp_path) -> None:
    path = tmp_path / "bad_schema.csv"
    pd.DataFrame({"foo": [1], "bar": [2]}).to_csv(path, index=False)

    with pytest.raises(ValueError, match="Available columns"):
        DataFeed(path).peek_schema()


def test_invalid_row_filtering(tmp_path) -> None:
    path = tmp_path / "invalid.csv"
    pd.DataFrame(
        {
            "timestamp": [1, 2, 3, 4],
            "bid_price": [100.0, 101.0, None, 103.0],
            "ask_price": [101.0, 100.0, 104.0, 104.0],
            "bid_size": [10.0, 10.0, 10.0, 0.0],
            "ask_size": [10.0, 10.0, 10.0, 0.0],
        }
    ).to_csv(path, index=False)

    updates = list(DataFeed(path))

    assert len(updates) == 1
    assert updates[0].timestamp == 1


def test_correct_chronological_yield_order_and_reset(tmp_path) -> None:
    path = tmp_path / "out_of_order.csv"
    pd.DataFrame(
        {
            "timestamp": [3, 1, 2],
            "bid_price": [102.0, 100.0, 101.0],
            "ask_price": [103.0, 101.0, 102.0],
            "bid_size": [1.0, 1.0, 1.0],
            "ask_size": [1.0, 1.0, 1.0],
        }
    ).to_csv(path, index=False)

    feed = DataFeed(path)
    assert [update.timestamp for update in feed] == [1, 2, 3]

    feed.reset()
    assert next(feed).timestamp == 1

    loaded = feed.load_dataframe(limit=2)
    assert loaded["timestamp"].tolist() == [1, 2]
