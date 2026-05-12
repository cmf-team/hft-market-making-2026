"""CSV/ZIP top-of-book data feed.

The feed is intentionally narrow: it reads level-one book data, validates the
top-of-book fields, and yields ``LOBUpdate`` objects. It does not implement
calibration, matching, strategy, or backtest orchestration.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd

from domain_types import LOBUpdate, Order, OrderStatus, Side, Trade


class DataFeed(Iterator[LOBUpdate]):
    """Iterate validated top-of-book updates from a CSV file or ZIP of CSVs.

    Parameters
    ----------
    path:
        Path to a CSV file, or a ZIP archive containing one or more CSV files.
    column_mapping:
        Optional mapping from canonical names to source column names. Supported
        keys are ``bid_price``, ``ask_price``, ``bid_size``, ``ask_size``, and
        ``timestamp``. The four price/size fields are required; ``timestamp`` is
        optional. If a required field is not mapped, common source names are
        inferred case-insensitively.
    """

    CANONICAL_COLUMNS = ("bid_price", "ask_price", "bid_size", "ask_size", "timestamp")
    REQUIRED_COLUMNS = ("bid_price", "ask_price", "bid_size", "ask_size")
    COMMON_COLUMN_NAMES = {
        "bid_price": (
            "bid_price",
            "bid",
            "best_bid",
            "best_bid_price",
            "bid_px",
            "bidprice",
            "bid price",
            "bids[0].price",
        ),
        "ask_price": (
            "ask_price",
            "ask",
            "best_ask",
            "best_ask_price",
            "ask_px",
            "askprice",
            "ask price",
            "asks[0].price",
        ),
        "bid_size": (
            "bid_size",
            "bid_qty",
            "bid_quantity",
            "best_bid_size",
            "bid_volume",
            "bidsize",
            "bid size",
            "bids[0].amount",
        ),
        "ask_size": (
            "ask_size",
            "ask_qty",
            "ask_quantity",
            "best_ask_size",
            "ask_volume",
            "asksize",
            "ask size",
            "asks[0].amount",
        ),
        "timestamp": (
            "timestamp",
            "ts",
            "time",
            "event_time",
            "datetime",
            "date_time",
            "local_timestamp",
        ),
    }

    def __init__(
        self,
        path: str | Path,
        column_mapping: Mapping[str, str] | None = None,
    ) -> None:
        self.path = Path(path)
        self.column_mapping = dict(column_mapping or {})
        self._dataframe: pd.DataFrame | None = None
        self._position = 0

    def __iter__(self) -> "DataFeed":
        return self

    def __next__(self) -> LOBUpdate:
        if self._dataframe is None:
            self._dataframe = self.load_dataframe()

        if self._position >= len(self._dataframe):
            raise StopIteration

        row = self._dataframe.iloc[self._position]
        self._position += 1
        return LOBUpdate(
            bid_price=float(row["bid_price"]),
            ask_price=float(row["ask_price"]),
            bid_size=float(row["bid_size"]),
            ask_size=float(row["ask_size"]),
            timestamp=row["timestamp"] if "timestamp" in row.index else None,
        )

    def reset(self) -> None:
        """Reset iteration to the first loaded update."""

        self._position = 0

    def peek_schema(self) -> dict[str, object]:
        """Return source columns and the resolved canonical mapping."""

        columns = self._read_first_schema()
        resolved_mapping = self._resolve_mapping(columns)
        return {
            "path": str(self.path),
            "columns": columns,
            "resolved_mapping": resolved_mapping,
        }

    def load_dataframe(self, limit: int | None = None) -> pd.DataFrame:
        """Load, normalize, validate, and chronologically order feed data.

        The returned frame uses canonical column names. Invalid rows are
        excluded. If a timestamp column is available, rows are sorted by that
        timestamp using a stable sort and original source order as a tie-breaker.
        Without timestamps, source file and row order are preserved.
        """

        if limit is not None and limit < 0:
            raise ValueError("limit must be non-negative or None")

        frames = []
        source_offset = 0
        for _, frame, mapping in self._read_csv_frames():
            normalized = self._normalize_frame(frame, mapping)
            normalized["_source_order"] = np.arange(
                source_offset,
                source_offset + len(normalized),
            )
            source_offset += len(normalized)
            frames.append(normalized)

        if not frames:
            raise ValueError(f"no CSV files found in {self.path}")

        data = pd.concat(frames, ignore_index=True)
        data = self._filter_valid_rows(data)
        data = self._sort_rows(data)
        data = data.drop(columns=[col for col in ("_sort_timestamp", "_source_order") if col in data])

        if limit is not None:
            data = data.head(limit)

        return data.reset_index(drop=True)

    def _read_csv_frames(self) -> Iterator[tuple[str, pd.DataFrame, dict[str, str]]]:
        if not self.path.exists():
            raise FileNotFoundError(self.path)

        if self.path.suffix.lower() == ".zip":
            with zipfile.ZipFile(self.path) as archive:
                csv_names = sorted(
                    name
                    for name in archive.namelist()
                    if not name.endswith("/") and name.lower().endswith(".csv")
                )
                if not csv_names:
                    raise ValueError(f"ZIP archive contains no CSV files: {self.path}")

                for name in csv_names:
                    with archive.open(name) as handle:
                        columns = list(pd.read_csv(handle, nrows=0).columns)
                    mapping = self._resolve_mapping(columns)
                    usecols = list(dict.fromkeys(mapping.values()))
                    with archive.open(name) as handle:
                        yield name, pd.read_csv(handle, usecols=usecols), mapping
            return

        columns = list(pd.read_csv(self.path, nrows=0).columns)
        mapping = self._resolve_mapping(columns)
        usecols = list(dict.fromkeys(mapping.values()))
        yield str(self.path), pd.read_csv(self.path, usecols=usecols), mapping

    def _read_first_schema(self) -> list[str]:
        if not self.path.exists():
            raise FileNotFoundError(self.path)

        if self.path.suffix.lower() == ".zip":
            with zipfile.ZipFile(self.path) as archive:
                csv_names = sorted(
                    name
                    for name in archive.namelist()
                    if not name.endswith("/") and name.lower().endswith(".csv")
                )
                if not csv_names:
                    raise ValueError(f"ZIP archive contains no CSV files: {self.path}")

                with archive.open(csv_names[0]) as handle:
                    return list(pd.read_csv(handle, nrows=0).columns)

        return list(pd.read_csv(self.path, nrows=0).columns)

    def _resolve_mapping(self, columns: list[str]) -> dict[str, str]:
        available_by_key = {self._column_key(column): column for column in columns}
        resolved = {}

        for canonical in self.CANONICAL_COLUMNS:
            configured = self.column_mapping.get(canonical)
            if configured is not None:
                source_column = self._match_configured_column(configured, columns)
                if source_column is None:
                    raise ValueError(
                        f"configured column for {canonical!r} was not found: "
                        f"{configured!r}. Available columns: {columns}"
                    )
                resolved[canonical] = source_column
                continue

            source_column = self._infer_column(canonical, available_by_key)
            if source_column is not None:
                resolved[canonical] = source_column

        missing = [column for column in self.REQUIRED_COLUMNS if column not in resolved]
        if missing:
            expected = {
                column: list(self.COMMON_COLUMN_NAMES[column])
                for column in missing
            }
            raise ValueError(
                f"could not resolve required columns {missing}. "
                f"Expected common names: {expected}. Available columns: {columns}"
            )

        return resolved

    def _match_configured_column(self, configured: str, columns: list[str]) -> str | None:
        if configured in columns:
            return configured

        configured_key = self._column_key(configured)
        for column in columns:
            if self._column_key(column) == configured_key:
                return column
        return None

    def _infer_column(self, canonical: str, available_by_key: dict[str, str]) -> str | None:
        for candidate in self.COMMON_COLUMN_NAMES[canonical]:
            source_column = available_by_key.get(self._column_key(candidate))
            if source_column is not None:
                return source_column
        return None

    def _normalize_frame(self, frame: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
        normalized = pd.DataFrame(index=frame.index)
        for canonical in self.REQUIRED_COLUMNS:
            normalized[canonical] = pd.to_numeric(frame[mapping[canonical]], errors="coerce")

        if "timestamp" in mapping:
            normalized["timestamp"] = frame[mapping["timestamp"]]
        else:
            normalized["timestamp"] = None

        return normalized

    def _filter_valid_rows(self, data: pd.DataFrame) -> pd.DataFrame:
        required = list(self.REQUIRED_COLUMNS)
        finite_required = np.isfinite(data[required]).all(axis=1)
        positive_spread = data["ask_price"] > data["bid_price"]
        positive_total_size = (data["bid_size"] + data["ask_size"]) > 0.0
        return data.loc[finite_required & positive_spread & positive_total_size].copy()

    def _sort_rows(self, data: pd.DataFrame) -> pd.DataFrame:
        if data.empty:
            return data

        if "timestamp" not in data or data["timestamp"].isna().all():
            return data.sort_values("_source_order", kind="mergesort")

        data = data.copy()
        data["_sort_timestamp"] = self._timestamp_sort_key(data["timestamp"])
        return data.sort_values(
            ["_sort_timestamp", "_source_order"],
            kind="mergesort",
            na_position="last",
        )

    def _timestamp_sort_key(self, values: pd.Series) -> pd.Series:
        numeric = pd.to_numeric(values, errors="coerce")
        if numeric.notna().any():
            return numeric

        parsed = pd.to_datetime(values, errors="coerce")
        if parsed.notna().any():
            return parsed

        return values.astype(str)

    def _column_key(self, column: str) -> str:
        return str(column).strip().lower().replace(" ", "_")
