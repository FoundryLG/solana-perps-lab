"""Checks for pricing a book whose quotes overlap. The books are made up."""
import pytest

from pricing import overlap_cost_range, resolve_overlap, round_trip_cost

TICK = 0.01
# Best ask 100.00 (L) is below best bid 100.02 (H): the quotes overlap by two ticks
BIDS = [(100.02, 5.0), (100.00, 5.0)]
ASKS = [(100.00, 5.0), (100.03, 5.0)]


def test_tight_resolution_by_hand():
    # L = 100.00, H = 100.02, middle 100.01; one-tick spread: asks below 100.015 go to 100.015,
    # bids above 100.005 go to 100.005. Ask 100.03 and bid 100.00 are not moved.
    bids, asks = resolve_overlap(BIDS, ASKS, TICK, "tight")
    assert bids == [(100.005, 5.0), (100.0, 5.0)]
    assert asks == [(100.015, 5.0), (100.03, 5.0)]


def test_wide_resolution_by_hand():
    # asks up to H move to H + tick = 100.03 and join the ask already there; bids down to
    # L move to L - tick = 99.99 and merge with each other.
    bids, asks = resolve_overlap(BIDS, ASKS, TICK, "wide")
    assert bids == [(99.99, 10.0)]
    assert asks == [(100.03, 10.0)]


def test_cost_range_by_hand():
    # One unit, no fee. Tight: buy 100.015, sell 100.005, cost 0.01. Wide: buy 100.03,
    # sell 99.99, cost 0.04.
    low, high = overlap_cost_range(BIDS, ASKS, TICK, 1.0, 0.0)
    assert low.total == pytest.approx(0.01)
    assert high.total == pytest.approx(0.04)


def test_fees_are_added_to_both_ends():
    low, high = overlap_cost_range(BIDS, ASKS, TICK, 1.0, 0.001)
    assert low.total == pytest.approx(0.01 + 0.001 * (100.015 + 100.005))
    assert high.total == pytest.approx(0.04 + 0.001 * (100.03 + 99.99))


def test_total_does_not_depend_on_the_reference_price():
    # The middle only decides how the cost is split between buying and selling
    bids, asks = resolve_overlap(BIDS, ASKS, TICK, "wide")
    result = round_trip_cost(bids, asks, 2.0, 0.0)
    shifted = round_trip_cost(bids, asks, 2.0, 0.0, mid=95.0)
    assert result.total == pytest.approx(shifted.total)


def test_a_book_that_does_not_overlap_is_unchanged_and_the_range_collapses():
    bids, asks = [(99.0, 2.0), (98.5, 5.0)], [(101.0, 1.0), (101.5, 4.0)]
    for how in ("tight", "wide"):
        assert resolve_overlap(bids, asks, TICK, how) == (bids, asks)
    low, high = overlap_cost_range(bids, asks, TICK, 3.0, 0.00035)
    expected = round_trip_cost(bids, asks, 3.0, 0.00035)
    assert low.total == high.total == pytest.approx(expected.total)


@pytest.mark.parametrize("quantity", [0.5, 3.0, 9.0, 10.0])
def test_low_never_exceeds_high_and_wide_quantity_is_conserved(quantity):
    low, high = overlap_cost_range(BIDS, ASKS, TICK, quantity, 0.00035)
    assert low.total <= high.total
    for how in ("tight", "wide"):
        bids, asks = resolve_overlap(BIDS, ASKS, TICK, how)
        assert sum(q for _, q in bids) == sum(q for _, q in BIDS)
        assert sum(q for _, q in asks) == sum(q for _, q in ASKS)
        assert bids[0][0] < asks[0][0]  # no longer overlapping


def test_cannot_fill_when_a_resolved_side_is_too_thin():
    assert overlap_cost_range(BIDS, ASKS, TICK, 11.0, 0.0) is None  # only 10 on each side


def test_overlap_needs_a_tick_but_an_ordinary_book_does_not():
    bids, asks = [(99.0, 2.0)], [(101.0, 1.0)]
    assert overlap_cost_range(bids, asks, None, 0.5, 0.0) is not None
    with pytest.raises(ValueError):
        overlap_cost_range(BIDS, ASKS, None, 1.0, 0.0)


def test_rejects_bad_inputs():
    with pytest.raises(ValueError):
        resolve_overlap(BIDS, ASKS, 0.0, "tight")
    with pytest.raises(ValueError):
        resolve_overlap(BIDS, ASKS, TICK, "medium")
