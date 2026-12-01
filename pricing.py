"""Pricing formulas for the app.

Keep this file free of Streamlit code so every function can be tested with pytest.

Order-book functions: price in USD per base unit (for example USD per SOL), quantity in
base units, costs in USD. A book side is a list of (price, quantity) pairs, best price
first: bids from high to low, asks from low to high.

Fees are fractions of traded notional: 0.00035 means 0.035%.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from math import isclose, isfinite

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


def slippage_cost(bids: Levels, asks: Levels, quantity: float, side: str) -> float | None:
    """Cost in USD of filling a market order away from this book's mid price.

    Includes half the bid-ask spread plus the price impact of walking the book. Positive
    means a cost for both buys and sells. Returns None if the book cannot fill the order.
    """
    mid = mid_price(bids, asks)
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
    bids: Levels, asks: Levels, quantity: float, fee_fraction: float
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
        slippage_cost(bids, asks, quantity, "buy"),
        slippage_cost(bids, asks, quantity, "sell"),
        trading_fee(quantity, buy_price, fee_fraction),
        trading_fee(quantity, sell_price, fee_fraction),
        buy_price,
        sell_price,
    )
