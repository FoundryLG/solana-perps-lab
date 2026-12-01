"""Runs the page without a browser or network, using the saved snapshot."""
from datetime import UTC, datetime

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import oracle
from pricing import mid_price, round_trip_cost
from snapshot import latest_snapshot, load_book, load_market_state


@pytest.fixture(autouse=True)
def fake_price(monkeypatch):
    st.cache_data.clear()
    price = oracle.OraclePrice(150.25, 0.02, datetime.now(UTC))
    monkeypatch.setattr(oracle, "fetch_sol_price", lambda: price)


def open_page():
    page = AppTest.from_file("../app.py", default_timeout=30).run()
    assert not page.exception
    return page


def metrics(page):
    return {metric.label: metric.value for metric in page.metric}


def test_shows_live_price_and_the_cost_from_the_snapshot():
    page = open_page()
    shown = metrics(page)
    assert shown["Live SOL/USD (Pyth price on Solana)"] == "150.250 USD"

    book_path, state_path = latest_snapshot()
    book, state = load_book(book_path, "SOL"), load_market_state(state_path, "SOL")
    bids, asks = book.pairs("bids"), book.pairs("asks")
    cost = round_trip_cost(bids, asks, 10_000 / mid_price(bids, asks), state.taker_fee_fraction)
    assert shown["Total cost"] == f"{cost.total:,.2f} USD"


@pytest.mark.parametrize("symbol", ["BTC", "ETH"])
def test_other_markets_load(symbol):
    page = open_page()
    page.selectbox[0].set_value(symbol).run()
    assert not page.exception
    assert metrics(page)["Position"].endswith(symbol)


def test_page_discloses_the_borrow_debt_assumption():
    text = " ".join(block.value for block in open_page().markdown)
    assert "1,000,000,000" in text


def test_oversized_trade_says_cannot_fill():
    page = open_page()
    page.number_input[0].set_value(50_000_000).run()
    assert not page.exception
    assert "Cannot fill" in page.error[0].value
    assert "Total cost" not in metrics(page)


def test_page_still_works_without_the_live_price(monkeypatch):
    def fail():
        raise OSError("offline")

    monkeypatch.setattr(oracle, "fetch_sol_price", fail)
    page = open_page()
    assert "unavailable" in page.warning[0].value
    assert "Total cost" in metrics(page)
