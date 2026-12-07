"""Runs the page without a browser or network. Live readings are replaced by saved ones."""
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import live
import oracle
from funding import funding_cost
from jupiter import parse_jupiter
from pricing import borrow_cost, jupiter_round_trip, mid_price, overlap_cost_range, round_trip_cost
from snapshot import latest_snapshot, load_book, load_market_state
from venues import Level

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "jupiter_accounts_2026-12-01.json").read_text()
)
JUPITER = {m.symbol: m for m in parse_jupiter(FIXTURE["slot"], FIXTURE["accounts"])}
FUNDING = 0.0009  # USD per SOL per hour, made up for these tests


def saved(symbol):
    book_path, state_path = latest_snapshot()
    return load_book(book_path, symbol), load_market_state(state_path, symbol).taker_fee_fraction


def context():
    price = oracle.OraclePrice(150.25, 0.02, datetime.now(UTC))
    return live.LiveContext(FIXTURE["slot"], datetime.now(UTC), price, JUPITER, [])


@pytest.fixture(autouse=True)
def live_readings(monkeypatch):
    st.cache_data.clear()
    monkeypatch.setattr(live, "fetch_context", context)
    monkeypatch.setattr(live, "fetch_book", saved)
    monkeypatch.setattr(live, "fetch_funding", lambda symbol, index_price: FUNDING)


def open_page():
    page = AppTest.from_file("../app.py", default_timeout=60).run()
    assert not page.exception
    return page


def values(page, label):
    """Every metric with this label, in page order (Phoenix first, then Jupiter)."""
    return [m.value for m in page.metric if m.label == label]


def text(page):
    blocks = [*page.markdown, *page.caption, *page.info, *page.warning, *page.success]
    return " ".join(block.value for block in blocks)


# The tables, in page order
T_PHOENIX, T_PHOENIX_DETAIL, T_JUPITER, T_JUPITER_DETAIL, T_COMPARISON = range(5)


def cell(page, table, row_start, column):
    """The text in the row whose label starts with row_start, in the given column."""
    frame = page.table[table].value
    row = next(label for label in frame.index if label.startswith(row_start))
    return frame.loc[row, column]


def expected(direction="long", hours=24, size=10_000):
    book, fee = saved("SOL")
    bids, asks = book.pairs("bids"), book.pairs("asks")
    mid = mid_price(bids, asks)
    cost = round_trip_cost(bids, asks, size / mid, fee)
    funding = funding_cost(size / mid, direction, FUNDING, hours)
    market = JUPITER["SOL"]
    trip = jupiter_round_trip(size, direction, market.params, market.imbalance_usd)
    rate = market.long_borrow_hourly if direction == "long" else market.short_borrow_hourly
    borrow = borrow_cost(size, rate, hours)
    return cost, funding, trip, borrow


def test_shows_live_price_and_both_venues_from_live_readings():
    page = open_page()
    assert values(page, "Live SOL/USD (Pyth price on Solana)") == ["150.250 USD"]
    cost, funding, trip, borrow = expected()
    assert cell(page, T_PHOENIX, "Open and close", "USD") == f"{cost.total:.2f}"
    assert cell(page, T_PHOENIX, "Funding", "USD") == f"{funding:+,.2f}"
    assert cell(page, T_JUPITER, "Open and close", "USD") == f"{trip.total_usd:,.2f}"
    assert cell(page, T_JUPITER, "Borrow fee", "USD") == f"{borrow:+,.2f}"
    assert values(page, "Total cost") == [
        f"{cost.total + funding:,.2f} USD",
        f"{trip.total_usd + borrow:,.2f} USD",
    ]
    assert "Live: the SOL book" in text(page)
    assert len(page.table) == 5  # two summaries, two breakdowns, the comparison
    assert "cheaper" in text(page) or "Too close" in text(page)


def test_short_direction_flips_phoenix_funding_and_changes_jupiter():
    page = open_page()
    page.radio[1].set_value("Short").run()
    _, funding, trip, borrow = expected("short")
    assert funding < 0  # a short receives funding when longs pay
    assert cell(page, T_PHOENIX, "Funding", "USD") == f"{funding:+,.2f}"
    assert cell(page, T_JUPITER, "Open and close", "USD") == f"{trip.total_usd:,.2f}"
    assert cell(page, T_JUPITER, "Borrow fee", "USD") == f"{borrow:+,.2f}"


def test_holding_time_scales_holding_costs_only():
    page = open_page()
    page.number_input[1].set_value(0).run()
    assert cell(page, T_PHOENIX, "Funding, 0 h", "USD") == "+0.00"
    assert cell(page, T_JUPITER, "Borrow fee, 0 h", "USD") == "+0.00"
    page.number_input[1].set_value(48).run()
    _, funding, _, borrow = expected(hours=48)
    assert cell(page, T_PHOENIX, "Funding, 48 h", "USD") == f"{funding:+,.2f}"
    assert cell(page, T_JUPITER, "Borrow fee, 48 h", "USD") == f"{borrow:+,.2f}"


@pytest.mark.parametrize("symbol", ["BTC", "ETH"])
def test_other_markets_load(symbol):
    page = open_page()
    page.selectbox[0].set_value(symbol).run()
    assert not page.exception
    assert page.table[T_PHOENIX].value.index[0] == "Open and close"


def test_saved_snapshot_mode_does_not_read_live_books_or_funding(monkeypatch):
    def forbidden(*_):
        raise AssertionError("live data was read")

    page = open_page()
    monkeypatch.setattr(live, "fetch_book", forbidden)
    monkeypatch.setattr(live, "fetch_funding", forbidden)
    st.cache_data.clear()
    page.radio[0].set_value("Saved snapshot").run()  # the live price keeps updating on its own
    assert not page.exception
    assert [i.value[:20] for i in page.info].count("Saved snapshot, not ") == 3  # book, funding, Jupiter
    assert values(page, "Total cost") and "Funding reading: saved" in text(page)


def test_page_falls_back_to_the_snapshot_when_live_reads_fail(monkeypatch):
    def offline(*_):
        raise OSError("offline")

    monkeypatch.setattr(live, "fetch_book", offline)
    monkeypatch.setattr(live, "fetch_context", offline)
    monkeypatch.setattr(live, "fetch_funding", offline)
    page = open_page()
    assert "unavailable" in page.warning[0].value
    assert "the live read failed" in text(page)
    assert len(values(page, "Total cost")) == 2


def test_funding_falls_back_on_its_own(monkeypatch):
    def offline(*_):
        raise OSError("offline")

    monkeypatch.setattr(live, "fetch_funding", offline)
    page = open_page()
    assert "Funding reading: saved" in text(page)
    assert "Live: the SOL book" in text(page)  # the book itself is still live
    assert "SOL funding read 2026-12-01" in " ".join(i.value for i in page.info)
    assert "Not live: Phoenix funding." in text(page)


def test_overlapping_quotes_are_shown_as_a_range(monkeypatch):
    book, fee = saved("SOL")
    best_ask = book.asks[0].price
    crossed = replace(book, bids=[Level(best_ask + 0.02, 400.0, 0.0), *book.bids], tick_usd=0.01)
    monkeypatch.setattr(live, "fetch_book", lambda symbol: (crossed, fee))
    page = open_page()
    middle = (crossed.bids[0].price + crossed.asks[0].price) / 2
    low, high = overlap_cost_range(
        crossed.pairs("bids"), crossed.pairs("asks"), 0.01, 10_000 / middle, fee
    )
    assert cell(page, T_PHOENIX, "Open and close", "USD") == f"{low.total:,.2f} to {high.total:,.2f}"
    assert low.total < high.total
    assert "quotes overlap" in " ".join(w.value for w in page.warning)
    assert "does not publish" in text(page)


def test_last_usable_reading_is_kept_when_live_data_stops(monkeypatch):
    page = open_page()
    first_cost = values(page, "Total cost")

    def offline(*_):
        raise OSError("offline")

    st.cache_data.clear()
    for name in ("fetch_book", "fetch_context", "fetch_funding"):
        monkeypatch.setattr(live, name, offline)
    page.number_input[0].set_value(10_000).run()  # any rerun
    assert values(page, "Total cost") == first_cost
    assert "last usable live reading" in text(page)
    assert values(page, "Live SOL/USD (Pyth price on Solana)") == ["150.250 USD"]


def test_oversized_trade_is_refused_on_both_venues():
    page = open_page()
    page.number_input[0].set_value(50_000_000).run()
    assert not page.exception
    messages = " ".join(e.value for e in page.error)
    assert "Cannot fill" in messages and "Jupiter's maximum" in messages
    assert "Total cost" not in [m.label for m in page.metric]
    assert "needs both venues" in text(page)


def test_page_discloses_its_assumptions():
    shown = text(open_page())
    for phrase in ("1,000,000,000", "upper bound", "held constant", "does not publish"):
        assert phrase in shown


def test_banner_and_break_even_wording():
    # Saved 2026-12-01 SOL book with the fixture's Jupiter settings: Phoenix cheaper at 24 h
    page = open_page()
    cost, funding, trip, borrow = expected()
    saving = (trip.total_usd + borrow) - (cost.total + funding)
    assert f"Phoenix is cheaper by {saving:,.2f} USD" in text(page)
    assert "may be understated" in text(page)
    # Totals are equal where upfront gap = (Phoenix hourly - Jupiter hourly) x hours
    per_hour = funding / 24 - borrow / 24
    hours = (trip.total_usd - cost.total) / per_hour
    wanted = (f"until about {hours:,.1f} h" if hours > 0 else "at any holding time")
    assert wanted in text(page)
