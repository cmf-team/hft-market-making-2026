import math

import pytest

from domain_types import LOBUpdate
from strategy import AvellanedaStoikovStrategy


class FixedCalibrator:
    def __init__(self, adjustment: float) -> None:
        self.adjustment = adjustment
        self.calls = []

    def get_adjustment(self, imbalance: float, spread: float) -> float:
        self.calls.append((imbalance, spread))
        return self.adjustment


def lob(
    bid_price: float = 100.0,
    ask_price: float = 101.0,
    bid_size: float = 30.0,
    ask_size: float = 70.0,
) -> LOBUpdate:
    return LOBUpdate(
        bid_price=bid_price,
        ask_price=ask_price,
        bid_size=bid_size,
        ask_size=ask_size,
        timestamp=1,
    )


def test_compute_quotes_uses_microprice_adjustment() -> None:
    calibrator = FixedCalibrator(adjustment=0.25)
    strategy = AvellanedaStoikovStrategy(
        gamma=0.1,
        sigma=2.0,
        T=1.0,
        k=1.5,
        microprice_calibrator=calibrator,
    )

    quote = strategy.compute_quotes(lob(), inventory=0.0, time_left=0.5)

    assert quote.microprice == 100.75
    assert quote.reservation_price == quote.microprice
    assert calibrator.calls == [(0.3, 1.0)]


def test_positive_inventory_lowers_reservation_price() -> None:
    strategy = AvellanedaStoikovStrategy(
        gamma=0.2,
        sigma=1.5,
        T=1.0,
        k=2.0,
        microprice_calibrator=FixedCalibrator(0.0),
    )

    flat = strategy.compute_quotes(lob(), inventory=0.0, time_left=0.8)
    long = strategy.compute_quotes(lob(), inventory=4.0, time_left=0.8)

    expected_penalty = 4.0 * 0.2 * 1.5**2 * 0.8
    assert long.reservation_price == pytest.approx(flat.reservation_price - expected_penalty)
    assert long.bid_price < flat.bid_price
    assert long.ask_price < flat.ask_price


def test_half_spread_uses_as_formula() -> None:
    gamma = 0.1
    sigma = 2.0
    time_left = 0.5
    k = 1.5
    strategy = AvellanedaStoikovStrategy(
        gamma=gamma,
        sigma=sigma,
        T=1.0,
        k=k,
        microprice_calibrator=FixedCalibrator(0.0),
    )

    quote = strategy.compute_quotes(lob(), inventory=0.0, time_left=time_left)

    expected_half_spread = 0.5 * gamma * sigma**2 * time_left
    expected_half_spread += math.log1p(gamma / k) / gamma
    assert quote.half_spread == pytest.approx(expected_half_spread)
    assert quote.ask_price - quote.bid_price == pytest.approx(2.0 * expected_half_spread)


def test_time_left_is_clamped_to_horizon() -> None:
    strategy = AvellanedaStoikovStrategy(
        gamma=0.1,
        sigma=1.0,
        T=1.0,
        k=1.0,
        microprice_calibrator=FixedCalibrator(0.0),
    )

    horizon_quote = strategy.compute_quotes(lob(), inventory=1.0, time_left=1.0)
    oversized_quote = strategy.compute_quotes(lob(), inventory=1.0, time_left=10.0)
    expired_quote = strategy.compute_quotes(lob(), inventory=1.0, time_left=-5.0)

    assert oversized_quote == horizon_quote
    assert expired_quote.reservation_price == pytest.approx(100.5)


def test_invalid_parameters_are_rejected() -> None:
    calibrator = FixedCalibrator(0.0)

    with pytest.raises(ValueError, match="gamma"):
        AvellanedaStoikovStrategy(0.0, 1.0, 1.0, 1.0, calibrator)
    with pytest.raises(ValueError, match="sigma"):
        AvellanedaStoikovStrategy(0.1, -1.0, 1.0, 1.0, calibrator)
    with pytest.raises(ValueError, match="T"):
        AvellanedaStoikovStrategy(0.1, 1.0, 0.0, 1.0, calibrator)
    with pytest.raises(ValueError, match="k"):
        AvellanedaStoikovStrategy(0.1, 1.0, 1.0, 0.0, calibrator)


def test_invalid_lob_is_rejected() -> None:
    strategy = AvellanedaStoikovStrategy(
        gamma=0.1,
        sigma=1.0,
        T=1.0,
        k=1.0,
        microprice_calibrator=FixedCalibrator(0.0),
    )

    with pytest.raises(ValueError, match="ask_price > bid_price"):
        strategy.compute_quotes(lob(bid_price=101.0, ask_price=101.0), 0.0, 1.0)

    with pytest.raises(ValueError, match="positive displayed size"):
        strategy.compute_quotes(lob(bid_size=0.0, ask_size=0.0), 0.0, 1.0)
