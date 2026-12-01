"""Checks for data conversion and saved snapshots. No test reads the blockchain.

Inputs in these tests are made up. The fee example and the tick and lot conversions are
checked against Phoenix's docs or by a second route.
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
from venues import MARKETS, parse_phoenix

NOON = datetime(2026, 1, 5, 12, tzinfo=UTC)


def reader_output(**changes):
    market = {
        "symbol": "SOL",
        "slot": 1000,
        "bids": [[99.0, 0.0, 2.0], [98.0, 1.0, 3.0]],
        "asks": [[101.0, 0.5, 0.5], [102.0, 4.0, 0.0]],
        "taker_fee_micro": 350,
        "quote_lot_usd": 1e-6,
        "base_units_per_lot": 0.01,
        "funding": {
            "cumulative_funding_rate": "50000",
            "funding_interval_seconds": "3600",
            "start_interval_timestamp": str(int(NOON.timestamp())),
            "last_funding_update_timestamp": str(int(NOON.timestamp()) + 60),
        },
    }
    return [market | changes]


def parse(**changes):
    [(book, state)] = parse_phoenix(reader_output(**changes), NOON)
    return book, state


def test_levels_add_resting_and_spline_quantity():
    book, _ = parse()
    assert book.pairs("bids") == [(99.0, 2.0), (98.0, 4.0)]
    assert book.pairs("asks") == [(101.0, 1.0), (102.0, 4.0)]


def test_taker_fee_matches_docs_example():
    # https://docs.phoenix.trade/phoenix/matching-engine/fees:
    # a 10,000 USDC taker trade pays 3.50 USDC
    _, state = parse()
    assert 10_000 * state.taker_fee_fraction == pytest.approx(3.50)


def test_funding_total_converts_from_lots_to_usd_per_unit():
    # By hand: 50,000 quote lots per base lot. One SOL is 100 base lots and one quote lot is
    # 0.000001 USD, so 50,000 x 100 x 0.000001 = 5 USD per SOL.
    _, state = parse()
    assert state.cumulative_funding_usd_per_unit == pytest.approx(5.0)
    assert state.interval_start_utc == NOON


@pytest.mark.parametrize(
    "bids, crossed",
    [([[100.0, 1.0, 0.0]], False), ([[101.0, 1.0, 0.0]], True), ([[101.5, 1.0, 0.0]], True)],
)
def test_locked_or_crossed_book_is_flagged(bids, crossed):
    book, _ = parse(bids=bids)
    assert book.is_crossed is crossed


@pytest.mark.parametrize(
    "bids",
    [
        [],
        [[98.0, 1.0, 0.0], [99.0, 1.0, 0.0]],  # wrong order
        [[99.0, 1.0, 0.0], [99.0, 1.0, 0.0]],  # repeated price
        [[99.0, 0.0, 0.0]],  # empty level
        [[99.0, -1.0, 2.0]],
    ],
)
def test_rejects_bad_levels(bids):
    with pytest.raises(ValueError):
        parse(bids=bids)


def fake_fetch(*best_bids):
    replies = iter(best_bids)
    return lambda symbols: parse_phoenix(reader_output(bids=[[next(replies), 1.0, 0.0]]), NOON)


def test_snapshot_reads_again_while_book_is_crossed():
    book, _, attempts = read_uncrossed("SOL", fake_fetch(101.0, 102.0, 99.0), pause_seconds=0)
    assert (attempts, book.bids[0].price) == (3, 99.0)


def test_snapshot_gives_up_on_a_book_that_stays_crossed():
    with pytest.raises(RuntimeError):
        read_uncrossed("SOL", fake_fetch(101.0, 101.0), max_attempts=2, pause_seconds=0)


def test_snapshot_round_trip_and_no_overwrite(tmp_path):
    book, state = parse()
    book_path = tmp_path / "phoenix_book_2026-01-05.csv"
    save_books(book_path, [(book, 1)])
    assert load_book(book_path, "SOL") == book

    state_path = tmp_path / "phoenix_market_2026-01-05.csv"
    save_market_states(state_path, [state])
    assert load_market_state(state_path, "SOL") == state

    with pytest.raises(FileExistsError):
        save_books(book_path, [(book, 1)])
    with pytest.raises(ValueError):
        load_book(book_path, "BTC")


def dated(pattern):
    return pytest.mark.parametrize("path", sorted(DATA_DIR.glob(pattern)), ids=lambda p: p.name)


@dated("phoenix_book_*.csv")
@pytest.mark.parametrize("symbol", MARKETS)
def test_saved_books_are_ordered_and_uncrossed(path, symbol):
    book = load_book(path, symbol)
    bid_prices = [level.price for level in book.bids]
    ask_prices = [level.price for level in book.asks]
    assert bid_prices == sorted(bid_prices, reverse=True)
    assert ask_prices == sorted(ask_prices)
    assert not book.is_crossed
    assert all(level.quantity > 0 for level in book.bids + book.asks)
    assert book.time_utc.date().isoformat() == path.stem.split("_")[-1]


@dated("phoenix_market_*.csv")
@pytest.mark.parametrize("symbol", MARKETS)
def test_saved_taker_fee_matches_docs_base_fee(path, symbol):
    # Phoenix docs: base taker fee 0.035% on non-FX markets
    assert load_market_state(path, symbol).taker_fee_fraction == pytest.approx(0.00035)
