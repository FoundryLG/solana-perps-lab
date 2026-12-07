"""Phoenix numbers checked by hand against the saved 2026-12-01 snapshot (Jacob Shelton).

Every expected value below was worked out by hand from the rows of the saved files in data/
and from Phoenix's published documentation, not by calling the code under test:

- Fees: https://docs.phoenix.trade/phoenix/matching-engine/fees (taker 0.035% on perps).
- Funding: https://docs.phoenix.trade/phoenix/margin-and-risk/funding-rate
  F = P + clamp(I - P, -R, R), an 8-hour rate; each hour pays F / 8 of the index price.
  Crypto markets: I = 0.01%, R = 0.05%.

The rest of the Phoenix checks (decoder and funding code against Phoenix's own Rust code)
are in test_phoenix.py and test_funding.py. docs/phoenix-verification.md summarizes them all.
"""
import csv

import pytest

from funding import FundingState, projected_settlement
from pricing import overlap_cost_range, round_trip_cost, to_bps
from snapshot import (
    DATA_DIR,
    load_book,
    load_market_state,
    saved_funding_per_hour,
)

BOOK = DATA_DIR / "phoenix_book_2026-12-01.csv"
MARKET = DATA_DIR / "phoenix_market_2026-12-01.csv"
FUNDING = DATA_DIR / "phoenix_funding_2026-12-01.csv"

# One lot of funding, in USD per base unit: a quote lot (0.000001 USD) per base lot.
# SOL base lots are 0.01 SOL, BTC 0.0001 BTC, ETH 0.001 ETH (base_lot_decimals 2, 4, 3).
LOT_USD = {"SOL": 1e-6 / 1e-2, "BTC": 1e-6 / 1e-4, "ETH": 1e-6 / 1e-3}


# ---- 1. Round trip: buy and sell 150 SOL against the saved book (18:34:59 UTC) ----
# Top of the saved SOL book (price USD, quantity SOL):
#   asks 73.27 x 19, 73.28 x 39, 73.29 x 77, 73.30 x 95.53
#   bids 73.26 x 114.53, 73.25 x 448.41
# Mid = (73.26 + 73.27) / 2 = 73.265
# Buy 150:  19 x 73.27 + 39 x 73.28 + 77 x 73.29 + 15 x 73.30
#         = 1,392.13 + 2,857.92 + 5,643.33 + 1,099.50 = 10,992.88 USD paid
#           average 10,992.88 / 150 = 73.2858667
# Sell 150: 114.53 x 73.26 + 35.47 x 73.25 = 8,390.4678 + 2,598.1775 = 10,988.6453 USD received
#           average 10,988.6453 / 150 = 73.2576353
# Slippage from mid: buy 10,992.88 - 73.265 x 150 = 3.13;  sell 10,989.75 - 10,988.6453 = 1.1047
# Fees at 0.035%: 10,992.88 x 0.00035 = 3.847508;  10,988.6453 x 0.00035 = 3.846025855
# Total = 3.13 + 1.1047 + 3.847508 + 3.846025855 = 11.928233855 USD
#       = 11.928233855 / (150 x 73.265) x 10,000 = 10.854 bp of the position
HAND_TOTAL = 11.928233855


def saved_sol():
    book = load_book(BOOK, "SOL")
    fee = load_market_state(MARKET, "SOL").taker_fee_fraction
    return book.pairs("bids"), book.pairs("asks"), fee


def test_round_trip_150_sol_matches_hand_calculation():
    bids, asks, fee = saved_sol()
    assert fee == pytest.approx(0.00035)  # Phoenix docs: taker 3.5 bps
    cost = round_trip_cost(bids, asks, 150.0, fee)
    assert cost.buy_price == pytest.approx(10_992.88 / 150, rel=1e-12)
    assert cost.sell_price == pytest.approx(10_988.6453 / 150, rel=1e-12)
    assert cost.buy_slippage == pytest.approx(3.13, abs=1e-9)
    assert cost.sell_slippage == pytest.approx(1.1047, abs=1e-9)
    assert cost.buy_fee == pytest.approx(3.847508, abs=1e-9)
    assert cost.sell_fee == pytest.approx(3.846025855, abs=1e-9)
    assert cost.total == pytest.approx(HAND_TOTAL, abs=1e-9)
    assert to_bps(cost.total, 150 * 73.265) == pytest.approx(10.854, abs=0.001)


def test_page_formula_gives_the_same_number_on_this_book():
    # The page prices every book through overlap_cost_range. This book does not overlap,
    # so its low and high must both equal the hand total.
    bids, asks, fee = saved_sol()
    low, high = overlap_cost_range(bids, asks, None, 150.0, fee)
    assert low.total == pytest.approx(HAND_TOTAL, abs=1e-9)
    assert high.total == pytest.approx(HAND_TOTAL, abs=1e-9)


# ---- 2. Funding: the code against the published formula, worked in plain arithmetic ----
# Saved at 21:44:35 UTC; the interval started 21:00:00 (1796158800) and the accumulator was
# last updated at 1796161473: 2,673 s into the hour, 927 s before it settles.
# Premium integrated to the end of the hour = acc + last_diff x 927 (quote lots per base lot x s)
# P (8-hour rate) = that integral / (index price in lots x 3,600 s)
#   SOL: (-555,805 - 300 x 927) / (7,323,000 / 10 x 3,600) = -0.0316%
#   BTC: (8,235 + 100 x 927) / (6,034,150 x 3,600)          = +0.0005%
#   ETH: (-1,332,777 - 700 x 927) / (1,679,250 x 3,600)     = -0.0328%
# All three are within R = 0.05% of I = 0.01%, so F = P + (I - P) = I = 0.01% per 8 hours.
# Hourly payment = index price x 0.01% / 8:
#   SOL 73.23 x 0.0000125 = 0.000915375 USD per SOL   (9.15 lots of 0.0001 USD)
#   BTC 60,341.5 x 0.0000125 = 0.754269 USD per BTC   (75.43 lots of 0.01 USD)
#   ETH 1,679.25 x 0.0000125 = 0.020991 USD per ETH   (20.99 lots of 0.001 USD)
# Phoenix settles whole lots and carries the rounding to the next hour (the "remainder"
# field), so the code may differ from the formula by less than one lot.
DOCS_HOURLY_USD = {"SOL": 0.000915375, "BTC": 0.75426875, "ETH": 0.020990625}


@pytest.mark.parametrize("symbol", DOCS_HOURLY_USD)
def test_funding_projection_matches_docs_formula_within_one_lot(symbol):
    code_usd, read_at = saved_funding_per_hour(FUNDING, symbol)
    assert read_at.isoformat().startswith("2026-12-01T21:44")
    assert abs(code_usd - DOCS_HOURLY_USD[symbol]) < LOT_USD[symbol]
    assert code_usd > 0  # positive: longs pay shorts, as the docs' interest-only case says


# ---- 3. The projection against funding Phoenix actually settled (the data itself) ----
# Running funding total, in lots, from the two saved files:
#   phoenix_market (18:34:57 UTC): SOL 5.1308 / 0.0001 = 51,308; BTC 710.88 / 0.01 = 71,088;
#                                  ETH -21.838 / 0.001 = -21,838
#   phoenix_funding (21:44:33 UTC): SOL 51,336; BTC 71,315; ETH -21,777
# Three hourly settlements in between (19:00, 20:00, 21:00):
#   SOL 28 lots = 9.33 per hour; BTC 227 = 75.67 per hour; ETH 61 = 20.33 per hour.
# Projection for the 22:00 settlement: SOL 9, BTC 75, ETH 21 lots. Different hours, so this
# only shows the projection is in line with what was really paid; it holds within one lot.
REALIZED_LOTS_3H = {"SOL": 28, "BTC": 227, "ETH": 61}
PROJECTED_LOTS = {"SOL": 9, "BTC": 75, "ETH": 21}


@pytest.mark.parametrize("symbol", REALIZED_LOTS_3H)
def test_settled_funding_in_the_saved_files_matches_the_hand_count(symbol):
    start_usd = load_market_state(MARKET, symbol).cumulative_funding_usd_per_unit
    with FUNDING.open(newline="") as file:
        end_lots = next(int(r["cumulative"]) for r in csv.DictReader(file) if r["symbol"] == symbol)
    assert end_lots - round(start_usd / LOT_USD[symbol]) == REALIZED_LOTS_3H[symbol]


@pytest.mark.parametrize("symbol", PROJECTED_LOTS)
def test_projection_is_within_one_lot_of_the_earlier_hourly_average(symbol):
    projected_usd, _ = saved_funding_per_hour(FUNDING, symbol)
    projected_lots = round(projected_usd / LOT_USD[symbol])
    assert projected_lots == PROJECTED_LOTS[symbol]
    assert abs(projected_lots - REALIZED_LOTS_3H[symbol] / 3) < 1


# ---- 4. The band, when it does bind (made-up numbers, worked by hand) ----
# Price 100 USD = 100,000,000 lots (6 quote decimals, 0 base decimals), one full hour.
# Premium P = -0.20% per 8 h: F = -0.20% + clamp(0.01% + 0.20%, -0.05%, 0.05%) = -0.15%.
# Hourly = 100 x -0.15% / 8 = -0.01875 USD per unit = -18,750 lots: shorts pay longs.
def test_negative_premium_beyond_the_band_by_hand():
    price_lots = 100_000_000
    state = FundingState(
        accumulated=int(price_lots * -0.002 * 3_600), last_diff=0, cumulative=0,
        start_timestamp=0, last_update_timestamp=3_600, interval_seconds=3_600,
        period_seconds=28_800, max_rate=10**12, divisor=1, clamp_center=100,
        clamp_radius=500, remainder=0,
    )
    assert projected_settlement(state, price_lots) == -18_750
