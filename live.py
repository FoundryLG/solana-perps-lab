"""Live readings for the page: one request for the SOL price and Jupiter, one for Phoenix books.

Standard library only. No Streamlit code: the page decides how long to reuse a reading.
Each reading backs off when the server fails (see rpc.Backoff).
"""
from dataclasses import dataclass
from datetime import UTC, datetime

import oracle
import phoenix
from jupiter import CLOCK, CUSTODIES, JupiterMarket, parse_jupiter
from rpc import Backoff, get_multiple_accounts
from venues import Book

_context_backoff = Backoff(base_seconds=2)
_book_backoff = Backoff(base_seconds=5)
_funding_backoff = Backoff(base_seconds=5)


@dataclass(frozen=True)
class LiveContext:
    """Whatever could be read from one request. A part that failed to decode is None."""

    slot: int
    read_at: datetime  # when this computer read it
    price: oracle.OraclePrice | None
    jupiter: dict[str, JupiterMarket] | None
    problems: list[str]


def _read_context() -> LiveContext:
    addresses = [*CUSTODIES.values(), CLOCK, *oracle.SOL_USD_ACCOUNTS]
    slot, accounts = get_multiple_accounts(addresses)
    split = len(CUSTODIES) + 1
    problems, price, markets = [], None, None
    try:
        price = oracle.newest_price(accounts[split:])
    except ValueError as problem:
        problems.append(f"SOL price: {problem}")
    try:
        markets = {m.symbol: m for m in parse_jupiter(slot, accounts[:split])}
    except ValueError as problem:
        problems.append(f"Jupiter: {problem}")
    return LiveContext(slot, datetime.now(UTC), price, markets, problems)


def fetch_context() -> LiveContext:
    """SOL price and all Jupiter markets, in one request."""
    return _context_backoff.run(_read_context)


def fetch_book(symbol: str) -> tuple[Book, float]:
    """Phoenix book (about 1.6 MB) and taker fee of one market."""
    return _book_backoff.run(lambda: phoenix.fetch_book(symbol))


def fetch_funding(symbol: str, index_price_usd: float) -> float:
    """Projected Phoenix funding in USD per base unit per hour (positive: longs pay)."""
    return _funding_backoff.run(lambda: phoenix.fetch_funding(symbol, index_price_usd))

