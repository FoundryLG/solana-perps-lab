"""Pricing formulas for the app.

Keep this file free of Streamlit code so every function can be tested with pytest.

Order-book functions: price in USD per base unit (for example USD per SOL), quantity in
base units, costs in USD. A book side is a list of (price, quantity) pairs, best price
first: bids from high to low, asks from low to high.

Black-Scholes functions (template starter, used by app.py until the new page replaces
it): S and K in index points or dollars, r and sigma as decimals per year (0.05, not 5),
T in years.
"""
from collections.abc import Sequence
from math import erf, exp, isclose, isfinite, log, sqrt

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


def norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function N(x)."""
    return 0.5 * (1.0 + erf(x / sqrt(2.0)))


def bs_d1_d2(S: float, K: float, r: float, sigma: float, T: float) -> tuple[float, float]:
    """Black-Scholes-Merton d1 and d2 (no dividends)."""
    if S <= 0 or K <= 0 or sigma <= 0 or T <= 0:
        raise ValueError("S, K, sigma and T must be positive")
    d1 = (log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * sqrt(T))
    return d1, d1 - sigma * sqrt(T)


def bs_call(S: float, K: float, r: float, sigma: float, T: float) -> float:
    """European call price under Black-Scholes-Merton (no dividends)."""
    d1, d2 = bs_d1_d2(S, K, r, sigma, T)
    return S * norm_cdf(d1) - K * exp(-r * T) * norm_cdf(d2)


def bs_put(S: float, K: float, r: float, sigma: float, T: float) -> float:
    """European put price under Black-Scholes-Merton (no dividends)."""
    d1, d2 = bs_d1_d2(S, K, r, sigma, T)
    return K * exp(-r * T) * norm_cdf(-d2) - S * norm_cdf(-d1)
