"""Checks for comparing venues over a holding period. Numbers are made up."""
import pytest

from pricing import HoldingCost, breakeven_hours, cheaper_venue, verdicts_over_time


def test_total_is_upfront_plus_hourly_times_hours():
    cost = HoldingCost(10.0, 12.0, 0.5)
    assert cost.total(0) == (10.0, 12.0)
    assert cost.total(4) == (12.0, 14.0)


def test_a_negative_hourly_amount_is_earned_while_held():
    assert HoldingCost(5.0, 5.0, -0.25).total(8) == (3.0, 3.0)


def test_breakeven_by_hand():
    # A: 10 up front + 1 per hour. B: 4 up front + 2 per hour. Equal when 10 + h = 4 + 2h: h = 6
    assert breakeven_hours(10, 1, 4, 2) == pytest.approx(6.0)
    assert 10 + 6 * 1 == 4 + 6 * 2


def test_no_breakeven_when_parallel_or_in_the_past():
    assert breakeven_hours(10, 1, 4, 1) is None  # same hourly cost
    assert breakeven_hours(10, 2, 4, 1) is None  # lines would cross at -6 hours
    assert breakeven_hours(4, 2, 10, 1) == pytest.approx(6.0)


def test_cheaper_venue_uses_the_worst_case_of_a_range():
    narrow = HoldingCost(10.0, 11.0, 0.0)
    wide = HoldingCost(9.0, 14.0, 0.0)
    other = HoldingCost(12.0, 12.0, 0.0)
    assert cheaper_venue(narrow, other, 0) == "first"  # 11 < 12
    assert cheaper_venue(other, narrow, 0) == "second"
    assert cheaper_venue(wide, other, 0) == "unclear"  # 9..14 includes 12


def test_cheaper_venue_can_change_with_holding_time():
    front_loaded = HoldingCost(10.0, 10.0, 0.0)
    pay_as_you_go = HoldingCost(4.0, 4.0, 2.0)
    assert cheaper_venue(front_loaded, pay_as_you_go, 1) == "second"
    assert cheaper_venue(front_loaded, pay_as_you_go, 10) == "first"


def test_negative_hours_are_rejected():
    with pytest.raises(ValueError):
        HoldingCost(1.0, 1.0, 1.0).total(-1)


def test_verdict_over_time_when_only_one_end_of_the_range_crosses():
    # By hand: Phoenix 11 to 20 upfront, flat; second venue 17 upfront plus 0.1 an hour.
    # Unclear until 17 + 0.1 h = 20, at 30 h; Phoenix cheaper afterwards
    answers = verdicts_over_time(HoldingCost(11, 20, 0.0), HoldingCost(17, 17, 0.1))
    assert [a for _, a in answers] == ["unclear", "first"]
    assert answers[1][0] == pytest.approx(30)


def test_verdict_over_time_with_both_ends_crossing():
    # By hand: second reaches 12 at 20 h and 14 at 40 h
    answers = verdicts_over_time(HoldingCost(12, 14, 0.0), HoldingCost(10, 10, 0.1))
    assert [a for _, a in answers] == ["second", "unclear", "first"]
    assert [h for h, _ in answers] == pytest.approx([0, 20, 40])
