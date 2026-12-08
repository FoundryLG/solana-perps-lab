"""The shapes the app uses for venue data. No network, no Streamlit.

Units: prices in USD per base unit, quantities in base units (for example SOL), fees as
fractions of notional, times in UTC. Readers: phoenix.py, jupiter.py, oracle.py.
"""
from dataclasses import dataclass
from datetime import datetime

MARKETS = ("SOL", "BTC", "ETH")


@dataclass(frozen=True)
class Level:
    """Quantity at one price, split by where the liquidity comes from."""

    price: float
    resting_quantity: float  # ordinary limit orders
    spline_quantity: float  # spline quotes, before trader risk limits (upper bound)

    @property
    def quantity(self) -> float:
        return self.resting_quantity + self.spline_quantity


def _check_side(levels: list[Level], side: str) -> None:
    if not levels:
        raise ValueError(f"the book has no {side}")
    if any(
        v.price <= 0 or v.resting_quantity < 0 or v.spline_quantity < 0 or v.quantity <= 0
        for v in levels
    ):
        raise ValueError(f"{side} contain a non-positive price or quantity")
    prices = [level.price for level in levels]
    if prices != sorted(set(prices), reverse=side == "bids"):
        raise ValueError(f"{side} are not ordered best price first")


@dataclass(frozen=True)
class Book:
    """Order book at one Solana slot. Levels are best price first."""

    venue: str
    symbol: str
    bids: list[Level]
    asks: list[Level]
    slot: int
    time_utc: datetime  # when this computer read the accounts
    tick_usd: float | None = None  # price step; needed to price an overlapping book

    def __post_init__(self) -> None:
        _check_side(self.bids, "bids")
        _check_side(self.asks, "asks")

    @property
    def is_crossed(self) -> bool:
        """True if the best bid is at or above the best ask.

        Spline quotes from different traders can overlap. Phoenix moves them to "slide
        prices" before matching; that method is not published, so such a book is priced as a range.
        """
        return self.bids[0].price >= self.asks[0].price

    def pairs(self, side: str) -> list[tuple[float, float]]:
        """(price, quantity) pairs for pricing.py. side is "bids" or "asks"."""
        return [(level.price, level.quantity) for level in getattr(self, side)]


@dataclass(frozen=True)
class MarketState:
    """Fee and funding settings of one market at one Solana slot."""

    venue: str
    symbol: str
    slot: int
    time_utc: datetime
    taker_fee_fraction: float  # base rate: 0.00035 means 0.035% of notional
    # Running total of funding in USD per base unit. The change between two readings is
    # what one base unit paid in between; positive means longs paid.
    cumulative_funding_usd_per_unit: float
    funding_interval_seconds: int
    interval_start_utc: datetime
    last_funding_update_utc: datetime
