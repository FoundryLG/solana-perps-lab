"""Checks for fees and round-trip cost. The books are made up; they are not market data."""
import pytest

from pricing import round_trip_cost, trading_fee

BIDS = [(99.0, 2.0), (98.5, 5.0), (97.0, 10.0)]
ASKS = [(101.0, 1.0), (101.5, 4.0), (103.0, 10.0)]


def test_fee_matches_phoenix_docs_example():
    # https://docs.phoenix.trade/phoenix/matching-engine/fees:
    # 10,000 USDC traded as taker at 0.035% pays 3.50 USDC
    assert trading_fee(100.0, 100.0, 0.00035) == pytest.approx(3.50)


def test_round_trip_equals_money_paid_minus_money_received():
    # Second method: buy cost + both fees - sale proceeds must equal the total cost
    quantity, fee = 6.0, 0.001
    cost = round_trip_cost(BIDS, ASKS, quantity, fee)
    paid, received = quantity * cost.buy_price, quantity * cost.sell_price
    assert cost.total == pytest.approx(paid - received + fee * (paid + received))


def test_zero_fee_small_order_costs_the_spread():
    cost = round_trip_cost(BIDS, ASKS, 0.5, 0.0)
    assert cost.total == pytest.approx((101.0 - 99.0) * 0.5)


def test_cost_per_unit_rises_with_size():
    per_unit = [round_trip_cost(BIDS, ASKS, q, 0.00035).total / q for q in (0.5, 3.0, 9.0, 14.0)]
    assert per_unit == sorted(per_unit)


def test_cannot_fill_if_either_side_is_too_thin():
    assert round_trip_cost(BIDS, ASKS, 16.0, 0.0) is None  # asks hold 15, bids 17


@pytest.mark.parametrize("fee", [-0.001, 1.0, 35.0, float("nan")])
def test_rejects_fee_that_is_not_a_fraction(fee):
    with pytest.raises(ValueError):
        trading_fee(1.0, 100.0, fee)
