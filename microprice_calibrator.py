"""Offline Stoikov-style microprice calibration.

This module intentionally contains only the offline calibration component. It
does not include execution, strategy, matching-engine, or backtest logic.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


class MicropriceCalibrator:
    """Calibrate expected microprice adjustments from top-of-book events.

    The fitted Markov state space has
    ``S = n_spread_bins * n_imbalance_bins`` states, identified by the
    deterministic pair ``(spread_bin, imbalance_bin)``. During calibration:

    * ``Q`` is an ``S x S`` transient transition matrix. ``Q[i, j]`` is the
      empirical probability that the next event remains at the same mid-price
      and moves from state ``i`` to state ``j``.
    * ``R`` is an ``S x A`` absorbing transition matrix, where each column is a
      distinct observed non-zero mid-price move.
    * ``K`` is an ``A`` vector of absorbing mid-price moves in price units.
    * ``immediate_move_vector`` is an ``S`` vector in price units equal to
      ``R @ K``. Element ``i`` is the empirical one-step expected absorbing
      mid-price move from state ``i``.
    * ``G`` is the calibrated adjustment vector from
      ``(I - Q) G = immediate_move_vector``.

    Sign convention: a positive adjustment means the calibrated future
    mid-price move is upward from the current mid-price; a negative adjustment
    means downward.
    """

    REQUIRED_COLUMNS = ("bid_price", "ask_price", "bid_size", "ask_size")

    def __init__(
        self,
        n_imbalance_bins: int = 10,
        n_spread_bins: int = 3,
        tick_size: float | None = None,
        max_iter: int = 10,
        regularization: float = 1e-12,
    ) -> None:
        """Create an offline calibrator.

        ``max_iter`` is reserved for iterative Stoikov extensions. This
        implementation solves ``(I - Q)G = b`` directly and does not iterate.
        """

        if n_imbalance_bins <= 0:
            raise ValueError("n_imbalance_bins must be positive")
        if n_spread_bins <= 0:
            raise ValueError("n_spread_bins must be positive")
        if tick_size is not None and tick_size <= 0:
            raise ValueError("tick_size must be positive when provided")
        if max_iter <= 0:
            raise ValueError("max_iter must be positive")
        if regularization < 0:
            raise ValueError("regularization must be non-negative")

        self.n_imbalance_bins = int(n_imbalance_bins)
        self.n_spread_bins = int(n_spread_bins)
        self.tick_size = tick_size
        self.max_iter = int(max_iter)
        self.regularization = float(regularization)

        self.tick_size_: float | None = None
        self.spread_quantiles_: np.ndarray | None = None
        self.adjustments_: np.ndarray | None = None
        self.state_counts_: np.ndarray | None = None
        self.Q_: np.ndarray | None = None
        self.R_: np.ndarray | None = None
        self.K_: np.ndarray | None = None
        self.immediate_move_vector_: np.ndarray | None = None

    @property
    def n_states(self) -> int:
        return self.n_spread_bins * self.n_imbalance_bins

    def fit(self, data: pd.DataFrame) -> "MicropriceCalibrator":
        """Fit microprice adjustments from an event-time ordered DataFrame.

        Rows are processed in their existing order after invalid observations
        are dropped. Calibration uses only adjacent cleaned rows when building
        one-step transitions.
        """

        clean = self._prepare_fit_data(data)
        if clean.empty:
            raise ValueError("no valid rows remain after validation")

        if self.tick_size is None:
            self.tick_size_ = self._infer_tick_size(clean)
        else:
            self.tick_size_ = float(self.tick_size)

        self.spread_quantiles_ = self._fit_spread_quantiles(clean["spread"].to_numpy())

        spread_bins = self._spread_to_bins(clean["spread"].to_numpy())
        imbalance_bins = self._imbalance_to_bins(clean["imbalance"].to_numpy())
        states = self._state_ids(spread_bins, imbalance_bins)

        state_counts = np.bincount(states, minlength=self.n_states).astype(float)
        q_counts = np.zeros((self.n_states, self.n_states), dtype=float)
        transition_counts = np.zeros(self.n_states, dtype=float)

        mids = clean["mid_price"].to_numpy(dtype=float)
        price_moves = np.diff(mids)
        absorbing_moves = np.unique(price_moves[price_moves != 0.0])
        k = absorbing_moves.astype(float)
        move_to_absorbing_index = {
            float(price_move): index for index, price_move in enumerate(k)
        }
        r_counts = np.zeros((self.n_states, len(k)), dtype=float)

        for idx in range(len(clean) - 1):
            current_state = states[idx]
            next_state = states[idx + 1]
            price_move = mids[idx + 1] - mids[idx]
            transition_counts[current_state] += 1.0

            if price_move == 0.0:
                q_counts[current_state, next_state] += 1.0
            else:
                absorbing_index = move_to_absorbing_index[float(price_move)]
                r_counts[current_state, absorbing_index] += 1.0

        q = np.zeros_like(q_counts)
        r = np.zeros_like(r_counts)
        observed = transition_counts > 0.0
        q[observed] = q_counts[observed] / transition_counts[observed, None]
        if len(k) > 0:
            r[observed] = r_counts[observed] / transition_counts[observed, None]
            immediate_move = r @ k
        else:
            immediate_move = np.zeros(self.n_states, dtype=float)

        system = np.eye(self.n_states) - q
        if self.regularization:
            system = system + self.regularization * np.eye(self.n_states)

        try:
            adjustments = np.linalg.solve(system, immediate_move)
        except np.linalg.LinAlgError:
            adjustments = np.linalg.lstsq(system, immediate_move, rcond=None)[0]

        adjustments[state_counts == 0.0] = 0.0

        self.state_counts_ = state_counts
        self.Q_ = q
        self.R_ = r
        self.K_ = k
        self.immediate_move_vector_ = immediate_move
        self.adjustments_ = adjustments
        return self

    def get_adjustment(self, imbalance: float, spread: float) -> float:
        """Return the calibrated adjustment for a single state.

        Values outside the fitted support are clipped into the fixed bin ranges.
        If the resulting state was unseen during fitting, ``0.0`` is returned.
        """

        self._require_fitted()
        if not np.isfinite(imbalance) or not np.isfinite(spread):
            return 0.0

        imbalance_bin = self._imbalance_to_bin(float(imbalance))
        spread_bin = self._spread_to_bin(float(spread))
        state_id = self._state_id(spread_bin, imbalance_bin)
        if self.state_counts_[state_id] == 0.0:  # type: ignore[index]
            return 0.0
        return float(self.adjustments_[state_id])  # type: ignore[index]

    def transform(self, data: pd.DataFrame) -> pd.Series:
        """Return one calibrated adjustment per input row.

        The returned ``Series`` preserves the input index. Rows with invalid
        prices/sizes, locked/crossed markets, or non-positive total displayed
        size receive ``0.0``.
        """

        self._require_fitted()
        self._validate_columns(data)

        result = pd.Series(0.0, index=data.index, name="microprice_adjustment")
        features = self._calculate_features(data)
        valid = self._valid_feature_mask(features)
        if not valid.any():
            return result

        valid_features = features.loc[valid]
        spread_bins = self._spread_to_bins(valid_features["spread"].to_numpy())
        imbalance_bins = self._imbalance_to_bins(valid_features["imbalance"].to_numpy())
        states = self._state_ids(spread_bins, imbalance_bins)

        values = np.zeros(len(valid_features), dtype=float)
        seen = self.state_counts_[states] > 0.0  # type: ignore[index]
        values[seen] = self.adjustments_[states[seen]]  # type: ignore[index]
        result.loc[valid_features.index] = values
        return result

    def state_table(self) -> pd.DataFrame:
        """Return calibrated state counts and adjustments for all states."""

        self._require_fitted()
        rows = []
        for spread_bin in range(self.n_spread_bins):
            for imbalance_bin in range(self.n_imbalance_bins):
                state_id = self._state_id(spread_bin, imbalance_bin)
                rows.append(
                    {
                        "spread_bin": spread_bin,
                        "imbalance_bin": imbalance_bin,
                        "count": int(self.state_counts_[state_id]),  # type: ignore[index]
                        "adjustment": float(self.adjustments_[state_id]),  # type: ignore[index]
                    }
                )
        return pd.DataFrame(rows)

    def _prepare_fit_data(self, data: pd.DataFrame) -> pd.DataFrame:
        self._validate_columns(data)
        features = self._calculate_features(data)
        return features.loc[self._valid_feature_mask(features)].copy()

    def _validate_columns(self, data: pd.DataFrame) -> None:
        missing = [col for col in self.REQUIRED_COLUMNS if col not in data.columns]
        if missing:
            raise ValueError(f"missing required columns: {missing}")

    def _calculate_features(self, data: pd.DataFrame) -> pd.DataFrame:
        features = pd.DataFrame(index=data.index)
        for column in self.REQUIRED_COLUMNS:
            features[column] = pd.to_numeric(data[column], errors="coerce")

        features["mid_price"] = (features["bid_price"] + features["ask_price"]) / 2.0
        features["spread"] = features["ask_price"] - features["bid_price"]
        total_size = features["bid_size"] + features["ask_size"]
        features["imbalance"] = features["bid_size"] / total_size
        return features

    def _valid_feature_mask(self, features: pd.DataFrame) -> pd.Series:
        required = list(self.REQUIRED_COLUMNS)
        finite_required = np.isfinite(features[required]).all(axis=1)
        positive_spread = features["ask_price"] > features["bid_price"]
        positive_total_size = (features["bid_size"] + features["ask_size"]) > 0.0
        finite_features = np.isfinite(features[["mid_price", "spread", "imbalance"]]).all(axis=1)
        return finite_required & positive_spread & positive_total_size & finite_features

    def _infer_tick_size(self, clean: pd.DataFrame) -> float:
        prices = np.concatenate(
            [
                clean["bid_price"].to_numpy(dtype=float),
                clean["ask_price"].to_numpy(dtype=float),
            ]
        )
        unique_prices = np.unique(prices[np.isfinite(prices)])
        if len(unique_prices) < 2:
            raise ValueError("cannot infer tick_size from fewer than two unique prices")

        diffs = np.diff(np.sort(unique_prices))
        positive_diffs = diffs[diffs > 0.0]
        if positive_diffs.size == 0:
            raise ValueError("cannot infer tick_size from non-varying prices")
        return float(positive_diffs.min())

    def _fit_spread_quantiles(self, spreads: np.ndarray) -> np.ndarray:
        quantile_points = np.linspace(0.0, 1.0, self.n_spread_bins + 1)
        return np.quantile(spreads.astype(float), quantile_points)

    def _imbalance_to_bin(self, imbalance: float) -> int:
        clipped = min(max(float(imbalance), 0.0), 1.0)
        if clipped == 1.0:
            return self.n_imbalance_bins - 1
        return int(np.floor(clipped * self.n_imbalance_bins))

    def _imbalance_to_bins(self, imbalances: np.ndarray) -> np.ndarray:
        clipped = np.clip(imbalances.astype(float), 0.0, 1.0)
        bins = np.floor(clipped * self.n_imbalance_bins).astype(int)
        return np.clip(bins, 0, self.n_imbalance_bins - 1)

    def _spread_to_bin(self, spread: float) -> int:
        return int(self._spread_to_bins(np.array([spread], dtype=float))[0])

    def _spread_to_bins(self, spreads: np.ndarray) -> np.ndarray:
        self._require_spread_quantiles()
        cuts = self.spread_quantiles_[1:-1]  # type: ignore[index]
        bins = np.searchsorted(cuts, spreads.astype(float), side="right")
        return np.clip(bins, 0, self.n_spread_bins - 1).astype(int)

    def _state_id(self, spread_bin: int, imbalance_bin: int) -> int:
        return int(spread_bin) * self.n_imbalance_bins + int(imbalance_bin)

    def _state_ids(self, spread_bins: np.ndarray, imbalance_bins: np.ndarray) -> np.ndarray:
        return spread_bins.astype(int) * self.n_imbalance_bins + imbalance_bins.astype(int)

    def _require_fitted(self) -> None:
        if (
            self.adjustments_ is None
            or self.state_counts_ is None
            or self.spread_quantiles_ is None
            or self.Q_ is None
            or self.R_ is None
            or self.K_ is None
            or self.immediate_move_vector_ is None
        ):
            raise RuntimeError("MicropriceCalibrator must be fitted before use")

    def _require_spread_quantiles(self) -> None:
        if self.spread_quantiles_ is None:
            raise RuntimeError("spread quantiles are not fitted")
