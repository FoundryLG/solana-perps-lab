"""Phoenix funding: the amount that will settle for the current hour. Pure formulas.

A port of the projection in Phoenix's MIT-licensed Rust code (rust/math/src/funding.rs in
https://github.com/Ellipsis-Labs/rise-public). Documented in
https://docs.phoenix.trade/phoenix/margin-and-risk/funding-rate: positive funding means longs
pay shorts. tests/test_funding.py checks it against that code and against the documented
formula worked by hand.

Quantities in quote lots per base lot ("lots") unless a name says USD. Times in unix seconds.
"""
from dataclasses import dataclass

HUNDREDTH_BPS = 1_000_000  # clamp settings are in hundredths of a basis point of the price


@dataclass(frozen=True)
class FundingState:
    """The funding accumulator of one market, as stored on Solana."""

    accumulated: int  # premium integrated over the interval so far (lots x seconds)
    last_diff: int  # the premium right now (lots)
    cumulative: int  # running total of settled funding (lots)
    start_timestamp: int  # start of the current interval
    last_update_timestamp: int
    interval_seconds: int  # how often funding settles (3600)
    period_seconds: int  # the period its rate is quoted over (28800: 8 hours)
    max_rate: int  # cap on a settled rate (lots)
    divisor: int
    clamp_center: int  # the interest component, hundredths of a bp of the price
    clamp_radius: int
    remainder: int  # rounding carried from the last settlement


def _divide(numerator: int, denominator: int) -> int:
    """Integer division that rounds toward zero, like Rust's `/`."""
    quotient = abs(numerator) // abs(denominator)
    return quotient if (numerator >= 0) == (denominator > 0) else -quotient


def _clamp_to_band(premium: int, seconds: int, price_lots: int, center: int, radius: int) -> int:
    """Apply the funding band to a whole interval's integrated premium."""
    if radius == 0:
        return premium
    scaled = price_lots * seconds
    middle, half_width = scaled * center // HUNDREDTH_BPS, scaled * radius // HUNDREDTH_BPS
    return premium + max(-half_width, min(half_width, middle - premium))


def projected_settlement(state: FundingState, index_price_lots: int) -> int:
    """Funding (lots per base lot) that settles at the next hour if the premium now persists.

    index_price_lots is the index price in quote lots per base lot; it only scales the band.
    """
    if state.interval_seconds <= 0 or state.period_seconds <= 0 or index_price_lots <= 0:
        raise ValueError("interval, period and index price must be positive")
    elapsed = max(state.last_update_timestamp - state.start_timestamp, 0)
    boundary = (state.start_timestamp + state.interval_seconds) // state.interval_seconds
    until_boundary = max(boundary * state.interval_seconds - state.last_update_timestamp, 0)
    projected = state.accumulated + state.last_diff * until_boundary
    band = _clamp_to_band(
        projected - state.remainder,
        elapsed + until_boundary,
        index_price_lots,
        state.clamp_center,
        state.clamp_radius,
    )
    settled = _divide(band, max(state.divisor, 1)) + state.remainder
    limit = state.max_rate * state.period_seconds
    return _divide(max(-limit, min(limit, settled)), state.period_seconds)


def projected_usd_per_unit_per_hour(
    state: FundingState, index_price_usd: float, quote_decimals: int, base_lot_decimals: int
) -> float:
    """Projected funding per base unit per hour, in USD. Positive: longs pay, shorts receive."""
    price_lots = round(index_price_usd * 10**quote_decimals / 10**base_lot_decimals)
    lots = projected_settlement(state, price_lots)
    usd_per_unit = lots / 10**quote_decimals * 10**base_lot_decimals
    return usd_per_unit * 3_600 / state.interval_seconds


def funding_cost(
    quantity: float, direction: str, usd_per_unit_per_hour: float, hours: float
) -> float:
    """Funding paid in USD (negative means received) for holding `quantity` units for `hours`.

    The hourly amount is held constant, which is an assumption.
    """
    if direction not in ("long", "short"):
        raise ValueError('direction is "long" or "short"')
    if quantity <= 0 or hours < 0:
        raise ValueError("quantity must be positive and hours cannot be negative")
    sign = 1 if direction == "long" else -1
    return sign * quantity * usd_per_unit_per_hour * hours
