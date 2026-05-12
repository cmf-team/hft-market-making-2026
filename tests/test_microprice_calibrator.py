import numpy as np
import pandas as pd

from microprice_calibrator import MicropriceCalibrator


def make_quote(
    bid_price: float,
    ask_price: float,
    imbalance: float,
    total_size: float = 100.0,
) -> dict[str, float]:
    bid_size = total_size * imbalance
    ask_size = total_size - bid_size
    return {
        "bid_price": bid_price,
        "ask_price": ask_price,
        "bid_size": bid_size,
        "ask_size": ask_size,
    }


def test_imbalance_bin_boundaries() -> None:
    calibrator = MicropriceCalibrator(n_imbalance_bins=10)

    assert calibrator._imbalance_to_bin(0.0) == 0
    assert calibrator._imbalance_to_bin(np.nextafter(0.1, 0.0)) == 0
    assert calibrator._imbalance_to_bin(0.1) == 1
    assert calibrator._imbalance_to_bin(0.999999) == 9
    assert calibrator._imbalance_to_bin(1.0) == 9
    assert calibrator._imbalance_to_bin(-0.5) == 0
    assert calibrator._imbalance_to_bin(1.5) == 9


def test_positive_imbalance_with_upward_moves_produces_positive_adjustment() -> None:
    data = pd.DataFrame(
        [
            make_quote(100.0, 101.0, 0.9),
            make_quote(101.0, 102.0, 0.9),
            make_quote(102.0, 103.0, 0.9),
            make_quote(103.0, 104.0, 0.9),
        ]
    )

    calibrator = MicropriceCalibrator().fit(data)

    assert calibrator.get_adjustment(imbalance=0.9, spread=1.0) > 0.0


def test_unseen_states_return_zero_adjustment() -> None:
    data = pd.DataFrame(
        [
            make_quote(100.0, 101.0, 0.9),
            make_quote(101.0, 102.0, 0.9),
            make_quote(102.0, 103.0, 0.9),
        ]
    )
    calibrator = MicropriceCalibrator().fit(data)

    assert calibrator.get_adjustment(imbalance=0.05, spread=1.0) == 0.0

    transformed = calibrator.transform(pd.DataFrame([make_quote(200.0, 201.0, 0.05)]))
    assert transformed.iloc[0] == 0.0


def test_no_raw_sequence_lookahead_beyond_next_transition_is_used() -> None:
    data = pd.DataFrame(
        [
            make_quote(100.0, 101.0, 0.2),
            make_quote(100.0, 101.0, 0.8),
            make_quote(101.0, 102.0, 0.8),
        ]
    )
    calibrator = MicropriceCalibrator().fit(data)

    spread_bin = calibrator._spread_to_bin(1.0)
    low_imbalance_state = calibrator._state_id(
        spread_bin=spread_bin,
        imbalance_bin=calibrator._imbalance_to_bin(0.2),
    )
    high_imbalance_state = calibrator._state_id(
        spread_bin=spread_bin,
        imbalance_bin=calibrator._imbalance_to_bin(0.8),
    )

    assert calibrator.immediate_move_vector_[low_imbalance_state] == 0.0
    assert calibrator.Q_[low_imbalance_state, high_imbalance_state] == 1.0
    assert calibrator.immediate_move_vector_[high_imbalance_state] > 0.0


def test_absorbing_matrix_and_price_move_vector_define_immediate_move() -> None:
    data = pd.DataFrame(
        [
            make_quote(100.0, 101.0, 0.8),
            make_quote(101.0, 102.0, 0.8),
            make_quote(100.0, 101.0, 0.2),
        ]
    )

    calibrator = MicropriceCalibrator().fit(data)

    assert calibrator.R_.shape == (calibrator.n_states, 2)
    assert calibrator.K_.tolist() == [-1.0, 1.0]
    np.testing.assert_allclose(calibrator.immediate_move_vector_, calibrator.R_ @ calibrator.K_)


def test_fit_drops_invalid_rows_and_preserves_clean_order() -> None:
    data = pd.DataFrame(
        [
            make_quote(100.0, 101.0, 0.9),
            make_quote(101.0, 100.0, 0.9),
            make_quote(np.nan, 102.0, 0.9),
            make_quote(101.0, 102.0, 0.9),
        ]
    )

    calibrator = MicropriceCalibrator().fit(data)

    assert calibrator.get_adjustment(imbalance=0.9, spread=1.0) > 0.0
    assert calibrator.state_table()["count"].sum() == 2


def test_fit_coerces_malformed_numeric_strings_to_invalid_rows() -> None:
    data = pd.DataFrame(
        [
            make_quote(100.0, 101.0, 0.9),
            {
                "bid_price": "bad",
                "ask_price": 102.0,
                "bid_size": 10.0,
                "ask_size": 10.0,
            },
            make_quote(101.0, 102.0, 0.9),
        ]
    )

    calibrator = MicropriceCalibrator().fit(data)

    assert calibrator.get_adjustment(imbalance=0.9, spread=1.0) > 0.0
    assert calibrator.state_table()["count"].sum() == 2
