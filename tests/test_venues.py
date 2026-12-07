"""Checks for the book shapes and saved snapshots. No test reads the blockchain.

Inputs in these tests are made up, except where a test says otherwise.
"""
from datetime import UTC, datetime

import pytest

from snapshot import (
    DATA_DIR,
    load_book,
    load_market_state,
    read_uncrossed,
    save_books,
    save_market_states,
)
from venues import MARKETS, Book, Level, MarketState

NOON = datetime(2026, 1, 5, 12, tzinfo=UTC)


def book(best_bid=99.0, **changes):
    values = {
        "venue": "phoenix",
        "symbol": "SOL",
        "bids": [Level(best_bid, 0.0, 2.0), Level(98.0, 1.0, 3.0)],
        "asks": [Level(101.0, 0.5, 0.5), Level(102.0, 4.0, 0.0)],
        "slot": 1000,
        "time_utc": NOON,
    }
    return Book(**(values | changes))


def test_book_without_a_tick_loads_from_older_files(tmp_path):
    path = tmp_path / "phoenix_book_2026-01-05.csv"
    save_books(path, [(book(), 1)])
    text = path.read_text().replace(",tick_usd", "").replace(",\n", "\n")  # old format
    path.write_text("\n".join(line.rsplit(",", 1)[0] for line in text.splitlines()) + "\n")
    assert load_book(path, "SOL").tick_usd is None


def test_levels_add_resting_and_spline_quantity():
    assert book().pairs("bids") == [(99.0, 2.0), (98.0, 4.0)]
    assert book().pairs("asks") == [(101.0, 1.0), (102.0, 4.0)]


@pytest.mark.parametrize(
    "best_bid, crossed", [(100.0, False), (101.0, True), (101.5, True)]
)
def test_locked_or_crossed_book_is_flagged(best_bid, crossed):
    assert book(best_bid).is_crossed is crossed


@pytest.mark.parametrize(
    "bids",
    [
        [],
        [Level(98.0, 1.0, 0.0), Level(99.0, 1.0, 0.0)],  # wrong order
        [Level(99.0, 1.0, 0.0), Level(99.0, 1.0, 0.0)],  # repeated price
        [Level(99.0, 0.0, 0.0)],  # empty level
        [Level(99.0, -1.0, 2.0)],
        [Level(-99.0, 1.0, 0.0)],
    ],
)
def test_rejects_bad_levels(bids):
    with pytest.raises(ValueError):
        book(bids=bids)


def fake_fetch(*best_bids):
    replies = iter(best_bids)
    return lambda symbol: (book(next(replies)), 0.00035)


def test_snapshot_reads_again_while_book_is_crossed():
    result, fee, attempts = read_uncrossed("SOL", fake_fetch(101.0, 102.0, 99.0), pause_seconds=0)
    assert (attempts, result.bids[0].price, fee) == (3, 99.0, 0.00035)


def test_snapshot_keeps_the_last_reading_of_a_book_that_stays_crossed():
    result, _, attempts = read_uncrossed("SOL", fake_fetch(101.0, 102.5), max_attempts=2, pause_seconds=0)
    assert attempts == 2 and result.is_crossed and result.bids[0].price == 102.5


def test_snapshot_round_trip_and_no_overwrite(tmp_path):
    original = book(tick_usd=0.01)
    book_path = tmp_path / "phoenix_book_2026-01-05.csv"
    save_books(book_path, [(original, 1)])
    assert load_book(book_path, "SOL") == original

    state = MarketState("phoenix", "SOL", 1000, NOON, 0.00035, 5.1308, 3600, NOON, NOON)
    state_path = tmp_path / "phoenix_market_2026-01-05.csv"
    save_market_states(state_path, [state])
    assert load_market_state(state_path, "SOL") == state

    with pytest.raises(FileExistsError):
        save_books(book_path, [(original, 1)])
    with pytest.raises(ValueError):
        load_book(book_path, "BTC")


def dated(pattern):
    return pytest.mark.parametrize("path", sorted(DATA_DIR.glob(pattern)), ids=lambda p: p.name)


@dated("phoenix_book_*.csv")
@pytest.mark.parametrize("symbol", MARKETS)
def test_saved_books_are_ordered_and_can_be_priced(path, symbol):
    saved = load_book(path, symbol)  # Book itself rejects unordered levels
    # An overlapping book may be saved, but needs its price step to be priced as a range
    assert not saved.is_crossed or saved.tick_usd
    assert saved.time_utc.date().isoformat() == path.stem.split("_")[-1]


@dated("phoenix_market_*.csv")
@pytest.mark.parametrize("symbol", MARKETS)
def test_saved_taker_fee_matches_docs_base_fee(path, symbol):
    # Phoenix docs: base taker fee 0.035% on non-FX markets
    assert load_market_state(path, symbol).taker_fee_fraction == pytest.approx(0.00035)
