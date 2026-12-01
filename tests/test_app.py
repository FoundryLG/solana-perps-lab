"""Runs the page without a browser or network. Live readings are replaced by saved ones."""
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import live
import oracle
from jupiter import parse_jupiter
from pricing import jupiter_round_trip, mid_price, round_trip_cost
from snapshot import latest_snapshot, load_book, load_market_state

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "jupiter_accounts_2026-12-01.json").read_text())
JUPITER = {m.symbol: m for m in parse_jupiter(FIXTURE["slot"], FIXTURE["accounts"])}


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


def open_page():
    page = AppTest.from_file("../app.py", default_timeout=60).run()
    assert not page.exception
    return page


def values(page, label):
    """Every metric with this label, in page order (Phoenix first, then Jupiter)."""
    return [m.value for m in page.metric if m.label == label]


def text(page):
    return " ".join(block.value for block in [*page.markdown, *page.caption, *page.info, *page.warning])


def test_shows_live_price_and_both_venues_from_live_readings():
    page = open_page()
    assert values(page, "Live SOL/USD (Pyth price on Solana)") == ["150.250 USD"]

    book, fee = saved("SOL")
    bids, asks = book.pairs("bids"), book.pairs("asks")
    cost = round_trip_cost(bids, asks, 10_000 / mid_price(bids, asks), fee)
    assert values(page, "Total cost") == [f"{cost.total:,.2f} USD"]

    market = JUPITER["SOL"]
    trip = jupiter_round_trip(10_000, "long", market.params, market.imbalance_usd)
    assert values(page, "Total fees") == [f"{trip.total_usd:,.2f} USD"]
    assert "Live: the SOL order book" in text(page)


def test_short_direction_changes_jupiter_but_not_phoenix():
    page = open_page()
    before_phoenix, before_jupiter = values(page, "Total cost"), values(page, "Total fees")
    page.radio[1].set_value("Short").run()
    assert values(page, "Total cost") == before_phoenix
    market = JUPITER["SOL"]
    trip = jupiter_round_trip(10_000, "short", market.params, market.imbalance_usd)
    assert values(page, "Total fees") == [f"{trip.total_usd:,.2f} USD"]
    assert before_jupiter  # the long figure was shown too


@pytest.mark.parametrize("symbol", ["BTC", "ETH"])
def test_other_markets_load(symbol):
    page = open_page()
    page.selectbox[0].set_value(symbol).run()
    assert not page.exception
    assert values(page, "Position")[0].endswith(symbol)


def test_saved_snapshot_mode_does_not_read_the_order_book_live(monkeypatch):
    def forbidden(*_):
        raise AssertionError("a live order book was read")

    page = open_page()
    monkeypatch.setattr(live, "fetch_book", forbidden)
    st.cache_data.clear()
    page.radio[0].set_value("Saved snapshot").run()  # the live price keeps updating on its own
    assert not page.exception
    assert [i.value[:20] for i in page.info].count("Saved snapshot, not ") == 2  # both venues
    assert values(page, "Total cost") and values(page, "Total fees")


def test_page_falls_back_to_the_snapshot_when_live_reads_fail(monkeypatch):
    def offline(*_):
        raise OSError("offline")

    monkeypatch.setattr(live, "fetch_book", offline)
    monkeypatch.setattr(live, "fetch_context", offline)
    page = open_page()
    assert "unavailable" in page.warning[0].value
    assert "the live read failed" in text(page)
    assert values(page, "Total cost") and values(page, "Total fees")


def test_overlapping_quotes_are_shown_as_a_range(monkeypatch):
    book, fee = saved("SOL")
    from dataclasses import replace

    from pricing import overlap_cost_range
    from venues import Level

    best_ask = book.asks[0].price
    crossed = replace(
        book, bids=[Level(best_ask + 0.02, 400.0, 0.0), *book.bids], tick_usd=0.01
    )
    monkeypatch.setattr(live, "fetch_book", lambda symbol: (crossed, fee))
    page = open_page()
    middle = (crossed.bids[0].price + crossed.asks[0].price) / 2
    low, high = overlap_cost_range(
        crossed.pairs("bids"), crossed.pairs("asks"), 0.01, 10_000 / middle, fee
    )
    assert values(page, "Total cost") == [f"{low.total:,.2f} to {high.total:,.2f} USD"]
    assert low.total < high.total
    assert "quotes overlap right now" in " ".join(w.value for w in page.warning)
    assert "does not publish" in text(page)


def test_last_usable_reading_is_kept_when_live_data_stops(monkeypatch):
    page = open_page()
    first_cost = values(page, "Total cost")

    def offline(*_):
        raise OSError("offline")

    st.cache_data.clear()
    monkeypatch.setattr(live, "fetch_book", offline)
    monkeypatch.setattr(live, "fetch_context", offline)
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


def test_page_discloses_its_assumptions():
    shown = text(open_page())
    assert "1,000,000,000" in shown
    assert "upper bound" in shown
