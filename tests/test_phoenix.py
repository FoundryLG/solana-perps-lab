"""Checks for the Python Phoenix reader. No test uses the network.

The fixture holds Phoenix accounts read from Solana on 2026-12-01 (slot 476305794) plus what
Phoenix's own MIT-licensed Rust decoder (phoenix_reader/) printed for the same bytes. The
Python reader must agree with it: that is the independent check.
"""
import base64
import gzip
import json
import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest

import phoenix
from funding import FundingState
from phoenix import (
    BOOK_HEADER,
    LIST_HEADER,
    ALLOCATOR_HEADER,
    NODE_STRIDE,
    TREE_BYTES,
    b58decode,
    b58encode,
    decode_asset_map,
    decode_book,
    decode_config,
    find_program_address,
)

PATH = Path(__file__).parent / "fixtures" / "phoenix_accounts_2026-12-01.json.gz"
FIXTURE = json.loads(gzip.decompress(PATH.read_bytes()))
SLOT = FIXTURE["slot"]
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def account(address):
    return base64.b64decode(FIXTURE["accounts"][address])


MAP_ADDRESS, QUOTE_DECIMALS = decode_config(account(phoenix.GLOBAL_CONFIG))
MARKETS = decode_asset_map(account(MAP_ADDRESS))


@pytest.mark.parametrize("rust", FIXTURE["rust_output"], ids=lambda r: r["symbol"])
def test_book_matches_phoenix_rust_decoder(rust):
    info = MARKETS[rust["symbol"]]
    book, fee = decode_book(
        account(info.market_address), account(info.spline_address), info, QUOTE_DECIMALS, SLOT, NOW
    )
    assert book.slot == rust["slot"] == SLOT
    assert fee == pytest.approx(rust["taker_fee_micro"] / 1_000_000)
    for ours, theirs in ((book.bids, rust["bids"]), (book.asks, rust["asks"])):
        assert len(ours) == len(theirs)
        for level, (price, resting, spline) in zip(ours, theirs):
            assert level.price == pytest.approx(price, rel=1e-12)
            assert level.resting_quantity == pytest.approx(resting, abs=1e-9)
            assert level.spline_quantity == pytest.approx(spline, abs=1e-9)


@pytest.mark.parametrize("rust", FIXTURE["rust_output"], ids=lambda r: r["symbol"])
def test_funding_matches_phoenix_rust_decoder(rust):
    funding, theirs = MARKETS[rust["symbol"]].funding, rust["funding"]
    assert funding.accumulated == int(theirs["acc"])
    assert funding.last_diff == int(theirs["last_diff"])
    assert funding.cumulative == int(theirs["cumulative_funding_rate"])
    assert funding.start_timestamp == int(theirs["start_interval_timestamp"])
    assert funding.last_update_timestamp == int(theirs["last_funding_update_timestamp"])
    assert funding.interval_seconds == int(theirs["funding_interval_seconds"])
    assert funding.period_seconds == int(theirs["funding_period_seconds"])
    assert funding.max_rate == int(theirs["max_funding_rate"])
    assert funding.divisor == theirs["funding_divisor"]
    assert (funding.clamp_center, funding.clamp_radius) == (
        theirs["funding_clamp_center"],
        theirs["funding_clamp_band_radius"],
    )
    assert funding.remainder == theirs["funding_remainder"]


def test_spline_addresses_are_the_ones_the_rust_decoder_found():
    # The fixture file is keyed by address, and the Rust program looked up the addresses it
    # derived itself, so these must be identical to ours.
    for symbol in ("SOL", "BTC", "ETH"):
        assert MARKETS[symbol].spline_address in FIXTURE["accounts"]
        assert MARKETS[symbol].market_address in FIXTURE["accounts"]


def test_market_list_is_plausible():
    assert len(MARKETS) > 50 and QUOTE_DECIMALS == 6
    for rust in FIXTURE["rust_output"]:  # lot size as the Rust decoder read it from the market
        assert 10.0 ** -MARKETS[rust["symbol"]].base_lot_decimals == pytest.approx(
            rust["base_units_per_lot"]
        )


def test_address_derivation_matches_the_solana_cli():
    # `solana find-program-derived-address` gave this Pyth SOL/USD account on 2026-12-01
    feed = bytes.fromhex("ef0d8b6fda2ceba41da15d4095d1da392a0d2f8ed0c6c7bc0f4cfac8c280b56d")
    program = "pythWSnswVUd12oZpeFP8e9CVaEqJg25g1Vtc2biRsT"
    expected = "7UVimffxr9ow1uXYxsr4LHAcV58mLzhmwaeKvJ1pjLiE"
    assert find_program_address([b"\0\0", feed], program) == expected


def test_base58_round_trip_and_known_value():
    key = b58decode(phoenix.PROGRAM)
    assert len(key) == 32 and b58encode(key) == phoenix.PROGRAM
    assert b58encode(b"\0\0\x01") == "112"  # leading zero bytes become 1s


# ---- spline example from https://docs.phoenix.trade/phoenix/matching-engine/spline-liquidity:
# mid 100, bid and ask regions [1, 3), density 5 -> bids 99 and 98, asks 101 and 102, 5 lots each
def region(filled=0, density=5, lifespan=2**64 - 1):
    return (1, 3, density, 0, 10, filled, 0, lifespan)


def spline_side(is_bid, regions, slot=1, user_slot=0, mid=100, width=0):
    levels = {}
    phoenix._add_spline_side(levels, regions, mid, width, user_slot, slot, is_bid)
    return levels


def test_spline_docs_example():
    assert spline_side(True, [region()]) == {99: 5, 98: 5}
    assert spline_side(False, [region()]) == {101: 5, 102: 5}


def test_spline_filled_amount_is_taken_from_the_best_price_first():
    assert spline_side(True, [region(filled=7)]) == {98: 3}


def test_expired_and_empty_regions_are_skipped():
    assert spline_side(True, [region(lifespan=5)], slot=6, user_slot=0) == {}  # expired
    assert spline_side(True, [region(lifespan=5)], slot=5, user_slot=0) == {99: 5, 98: 5}
    assert spline_side(True, [region(density=0)]) == {}
    assert spline_side(True, [region(filled=10)]) == {}  # fully used


# ---- resting orders, built byte by byte
def market_bytes(orders_by_side):
    """Minimal market account: one linked list per side. orders: (price, lots, offset, slot)."""
    data = bytearray(BOOK_HEADER + 2 * TREE_BYTES)
    for side, orders in enumerate(orders_by_side):
        tree = BOOK_HEADER + side * TREE_BYTES
        nodes = tree + LIST_HEADER + ALLOCATOR_HEADER
        struct.pack_into("<I", data, tree, 1 if orders else 0)  # first node
        struct.pack_into("<Q", data, tree + LIST_HEADER, len(orders))
        for index, (price, lots, expires_after, initial_slot) in enumerate(orders):
            node = nodes + index * NODE_STRIDE
            following = index + 2 if index + 1 < len(orders) else 0
            struct.pack_into("<I", data, node + 4, following)
            struct.pack_into("<QQ", data, node + 8, price, index + 1)
            order = node + 24
            struct.pack_into("<IIQQ", data, order, 1, 1, lots, lots)
            struct.pack_into("<I", data, order + 28, expires_after)
            struct.pack_into("<Q", data, order + 32, initial_slot)
    return bytes(data)


def test_resting_orders_add_up_per_price_and_expired_ones_are_dropped():
    market = market_bytes([[(9_000, 4, 0, 0), (9_000, 6, 0, 0), (8_990, 3, 10, 100)], []])
    assert phoenix._read_tree(market, BOOK_HEADER, 110) == {9_000: 10, 8_990: 3}  # last slot 110
    assert phoenix._read_tree(market, BOOK_HEADER, 111) == {9_000: 10}  # expired a slot later
    assert phoenix._read_tree(market, BOOK_HEADER + TREE_BYTES, 1) == {}


def test_rejects_short_or_inconsistent_accounts():
    with pytest.raises(ValueError):
        decode_asset_map(account(MAP_ADDRESS)[:5_000])  # cut off before its last market
    with pytest.raises(ValueError):
        decode_config(bytes(100))
    info = MARKETS["SOL"]
    with pytest.raises(ValueError):
        decode_book(bytes(1000), account(info.spline_address), info, 6, SLOT, NOW)
    bad = bytearray(market_bytes([[(9_000, 1, 0, 0)], []]))
    struct.pack_into("<Q", bad, BOOK_HEADER + LIST_HEADER, 10**6)  # list longer than capacity
    with pytest.raises(ValueError):
        phoenix._read_tree(bytes(bad), BOOK_HEADER, 1)


def test_market_state_converts_funding_total_to_usd():
    # By hand: 51,308 quote lots per base lot; a SOL is 100 base lots; a quote lot is 0.000001
    state = FundingState(0, 0, 51_308, 1_796_148_000, 1_796_149_730, 3_600, 28_800, 0, 1, 100, 500, 0)
    info = phoenix.MarketInfo("SOL", "m", "s", 100, 2, state)
    state = phoenix.market_state(info, 6, 1, 0.00035, NOW)
    assert state.cumulative_funding_usd_per_unit == pytest.approx(5.1308)
    assert state.interval_start_utc == datetime.fromtimestamp(1_796_148_000, UTC)
