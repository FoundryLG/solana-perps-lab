"""Save and load dated market data files in data/.

Run:  python snapshot.py

Saves today's Jupiter settings and Phoenix books, market state and funding. Python only.

Each Phoenix market is read up to 5 times until its book is not crossed (see
venues.Book.is_crossed); the number of reads is saved with it. A book that is still crossed is
saved as it is.
"""
import csv
import time
from collections.abc import Callable
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path

from jupiter import JupiterMarket, fetch_jupiter
from pricing import JupiterFeeParams
import phoenix
from funding import FundingState, projected_usd_per_unit_per_hour
from venues import MARKETS, Book, Level, MarketState

DATA_DIR = Path(__file__).parent / "data"
BOOK_FIELDS = [
    "symbol",
    "side",
    "price_usd",
    "resting_quantity_base",
    "spline_quantity_base",
    "slot",
    "time_utc",
    "read_attempts",
    "tick_usd",
]
STATE_FIELDS = [
    "symbol",
    "slot",
    "time_utc",
    "taker_fee_fraction",
    "cumulative_funding_usd_per_unit",
    "funding_interval_seconds",
    "interval_start_utc",
    "last_funding_update_utc",
]


def read_uncrossed(
    symbol: str,
    fetch: Callable = phoenix.fetch_book,
    max_attempts: int = 5,
    pause_seconds: float = 1.0,
) -> tuple[Book, float, int]:
    """Read one market, trying again for a book that is not crossed.

    Returns (book, taker fee, number of reads). If every read is crossed, the last one is
    returned anyway: the app prices an overlapping book as a range. Overlap can last a long
    time (SOL was overlapped in 38 of 40 reads on 2026-12-01), so more reads rarely help.
    """
    for attempt in range(1, max_attempts + 1):
        book, taker_fee = fetch(symbol)
        if not book.is_crossed or attempt == max_attempts:
            return book, taker_fee, attempt
        time.sleep(pause_seconds)  # also respects the public RPC server's rate limits


def _write(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Mode "x" refuses to overwrite: a dated snapshot never changes once saved.
    with path.open("x", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def latest_snapshot(data_dir: Path = DATA_DIR) -> tuple[Path, Path]:
    """The newest date that has both a book file and a market file."""
    for book_path in sorted(data_dir.glob("phoenix_book_*.csv"), reverse=True):
        state_path = data_dir / book_path.name.replace("_book_", "_market_")
        if state_path.exists():
            return book_path, state_path
    raise FileNotFoundError("no saved snapshot in data/: run python snapshot.py")


def latest_jupiter_snapshot(data_dir: Path = DATA_DIR) -> Path:
    paths = sorted(data_dir.glob("jupiter_custody_*.csv"))
    if not paths:
        raise FileNotFoundError("no saved Jupiter snapshot in data/: run python snapshot.py")
    return paths[-1]


def _read(path: Path, symbol: str) -> list[dict]:
    with path.open(newline="") as file:
        rows = [row for row in csv.DictReader(file) if row["symbol"] == symbol]
    if not rows:
        raise ValueError(f"{path.name} has no {symbol} data")
    return rows


def save_books(path: Path, books: list[tuple[Book, int]]) -> None:
    """books is a list of (Book, read_attempts)."""
    rows = [
        {
            "symbol": book.symbol,
            "side": side,
            "price_usd": level.price,
            "resting_quantity_base": level.resting_quantity,
            "spline_quantity_base": level.spline_quantity,
            "slot": book.slot,
            "time_utc": book.time_utc.isoformat(),
            "read_attempts": attempts,
            "tick_usd": book.tick_usd,
        }
        for book, attempts in books
        for side, levels in (("bid", book.bids), ("ask", book.asks))
        for level in levels
    ]
    _write(path, BOOK_FIELDS, rows)


def load_book(path: Path, symbol: str) -> Book:
    """Read one book back. The venue is the first part of the file name."""
    rows = _read(path, symbol)
    bids, asks = (
        [
            Level(
                float(r["price_usd"]),
                float(r["resting_quantity_base"]),
                float(r["spline_quantity_base"]),
            )
            for r in rows
            if r["side"] == side
        ]
        for side in ("bid", "ask")
    )
    venue = path.name.split("_")[0]
    time_utc = datetime.fromisoformat(rows[0]["time_utc"])
    tick = rows[0].get("tick_usd") or None  # older files have no tick column
    return Book(
        venue, symbol, bids, asks, int(rows[0]["slot"]), time_utc, float(tick) if tick else None
    )


def save_market_states(path: Path, states: list[MarketState]) -> None:
    rows = []
    for state in states:
        row = {field: getattr(state, field) for field in STATE_FIELDS}
        for field, value in row.items():
            if isinstance(value, datetime):
                row[field] = value.isoformat()
        rows.append(row)
    _write(path, STATE_FIELDS, rows)


def load_market_state(path: Path, symbol: str) -> MarketState:
    row = _read(path, symbol)[0]
    return MarketState(
        path.name.split("_")[0],
        symbol,
        int(row["slot"]),
        datetime.fromisoformat(row["time_utc"]),
        float(row["taker_fee_fraction"]),
        float(row["cumulative_funding_usd_per_unit"]),
        int(row["funding_interval_seconds"]),
        datetime.fromisoformat(row["interval_start_utc"]),
        datetime.fromisoformat(row["last_funding_update_utc"]),
    )


FUNDING_FIELDS = ["symbol", "slot", "time_utc", "index_price_usd", "quote_decimals", "base_lot_decimals"] + [
    field.name for field in fields(FundingState)
]


def save_funding(
    path: Path, rows: list[tuple[str, int, datetime, float, int, int, FundingState]]
) -> None:
    """rows are (symbol, slot, time, index price in USD, quote decimals, base lot decimals, state)."""
    _write(
        path,
        FUNDING_FIELDS,
        [
            {"symbol": symbol, "slot": slot, "time_utc": time_utc.isoformat(),
             "index_price_usd": index_price, "quote_decimals": quote_decimals,
             "base_lot_decimals": base_decimals, **asdict(state)}
            for symbol, slot, time_utc, index_price, quote_decimals, base_decimals, state in rows
        ],
    )


def saved_funding_per_hour(path: Path, symbol: str) -> tuple[float, datetime]:
    """(projected funding in USD per base unit per hour, time it was read), from a saved file."""
    row = _read(path, symbol)[0]
    state = FundingState(**{f.name: int(row[f.name]) for f in fields(FundingState)})
    rate = projected_usd_per_unit_per_hour(
        state, float(row["index_price_usd"]), int(row["quote_decimals"]), int(row["base_lot_decimals"])
    )
    return rate, datetime.fromisoformat(row["time_utc"])


def latest_funding_snapshot(data_dir: Path = DATA_DIR) -> Path:
    paths = sorted(data_dir.glob("phoenix_funding_*.csv"))
    if not paths:
        raise FileNotFoundError("no saved funding snapshot in data/: run python snapshot.py")
    return paths[-1]


PARAM_FIELDS = [field.name for field in fields(JupiterFeeParams)]
JUPITER_FIELDS = [
    field.name for field in fields(JupiterMarket) if field.name != "params"
] + PARAM_FIELDS


def save_jupiter(path: Path, markets: list[JupiterMarket]) -> None:
    rows = []
    for market in markets:
        row = asdict(market)
        row |= row.pop("params")
        row["time_utc"] = market.time_utc.isoformat()
        rows.append(row)
    _write(path, JUPITER_FIELDS, rows)


def load_jupiter(path: Path, symbol: str) -> JupiterMarket:
    row = _read(path, symbol)[0]
    # Each column converts back with the type its field was declared with
    params = JupiterFeeParams(**{f.name: f.type(row[f.name]) for f in fields(JupiterFeeParams)})
    values = {
        f.name: f.type(row[f.name])
        for f in fields(JupiterMarket)
        if f.name not in ("params", "time_utc")
    }
    return JupiterMarket(
        params=params, time_utc=datetime.fromisoformat(row["time_utc"]), **values
    )


def save_phoenix_today(today: str) -> None:
    book_path = DATA_DIR / f"phoenix_book_{today}.csv"
    state_path = DATA_DIR / f"phoenix_market_{today}.csv"
    if book_path.exists() or state_path.exists():
        print("Phoenix: already saved today. Nothing changed.")
        return
    # Read everything first, so a failed request leaves no half-saved snapshot.
    readings = [read_uncrossed(symbol) for symbol in MARKETS]
    states = phoenix.fetch_market_states({book.symbol: fee for book, fee, _ in readings})
    save_books(book_path, [(book, attempts) for book, _, attempts in readings])
    save_market_states(state_path, states)
    for book, _, attempts in readings:
        state = "still overlapping after" if book.is_crossed else "uncrossed on"
        print(f"{book.symbol}: slot {book.slot}, {state} read {attempts}")
    print(f"Saved {book_path.name} and {state_path.name}")


def save_funding_today(today: str) -> None:
    path = DATA_DIR / f"phoenix_funding_{today}.csv"
    if path.exists():
        print("Phoenix funding: already saved today. Nothing changed.")
        return
    markets, quote_decimals, slot = phoenix.read_market_list()
    now = datetime.now(UTC)
    rows = []
    for symbol in MARKETS:
        book, _ = phoenix.fetch_book(symbol)  # only for the index price: it scales a clamp band
        index_price = (book.bids[0].price + book.asks[0].price) / 2
        info = markets[symbol]
        rows.append((symbol, slot, now, index_price, quote_decimals, info.base_lot_decimals, info.funding))
    save_funding(path, rows)
    print(f"Saved {path.name}")


def save_jupiter_today(today: str) -> None:
    path = DATA_DIR / f"jupiter_custody_{today}.csv"
    if path.exists():
        print("Jupiter: already saved today. Nothing changed.")
        return
    markets = fetch_jupiter()
    if len(markets) != len(MARKETS):
        raise ValueError("Jupiter is closed to new positions in a market: nothing saved")
    save_jupiter(path, markets)
    print(f"Saved {path.name}")


def main() -> None:
    today = datetime.now(UTC).date().isoformat()  # file names use the UTC date
    save_jupiter_today(today)
    save_phoenix_today(today)
    save_funding_today(today)


if __name__ == "__main__":
    main()
