"""Checks for the order-book cost functions.

The books below are made up to exercise the code. They are not market data. Expected values
come from another method (cumulative depth with numpy) or from identities.
"""
import numpy as np
import pytest

from pricing import mid_price, slippage_cost, to_bps, walk_book

BIDS = [(99.0, 2.0), (98.5, 5.0), (97.0, 10.0)]
ASKS = [(101.0, 1.0), (101.5, 4.0), (103.0, 10.0)]


def vwap_by_cumulative_depth(levels, quantity):
    """Second method: total cost is piecewise linear in cumulative quantity."""
    prices, sizes = np.array(levels).T
    depth = np.concatenate([[0.0], np.cumsum(sizes)])
    cost = np.concatenate([[0.0], np.cumsum(prices * sizes)])
    return np.interp(quantity, depth, cost) / quantity


@pytest.mark.parametrize("levels, side", [(ASKS, "buy"), (BIDS, "sell")])
@pytest.mark.parametrize("quantity", [0.3, 1.0, 2.5, 7.0, 14.9])
def test_fill_price_matches_cumulative_depth_method(levels, side, quantity):
    expected = vwap_by_cumulative_depth(levels, quantity)
    assert walk_book(levels, quantity, side) == pytest.approx(expected, rel=1e-12)


def test_order_inside_top_level_fills_at_top_price():
    assert walk_book(ASKS, 0.5, "buy") == pytest.approx(101.0)
    assert walk_book(BIDS, 2.0, "sell") == pytest.approx(99.0)


def test_order_using_all_depth_fills_despite_float_rounding():
    levels = [(10.0, 0.1), (11.0, 0.2)]  # 0.1 + 0.2 is not exactly 0.3 in floating point
    assert walk_book(levels, 0.3, "buy") is not None


def test_order_beyond_visible_depth_cannot_fill():
    assert walk_book(ASKS, 15.01, "buy") is None
    assert slippage_cost(BIDS, ASKS, 17.01, "sell") is None
    assert walk_book([], 1.0, "buy") is None


def test_zero_spread_and_top_level_size_cost_nothing():
    # With bid and ask arbitrarily close to 100, a small order costs (almost) nothing
    bids, asks = [(100.0 - 1e-9, 5.0)], [(100.0 + 1e-9, 5.0)]
    assert slippage_cost(bids, asks, 1.0, "buy") == pytest.approx(0.0, abs=1e-8)


def test_top_of_book_round_trip_costs_the_spread():
    # Identity: buying then selling a small size loses (ask - bid) per unit
    quantity = 0.5
    total = slippage_cost(BIDS, ASKS, quantity, "buy") + slippage_cost(BIDS, ASKS, quantity, "sell")
    assert total == pytest.approx((ASKS[0][0] - BIDS[0][0]) * quantity)


@pytest.mark.parametrize("side", ["buy", "sell"])
def test_cost_per_unit_never_falls_as_size_grows(side):
    quantities = np.linspace(0.1, 14.9, 60)
    per_unit = [slippage_cost(BIDS, ASKS, q, side) / q for q in quantities]
    assert min(per_unit) >= 0
    assert all(later >= earlier - 1e-12 for earlier, later in zip(per_unit, per_unit[1:]))


def test_mirrored_book_gives_same_buy_and_sell_cost():
    # Reflect every price around the mid: buying one book equals selling the other
    mid = mid_price(BIDS, ASKS)
    bids = [(2 * mid - p, q) for p, q in ASKS]
    asks = [(2 * mid - p, q) for p, q in BIDS]
    assert slippage_cost(BIDS, ASKS, 6.0, "buy") == pytest.approx(
        slippage_cost(bids, asks, 6.0, "sell")
    )


def test_basis_points_definition():
    # 1 bp = 0.01% of notional, so a cost equal to the notional is 10,000 bp
    assert to_bps(500.0, 500.0) == pytest.approx(10_000)


@pytest.mark.parametrize("quantity", [0.0, -1.0, float("nan"), float("inf")])
def test_rejects_bad_quantity(quantity):
    with pytest.raises(ValueError):
        walk_book(ASKS, quantity, "buy")


@pytest.mark.parametrize(
    "bids, asks",
    [
        ([], ASKS),  # empty side
        ([(102.0, 1.0)], ASKS),  # crossed
        (BIDS[::-1], ASKS),  # bids in the wrong order
        (BIDS, ASKS[::-1]),  # asks in the wrong order
        (BIDS, [(101.0, 0.0)]),  # zero-size level
    ],
)
def test_rejects_bad_book(bids, asks):
    with pytest.raises(ValueError):
        slippage_cost(bids, asks, 1.0, "buy")


def test_rejects_unknown_side():
    with pytest.raises(ValueError):
        walk_book(ASKS, 1.0, "long")
