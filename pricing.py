"""Pricing formulas for the app.

Keep this file free of Streamlit code so every function can be tested with pytest.

Order-book functions: price in USD per base unit (for example USD per SOL), quantity in
base units, costs in USD. A book side is a list of (price, quantity) pairs, best price
first: bids from high to low, asks from low to high.

Fees are fractions of traded notional: 0.00035 means 0.035%. Jupiter fees are quoted in
basis points (bps): 6 bps means 0.06%.

Jupiter formulas follow https://docs.jup.ag/user-docs/trade/perps/fees
"""
from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil, isclose, isfinite

Levels = Sequence[tuple[float, float]]


def _require_positive(name: str, value: float) -> None:
    if not isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number, got {value}")


def _check_levels(levels: Levels, side: str) -> None:
    """Raise ValueError unless prices and quantities are positive and best price comes first."""
    previous = None
    for price, quantity in levels:
        _require_positive("price", price)
        _require_positive("level quantity", quantity)
        if previous is not None:
            out_of_order = price < previous if side == "buy" else price > previous
            if out_of_order:
                raise ValueError("book levels must be ordered best price first")
        previous = price


def walk_book(levels: Levels, quantity: float, side: str) -> float | None:
    """Volume-weighted average fill price (USD per base unit) of a market order.

    side is "buy" (levels are asks) or "sell" (levels are bids). quantity is in base units.
    Returns None if the visible levels cannot fill the whole order: no partial fills.
    """
    if side not in ("buy", "sell"):
        raise ValueError('side must be "buy" or "sell"')
    _require_positive("quantity", quantity)
    _check_levels(levels, side)

    remaining, paid = quantity, 0.0
    for price, available in levels:
        taken = min(remaining, available)
        paid += taken * price
        remaining -= taken
        # Tolerance for floating-point leftovers when the order uses a level up exactly.
        if isclose(remaining, 0.0, abs_tol=quantity * 1e-12):
            return paid / (quantity - remaining)
    return None


def mid_price(bids: Levels, asks: Levels) -> float:
    """Midpoint of the best bid and best ask, in USD per base unit."""
    if not bids or not asks:
        raise ValueError("the book needs at least one bid and one ask")
    _check_levels(bids, "sell")
    _check_levels(asks, "buy")
    best_bid, best_ask = bids[0][0], asks[0][0]
    if best_bid >= best_ask:
        raise ValueError("crossed book: best bid must be below best ask")
    return (best_bid + best_ask) / 2


def slippage_cost(
    bids: Levels, asks: Levels, quantity: float, side: str, mid: float | None = None
) -> float | None:
    """Cost in USD of filling a market order away from a reference mid price.

    The reference is this book's own mid unless `mid` is given. Includes half the bid-ask
    spread plus the price impact of walking the book. Positive means a cost for both buys and
    sells. Returns None if the book cannot fill the order.
    """
    mid = mid_price(bids, asks) if mid is None else mid
    fill = walk_book(asks if side == "buy" else bids, quantity, side)
    if fill is None:
        return None
    per_unit = fill - mid if side == "buy" else mid - fill
    return per_unit * quantity


def to_bps(cost: float, notional: float) -> float:
    """A USD cost as basis points of a USD notional (1 bp = 0.01%)."""
    _require_positive("notional", notional)
    return cost / notional * 10_000


def trading_fee(quantity: float, fill_price: float, fee_fraction: float) -> float:
    """Exchange fee in USD on one trade: matched notional (quantity x fill price) x rate."""
    _require_positive("quantity", quantity)
    _require_positive("fill price", fill_price)
    if not isfinite(fee_fraction) or fee_fraction < 0 or fee_fraction >= 1:
        raise ValueError(f"fee must be a fraction between 0 and 1, got {fee_fraction}")
    return quantity * fill_price * fee_fraction


@dataclass(frozen=True)
class RoundTripCost:
    """Cost in USD of opening a position and closing it again, before funding."""

    buy_slippage: float
    sell_slippage: float
    buy_fee: float
    sell_fee: float
    buy_price: float  # average fill price, USD per base unit
    sell_price: float

    @property
    def total(self) -> float:
        return self.buy_slippage + self.sell_slippage + self.buy_fee + self.sell_fee


def round_trip_cost(
    bids: Levels, asks: Levels, quantity: float, fee_fraction: float, mid: float | None = None
) -> RoundTripCost | None:
    """Cost of buying and selling `quantity` base units against the same book.

    The same total applies to a long (buy, then sell) and a short (sell, then buy), because
    both legs use one snapshot. Funding is not included. Returns None if either side of the
    book cannot fill the order.
    """
    buy_price = walk_book(asks, quantity, "buy")
    sell_price = walk_book(bids, quantity, "sell")
    if buy_price is None or sell_price is None:
        return None
    return RoundTripCost(
        slippage_cost(bids, asks, quantity, "buy", mid),
        slippage_cost(bids, asks, quantity, "sell", mid),
        trading_fee(quantity, buy_price, fee_fraction),
        trading_fee(quantity, sell_price, fee_fraction),
        buy_price,
        sell_price,
    )


def resolve_overlap(
    bids: Levels, asks: Levels, tick: float | None, how: str
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Move overlapping quotes so that the best bid is below the best ask.

    Phoenix does this itself ("slide prices") but does not publish how, so two bounding cases
    are used. Let L be the best ask and H the best bid (an overlap means H >= L):
    - "tight": the cheapest resolution, with a one-tick spread centred on (L + H) / 2.
    - "wide": the costliest, assuming slide prices stay within one tick of the overlap: asks
      up to H move up to H + tick and bids down to L move down to L - tick.
    Moved quotes keep their quantity and join whatever is already at the new price. A book that
    does not overlap is returned unchanged.
    """
    if how not in ("tight", "wide"):
        raise ValueError('how must be "tight" or "wide"')
    if bids[0][0] < asks[0][0]:
        return list(bids), list(asks)
    if tick is None:
        raise ValueError("the price step is needed to price an overlapping book")
    _require_positive("tick", tick)
    high, low = bids[0][0], asks[0][0]
    if how == "tight":
        middle = (high + low) / 2
        ask_to, bid_to = middle + tick / 2, middle - tick / 2
    else:
        ask_to, bid_to = high + tick, low - tick

    def moved(levels: Levels, limit: float, target: float, is_ask: bool):
        merged: dict[float, float] = {}
        for price, quantity in levels:
            price = round(target if (price < limit if is_ask else price > limit) else price, 10)
            merged[price] = merged.get(price, 0.0) + quantity
        return sorted(merged.items(), reverse=not is_ask)

    return moved(bids, bid_to, bid_to, False), moved(asks, ask_to, ask_to, True)


def overlap_cost_range(
    bids: Levels, asks: Levels, tick: float | None, quantity: float, fee_fraction: float
) -> tuple[RoundTripCost, RoundTripCost] | None:
    """(lowest, highest) round-trip cost of a book whose quotes may overlap.

    Both use the middle of the best bid and best ask as the reference price, so the slippage
    rows are comparable; the total does not depend on it. For a book that does not overlap the
    two are equal. Returns None if either extreme cannot fill the order.
    """
    middle = (bids[0][0] + asks[0][0]) / 2
    costs = []
    for how in ("tight", "wide"):
        resolved_bids, resolved_asks = resolve_overlap(bids, asks, tick, how)
        costs.append(round_trip_cost(resolved_bids, resolved_asks, quantity, fee_fraction, middle))
    return (costs[0], costs[1]) if all(costs) else None


HOURS_PER_YEAR = 8_760
IMBALANCE_BUCKETS = 60  # one per second


@dataclass(frozen=True)
class JupiterFeeParams:
    """Fee settings of one Jupiter market, as stored in its custody account."""

    open_fee_bps: int
    close_fee_bps: int
    impact_scalar: int  # millionths of a USD
    imbalance_threshold_usd: float
    fee_factor: int  # 0 switches the additive fee off
    exponent: float
    max_fee_bps: int  # cap on base + linear + additive


@dataclass(frozen=True)
class TradeFee:
    """Fee of one Jupiter trade. total_bps includes the base fee and respects the cap."""

    size_usd: float
    base_bps: int
    linear_bps: int
    additive_bps: int
    total_bps: int

    @property
    def base_usd(self) -> float:
        return self.size_usd * self.base_bps / 10_000

    @property
    def price_impact_usd(self) -> float:
        return self.size_usd * (self.total_bps - self.base_bps) / 10_000

    @property
    def total_usd(self) -> float:
        return self.size_usd * self.total_bps / 10_000


def current_imbalance(buckets: Sequence[int], last_updated: int, now: int) -> float:
    """Net long-minus-short flow of the past 60 seconds, in USD.

    buckets are the 60 values of priceImpactBuffer.openInterest (millionths of a USD), where
    index = unix second % 60. last_updated and now are unix seconds. A bucket counts if the
    second it belongs to, at or before last_updated, is less than 60 seconds before now.
    """
    if len(buckets) != IMBALANCE_BUCKETS:
        raise ValueError(f"expected {IMBALANCE_BUCKETS} buckets, got {len(buckets)}")
    total = 0
    for index, value in enumerate(buckets):
        second = last_updated - (last_updated - index) % IMBALANCE_BUCKETS
        if now - second < IMBALANCE_BUCKETS:
            total += value
    return total / 1_000_000


def trade_flow(size_usd: float, direction: str, action: str) -> float:
    """Signed effect on the imbalance: open long and close short add, the others subtract."""
    if direction not in ("long", "short") or action not in ("open", "close"):
        raise ValueError('direction is "long" or "short"; action is "open" or "close"')
    return size_usd if (direction == "long") == (action == "open") else -size_usd


def jupiter_trade_fee(
    size_usd: float,
    direction: str,
    action: str,
    params: JupiterFeeParams,
    imbalance_usd: float = 0.0,
) -> TradeFee:
    """Base, linear and additive fee for opening or closing a position of size_usd.

    imbalance_usd is the imbalance before this trade.
    """
    _require_positive("size", size_usd)
    _require_positive("impact scalar", params.impact_scalar)
    if not isfinite(imbalance_usd):
        raise ValueError("imbalance must be a number")
    base = params.open_fee_bps if action == "open" else params.close_fee_bps
    after = imbalance_usd + trade_flow(size_usd, direction, action)

    # Whole basis points, rounded up, in integer arithmetic
    size_millionths = round(size_usd * 1_000_000)
    linear = -(-size_millionths * 10_000 // params.impact_scalar)

    additive = 0
    worse = abs(after) > abs(imbalance_usd) or after * imbalance_usd < 0
    if params.fee_factor and worse and abs(after) > params.imbalance_threshold_usd:
        penalty = ceil((abs(after) / params.imbalance_threshold_usd) ** params.exponent)
        additive = ceil(penalty / params.fee_factor)

    total = min(base + linear + additive, params.max_fee_bps)
    return TradeFee(size_usd, base, linear, additive, total)


def utilization(owned: float, locked: float, debt: float = 0.0) -> float:
    """Share of a Jupiter pool token in use. All three in the same units; debt counts in both."""
    if min(owned, locked, debt) < 0:
        raise ValueError("owned, locked and debt cannot be negative")
    owned, locked = owned + debt, locked + debt
    return locked / owned if owned > 0 and locked > 0 else 0.0


def jump_rate_yearly(
    used: float, minimum: float, target: float, maximum: float, target_utilization: float
) -> float:
    """Annual borrow rate (fraction, 0.10 = 10%) from the two-segment utilization curve."""
    if not 0 <= used <= 1:
        raise ValueError("utilization must be between 0 and 1")
    if not 0 < target_utilization < 1:
        raise ValueError("target utilization must be between 0 and 1")
    if used <= target_utilization:
        return minimum + (target - minimum) * used / target_utilization
    return target + (maximum - target) * (used - target_utilization) / (1 - target_utilization)


def borrow_cost(size_usd: float, hourly_rate: float, hours: float) -> float:
    """Borrow fee in USD on the full position size, holding the hourly rate (fraction) fixed."""
    _require_positive("size", size_usd)
    if not (isfinite(hourly_rate) and isfinite(hours)) or hourly_rate < 0 or hours < 0:
        raise ValueError("hourly rate and hours cannot be negative")
    return size_usd * hourly_rate * hours


@dataclass(frozen=True)
class JupiterRoundTrip:
    """Fees of opening and closing one Jupiter position, before borrow fees."""

    opening: TradeFee
    closing: TradeFee

    @property
    def total_usd(self) -> float:
        return self.opening.total_usd + self.closing.total_usd


def jupiter_round_trip(
    size_usd: float, direction: str, params: JupiterFeeParams, imbalance_usd: float
) -> JupiterRoundTrip:
    """Open at today's imbalance, close later assuming no other recent trades (imbalance 0)."""
    return JupiterRoundTrip(
        jupiter_trade_fee(size_usd, direction, "open", params, imbalance_usd),
        jupiter_trade_fee(size_usd, direction, "close", params, 0.0),
    )


@dataclass(frozen=True)
class HoldingCost:
    """What one venue costs to use: a cost to open and close plus a cost per hour held.

    low and high differ only when the venue's cost is uncertain (an overlapping Phoenix book).
    The hourly amount is signed: negative means the position earns money while it is held.
    """

    upfront_low: float
    upfront_high: float
    hourly: float

    def total(self, hours: float) -> tuple[float, float]:
        """(lowest, highest) total cost in USD after holding for `hours`."""
        if hours < 0:
            raise ValueError("hours cannot be negative")
        extra = self.hourly * hours
        return self.upfront_low + extra, self.upfront_high + extra


def cheaper_venue(first: HoldingCost, second: HoldingCost, hours: float) -> str:
    """"first" or "second" if one is cheaper even in its worst case, otherwise "unclear"."""
    first_low, first_high = first.total(hours)
    second_low, second_high = second.total(hours)
    if first_high < second_low:
        return "first"
    if second_high < first_low:
        return "second"
    return "unclear"


def breakeven_hours(
    upfront_first: float, hourly_first: float, upfront_second: float, hourly_second: float
) -> float | None:
    """Hours of holding after which the two totals are equal, or None if they never are.

    Totals are upfront + hourly x hours. None when the lines are parallel or cross before
    the position is opened (negative hours).
    """
    slope = hourly_first - hourly_second
    if isclose(slope, 0.0, abs_tol=1e-15):
        return None
    hours = (upfront_second - upfront_first) / slope
    return hours if hours > 0 else None


def verdicts_over_time(first: HoldingCost, second: HoldingCost) -> list[tuple[float, str]]:
    """How cheaper_venue's answer changes with holding time: [(from hours, answer), ...].

    The answer can only change where an end of one cost range equals an end of the other, so it
    is evaluated once between each pair of those times. Changes closer than 0.05 h are merged.
    """
    times = [0.0]
    for hours in sorted(
        h
        for a in (first.upfront_low, first.upfront_high)
        for b in (second.upfront_low, second.upfront_high)
        if (h := breakeven_hours(a, first.hourly, b, second.hourly)) is not None
    ):
        if hours - times[-1] >= 0.05:
            times.append(hours)
    answers = []
    for start, end in zip(times, [*times[1:], times[-1] + 2]):
        answer = cheaper_venue(first, second, (start + end) / 2)
        if not answers or answers[-1][1] != answer:
            answers.append((start, answer))
    return answers
