"""Checks for the funding projection. Compared with Phoenix's own Rust calculator on real
account bytes, and with the documented formula worked by hand."""
import gzip
import json
from pathlib import Path

import pytest

from funding import FundingState, funding_cost, projected_settlement, projected_usd_per_unit_per_hour

PATH = Path(__file__).parent / "fixtures" / "phoenix_accounts_2026-12-01.json.gz"
FIXTURE = json.loads(gzip.decompress(PATH.read_bytes()))


def state(**changes):
    # Phoenix's crypto settings: interest 0.01% (100), band 0.05% (500), 8-hour period
    values = dict(accumulated=0, last_diff=0, cumulative=0, start_timestamp=3_600 * 100,
                  last_update_timestamp=3_600 * 100, interval_seconds=3_600, period_seconds=28_800,
                  max_rate=10**12, divisor=1, clamp_center=100, clamp_radius=500, remainder=0)
    return FundingState(**(values | changes))


PRICE = 100_000_000  # 100 USD in quote lots per base lot, with 6 quote decimals and 0 base decimals


def test_no_premium_pays_the_interest_rate_only():
    # Docs: with zero premium F = 0.01% per 8 hours, and each hour pays 1/8 of it:
    # 0.01% / 8 = 0.00125% of the price. 100 USD x 0.0000125 = 0.00125 USD
    usd = projected_usd_per_unit_per_hour(state(), 100.0, 6, 0)
    assert usd == pytest.approx(0.00125)


def test_premium_inside_the_band_changes_nothing():
    # Docs: F = P + clamp(I - P, -R, R). P = 0.03% is within R of I = 0.01%, so F = I
    elapsed, price_lots = 3_600, PRICE
    premium_acc = int(price_lots * 0.0003 * elapsed)
    settled = state(start_timestamp=0, last_update_timestamp=elapsed, accumulated=premium_acc)
    assert projected_usd_per_unit_per_hour(settled, 100.0, 6, 0) == pytest.approx(0.00125, rel=1e-3)


def test_premium_beyond_the_band_is_reduced_by_the_band_radius():
    # Docs example: P = 0.20% -> F = 0.20% + clamp(0.01% - 0.20%, -0.05%, 0.05%) = 0.15% per 8 h
    # Hourly: 0.15% / 8 of 100 USD = 0.01875 USD
    elapsed = 3_600
    premium_acc = int(PRICE * 0.002 * elapsed)
    settled = state(start_timestamp=0, last_update_timestamp=elapsed, accumulated=premium_acc)
    assert projected_usd_per_unit_per_hour(settled, 100.0, 6, 0) == pytest.approx(0.01875, rel=1e-3)


def test_negative_premium_mirrors_it():
    elapsed = 3_600
    premium_acc = int(PRICE * -0.002 * elapsed)
    settled = state(start_timestamp=0, last_update_timestamp=elapsed, accumulated=premium_acc)
    # F = -0.20% + clamp(0.01% + 0.20%, -0.05%, 0.05%) = -0.15% per 8 h
    assert projected_usd_per_unit_per_hour(settled, 100.0, 6, 0) == pytest.approx(-0.01875, rel=1e-3)


def test_the_cap_limits_a_settled_rate():
    huge = state(start_timestamp=0, last_update_timestamp=3_600, accumulated=10**18, max_rate=1_000)
    assert projected_settlement(huge, PRICE) == 1_000


def test_projection_extends_the_current_premium_to_the_next_hour():
    # 30 minutes in, premium 0.2% so far and still 0.2%: same answer as a full hour of it
    half = state(start_timestamp=0, last_update_timestamp=1_800,
                 accumulated=int(PRICE * 0.002 * 1_800), last_diff=int(PRICE * 0.002))
    full = state(start_timestamp=0, last_update_timestamp=3_600, accumulated=int(PRICE * 0.002 * 3_600))
    assert projected_settlement(half, PRICE) == pytest.approx(projected_settlement(full, PRICE), abs=1)


@pytest.mark.parametrize("rust", FIXTURE["rust_output"], ids=lambda r: r["symbol"])
def test_matches_phoenix_rust_calculator_on_real_accounts(rust):
    theirs = rust["funding"]
    ours = FundingState(
        int(theirs["acc"]), int(theirs["last_diff"]), int(theirs["cumulative_funding_rate"]),
        int(theirs["start_interval_timestamp"]), int(theirs["last_funding_update_timestamp"]),
        int(theirs["funding_interval_seconds"]), int(theirs["funding_period_seconds"]),
        int(theirs["max_funding_rate"]), theirs["funding_divisor"], theirs["funding_clamp_center"],
        theirs["funding_clamp_band_radius"], theirs["funding_remainder"],
    )
    decimals = round(-__import__("math").log10(rust["base_units_per_lot"]))
    ours_usd = projected_usd_per_unit_per_hour(ours, rust["index_price"], 6, decimals)
    assert ours_usd == pytest.approx(rust["projected_usd_per_unit"], rel=1e-9, abs=1e-12)


def test_funding_cost_signs():
    assert funding_cost(10, "long", 0.002, 24) == pytest.approx(0.48)
    assert funding_cost(10, "short", 0.002, 24) == pytest.approx(-0.48)  # a short receives it
    assert funding_cost(10, "long", -0.002, 24) == pytest.approx(-0.48)


@pytest.mark.parametrize("args", [(0, "long", 0.1, 1), (1, "up", 0.1, 1), (1, "long", 0.1, -1)])
def test_funding_cost_rejects_bad_input(args):
    with pytest.raises(ValueError):
        funding_cost(*args)


def test_projection_rejects_bad_settings():
    with pytest.raises(ValueError):
        projected_settlement(state(interval_seconds=0), PRICE)
