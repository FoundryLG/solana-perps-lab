"""Read venue data from Solana accounts and convert it to one shape.

Read-only: no wallet, keys, transactions or venue APIs. No Streamlit code.

The Rust program in phoenix_reader/ downloads and decodes the accounts; this module runs it
and converts its output. Units: prices in USD per base unit, quantities in base units (for
example SOL), fees as fractions of notional, times in UTC.
"""
import json
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

MARKETS = ("SOL", "BTC", "ETH")
READER_MANIFEST = Path(__file__).parent / "phoenix_reader" / "Cargo.toml"


@dataclass(frozen=True)
class Level:
    """Quantity at one price, split by where the liquidity comes from."""

    price: float
    resting_quantity: float  # ordinary limit orders
    spline_quantity: float  # spline quotes, before trader risk limits (upper bound)

    @property
    def quantity(self) -> float:
        return self.resting_quantity + self.spline_quantity


@dataclass(frozen=True)
class Book:
    """Order book at one Solana slot. Levels are best price first."""

    venue: str
    symbol: str
    bids: list[Level]
    asks: list[Level]
    slot: int
    time_utc: datetime  # when this computer read the accounts

    @property
    def is_crossed(self) -> bool:
        """True if the best bid is at or above the best ask.

        Spline quotes from different traders can overlap. Phoenix moves them to "slide
        prices" before matching; that method is not published, so such a book is not priced.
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


def _levels(rows: list, side: str) -> list[Level]:
    levels = [Level(round(price, 10), resting, spline) for price, resting, spline in rows]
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
    return levels


def parse_phoenix(markets: list[dict], time_utc: datetime) -> list[tuple[Book, MarketState]]:
    """Convert the JSON printed by phoenix_reader."""
    result = []
    for market in markets:
        book = Book(
            "phoenix",
            market["symbol"],
            _levels(market["bids"], "bids"),
            _levels(market["asks"], "asks"),
            int(market["slot"]),
            time_utc,
        )
        funding = market["funding"]
        # Funding is stored in quote lots per base lot.
        usd_per_unit = market["quote_lot_usd"] / market["base_units_per_lot"]
        state = MarketState(
            "phoenix",
            market["symbol"],
            book.slot,
            time_utc,
            int(market["taker_fee_micro"]) / 1_000_000,
            int(funding["cumulative_funding_rate"]) * usd_per_unit,
            int(funding["funding_interval_seconds"]),
            datetime.fromtimestamp(int(funding["start_interval_timestamp"]), UTC),
            datetime.fromtimestamp(int(funding["last_funding_update_timestamp"]), UTC),
        )
        result.append((book, state))
    return result


def fetch_phoenix(symbols: tuple[str, ...] = MARKETS) -> list[tuple[Book, MarketState]]:
    """Run the Rust reader. Needs cargo; set SOLANA_RPC_URL to change the RPC server."""
    command = ["cargo", "run", "--quiet", "--release", "--locked"]
    command += ["--manifest-path", str(READER_MANIFEST), "--", *symbols]
    done = subprocess.run(command, capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        raise RuntimeError(f"phoenix_reader failed:\n{done.stderr.strip()}")
    return parse_phoenix(json.loads(done.stdout), datetime.now(UTC))
