"""Streamlit user interface. Formulas live in pricing.py; data reading in the other modules.

Run with:  streamlit run app.py
"""
from dataclasses import dataclass
from datetime import UTC, datetime

import altair as alt
import pandas as pd
import streamlit as st

import live
from pricing import (
    borrow_cost,
    jupiter_round_trip,
    overlap_cost_range,
    to_bps,
)
from snapshot import (
    latest_jupiter_snapshot,
    latest_snapshot,
    load_book,
    load_jupiter,
    load_market_state,
)
from venues import MARKETS

BLUE, ORANGE = "#2a78d6", "#eb6834"
FAST_SECONDS = 1  # SOL price and Jupiter share one request
BOOK_SECONDS = 5  # a Phoenix book is about 1.6 MB, so it is read less often
STALE_SECONDS = 90
HISTORY_POINTS = 120
CHART_SIZES = [1_000 * step for step in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1_000, 2_000, 5_000)]
SERVER_ERRORS = (OSError, ValueError, RuntimeError)  # includes "waiting to retry"

st.set_page_config(page_title="Solana Perps Cost Comparator", page_icon="📈")


@st.cache_data(ttl=FAST_SECONDS, show_spinner=False)
def read_context() -> live.LiveContext:
    # Cached, so all viewers share one request to the RPC server every second.
    return live.fetch_context()


@st.cache_data(ttl=BOOK_SECONDS, show_spinner=False)
def read_book(symbol: str):
    return live.fetch_book(symbol)


@st.cache_data(show_spinner=False)
def saved_phoenix(symbol: str):
    book_path, state_path = latest_snapshot()
    return load_book(book_path, symbol), load_market_state(state_path, symbol).taker_fee_fraction


@st.cache_data(show_spinner=False)
def saved_jupiter(symbol: str):
    return load_jupiter(latest_jupiter_snapshot(), symbol)


def good_readings() -> dict:
    """The last usable live reading of each kind, kept for this visitor."""
    return st.session_state.setdefault("last_good", {})


def seconds_since(moment: datetime) -> float:
    return max((datetime.now(UTC) - moment).total_seconds(), 0.0)


@st.fragment(run_every=FAST_SECONDS)
def live_price() -> None:
    history = st.session_state.setdefault("sol_prices", {})
    good = good_readings()
    try:
        context = read_context()
        if context.price:
            good["price"] = context.price
    except SERVER_ERRORS:
        pass
    latest = good.get("price")
    if latest is None:
        st.warning("The live SOL price is unavailable right now. Trying again shortly.")
        return
    history[latest.publish_time_utc] = latest.price
    for old in sorted(history)[:-HISTORY_POINTS]:
        del history[old]
    prices = [history[time] for time in sorted(history)]

    age = seconds_since(latest.publish_time_utc)
    st.metric(
        "Live SOL/USD (Pyth price on Solana)",
        f"{latest.price:,.3f} USD",
        delta=f"{prices[-1] - prices[0]:+,.3f} since you opened the page" if prices[1:] else None,
        chart_data=prices if prices[1:] else None,
        border=True,
    )
    st.caption(
        f"Published {latest.publish_time_utc:%H:%M:%S} UTC, {age:.0f} s ago. "
        f"Uncertainty ±{latest.confidence:,.3f} USD. Checks every {FAST_SECONDS} s; "
        "Pyth itself updates every few seconds. For reference only."
    )
    if age > STALE_SECONDS:
        st.warning(f"This price is more than {STALE_SECONDS} seconds old.")


@dataclass(frozen=True)
class Source:
    """Where a reading came from: live, the last usable live reading, or the saved snapshot."""

    kind: str  # "live", "last" or "saved"
    reason: str = ""  # why live data was not used


def phoenix_reading(symbol: str, live_mode: bool):
    """(book, taker fee, Source). Falls back instead of failing, and says so."""
    good, reason = good_readings(), ""
    if live_mode:
        try:
            book, fee = read_book(symbol)
        except SERVER_ERRORS:
            reason = "the live read failed"
        else:
            good[("book", symbol)] = (book, fee)
            return book, fee, Source("live")
        if ("book", symbol) in good:
            return (*good[("book", symbol)], Source("last", reason))
    return (*saved_phoenix(symbol), Source("saved", reason))


def jupiter_reading(symbol: str, live_mode: bool):
    """(market, time of reading, Source)."""
    good, reason = good_readings(), ""
    if live_mode:
        try:
            context = read_context()
        except SERVER_ERRORS:
            reason = "the live read failed"
        else:
            if context.jupiter:
                good[("jupiter", symbol)] = (context.jupiter[symbol], context.read_at)
                return context.jupiter[symbol], context.read_at, Source("live")
            reason = "its accounts could not be decoded"
        if ("jupiter", symbol) in good:
            return (*good[("jupiter", symbol)], Source("last", reason))
    market = saved_jupiter(symbol)
    return market, market.time_utc, Source("saved", reason)


def describe(source: Source, what: str, read_at: datetime, slot: int) -> None:
    when = f"{read_at:%H:%M:%S} UTC (Solana slot {slot:,})"
    age = seconds_since(read_at)
    if source.kind == "live":
        st.caption(f"🟢 Live: {what} read {when}, {age:.0f} s ago.")
        if age > STALE_SECONDS:
            st.warning(f"This reading is more than {STALE_SECONDS} seconds old.")
    elif source.kind == "last":
        st.warning(
            f"Showing the last usable live reading of {what}, from {when}, {age:.0f} s ago, "
            f"because {source.reason}. Trying again."
        )
    else:
        note = f" (live data is not used: {source.reason})" if source.reason else ""
        st.info(f"Saved snapshot, not live{note}: {what} read {read_at:%Y-%m-%d %H:%M} UTC, slot {slot:,}.")


def phoenix_section(symbol: str, size_usd: int, live_mode: bool) -> None:
    st.subheader("Phoenix")
    book, fee, source = phoenix_reading(symbol, live_mode)
    describe(source, f"the {symbol} order book", book.time_utc, book.slot)
    bids, asks = book.pairs("bids"), book.pairs("asks")
    mid = (bids[0][0] + asks[0][0]) / 2
    quantity = size_usd / mid
    overlap = book.is_crossed
    if overlap:
        st.warning(
            f"The {symbol} quotes overlap right now: the best bid ({bids[0][0]:,.2f}) is at or above "
            f"the best ask ({asks[0][0]:,.2f}). Phoenix resolves this itself but does not publish "
            "how, so costs are shown as a range: the cheapest and the costliest resolution, "
            "assuming prices stay within one price step of the overlap."
        )

    cost = overlap_cost_range(bids, asks, book.tick_usd, quantity, fee)
    if cost is None:
        st.error(
            f"Cannot fill {size_usd:,} USD: the visible order book is not deep enough. "
            "No cost is shown for a partial fill."
        )
    else:
        low, high = cost

        def pair(low_value: float, high_value: float, unit: str) -> str:
            if not overlap:
                return f"{low_value:,.2f} {unit}"
            return f"{low_value:,.2f} to {high_value:,.2f} {unit}"

        total, bps, units = st.columns(3)
        total.metric("Total cost", pair(low.total, high.total, "USD"))
        bps.metric(
            "Share of position",
            pair(to_bps(low.total, size_usd), to_bps(high.total, size_usd), "bp"),
        )
        units.metric("Position", f"{quantity:,.4f} {symbol}")
        parts = {
            "Slippage when buying": ("buy_slippage",),
            "Slippage when selling": ("sell_slippage",),
            "Fee when buying": ("buy_fee",),
            "Fee when selling": ("sell_fee",),
        }
        rows = {
            label: (getattr(low, name[0]), getattr(high, name[0])) for label, name in parts.items()
        }
        if overlap:
            table = pd.DataFrame(
                {
                    "Low (USD)": [f"{a:,.2f}" for a, _ in rows.values()],
                    "High (USD)": [f"{b:,.2f}" for _, b in rows.values()],
                    "Low (bp)": [f"{to_bps(a, size_usd):,.2f}" for a, _ in rows.values()],
                    "High (bp)": [f"{to_bps(b, size_usd):,.2f}" for _, b in rows.values()],
                },
                index=list(rows),
            )
        else:
            table = pd.DataFrame(
                {
                    "USD": [f"{a:,.2f}" for a, _ in rows.values()],
                    "Basis points": [f"{to_bps(a, size_usd):,.2f}" for a, _ in rows.values()],
                },
                index=list(rows),
            )
        st.table(table)
        st.caption(
            f"Reference price {mid:,.2f} USD (middle of the best bid and ask). Average buy price "
            f"{low.buy_price:,.4f}" + (f" to {high.buy_price:,.4f}" if overlap else "")
            + f" USD, average sell price {low.sell_price:,.4f}"
            + (f" to {high.sell_price:,.4f}" if overlap else "")
            + f" USD. 1 basis point (bp) is 0.01%. Slippage is the distance from the reference "
            f"price. Taker fee {fee:.3%} of each trade. A long and a short cost the same here."
        )

    st.markdown("**How cost grows with size**")
    curve = []
    for size in CHART_SIZES:
        point = overlap_cost_range(bids, asks, book.tick_usd, size / mid, fee)
        if point is not None:
            curve.append(
                {
                    "Size (USD)": size,
                    "Low (bp)": to_bps(point[0].total, size),
                    "High (bp)": to_bps(point[1].total, size),
                }
            )
    frame = pd.DataFrame(curve)
    axes = {
        "x": alt.X("Size (USD):Q", scale=alt.Scale(type="log"), axis=alt.Axis(format="~s")),
        "tooltip": [
            alt.Tooltip("Size (USD):Q", format=",.0f"),
            alt.Tooltip("Low (bp):Q", format=".2f"),
            alt.Tooltip("High (bp):Q", format=".2f"),
        ],
    }
    line = (
        alt.Chart(frame)
        .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(color=BLUE, size=60))
        .encode(y=alt.Y("Low (bp):Q", title="Round-trip cost (bp)"), **axes)
    )
    if overlap:
        band = (
            alt.Chart(frame).mark_area(color=BLUE, opacity=0.25).encode(y="Low (bp):Q", y2="High (bp):Q", **axes)
        )
        line = band + line
    st.altair_chart(line)
    st.caption(
        "Size axis is logarithmic. Sizes the book cannot fill are left out."
        + (" The shaded band is the range while the quotes overlap." if overlap else "")
    )

    st.markdown("**Order book depth**")
    depth = []
    for label, levels in (("Bids (buyers)", bids), ("Asks (sellers)", asks)):
        running = 0.0
        for price, available in levels:
            running += price * available
            if abs(price / mid - 1) <= 0.01:
                depth.append({"Price (USD)": price, "Depth (USD)": running, "Side": label})
    st.altair_chart(
        alt.Chart(pd.DataFrame(depth))
        .mark_line(interpolate="step-after", strokeWidth=2)
        .encode(
            x=alt.X("Price (USD):Q", scale=alt.Scale(zero=False)),
            y=alt.Y("Depth (USD):Q", title="Cumulative depth (USD)", axis=alt.Axis(format="~s")),
            color=alt.Color(
                "Side:N",
                scale=alt.Scale(domain=["Bids (buyers)", "Asks (sellers)"], range=[BLUE, ORANGE]),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=[
                "Side:N",
                alt.Tooltip("Price (USD):Q", format=",.2f"),
                alt.Tooltip("Depth (USD):Q", format=",.0f"),
            ],
        )
    )
    levels = book.bids + book.asks
    spline_share = sum(v.spline_quantity for v in levels) / sum(v.quantity for v in levels)
    st.caption(
        f"Amount available within 1% of the reference price, as displayed. {spline_share:.0%} of "
        "the quantity in this book comes from spline quotes, whose providers' risk limits are "
        "not applied."
    )


def jupiter_section(symbol: str, size_usd: int, direction: str, live_mode: bool) -> None:
    st.subheader("Jupiter Perps")
    market, read_at, source = jupiter_reading(symbol, live_mode)
    describe(source, f"the {symbol} fee settings", read_at, market.slot)
    if size_usd > market.max_position_usd:
        st.error(
            f"Cannot fill {size_usd:,} USD: Jupiter's maximum for one {symbol} position is "
            f"{market.max_position_usd:,.0f} USD. No cost is shown."
        )
        return
    trip = jupiter_round_trip(size_usd, direction.lower(), market.params, market.imbalance_usd)
    total, bps = st.columns(2)
    total.metric("Total fees", f"{trip.total_usd:,.2f} USD")
    bps.metric("Share of position", f"{to_bps(trip.total_usd, size_usd):,.2f} bp")
    rows = {"Fee to open": trip.opening, "Fee to close": trip.closing}
    st.table(
        pd.DataFrame(
            {
                "Base fee (bp)": [f"{leg.base_bps}" for leg in rows.values()],
                "Size impact (bp)": [f"{leg.linear_bps}" for leg in rows.values()],
                "Imbalance impact (bp)": [f"{leg.additive_bps}" for leg in rows.values()],
                "Total (bp)": [f"{leg.total_bps}" for leg in rows.values()],
                "USD": [f"{leg.total_usd:,.2f}" for leg in rows.values()],
            },
            index=list(rows),
        )
    )
    borrow = market.long_borrow_hourly if direction == "Long" else market.short_borrow_hourly
    st.caption(
        "Jupiter fills at the oracle price, so there is no slippage, only fees. Opening uses the "
        f"imbalance read now ({market.imbalance_usd:+,.0f} USD: long minus short trades in the "
        "last minute); closing assumes none. Borrow fees while the position is open are not in "
        f"the total: {borrow:.5%} of the position per hour, about "
        f"{borrow_cost(size_usd, borrow, 24):,.2f} USD per day."
    )


live_price()

st.title("Solana Perps Cost Comparator")
st.write(
    "What does it cost to open a perpetual futures position and close it again? "
    "This version compares **Phoenix** and **Jupiter Perps** on fees and slippage; "
    "holding costs and a side-by-side ranking come next."
)

try:
    latest_snapshot(), latest_jupiter_snapshot()
except FileNotFoundError as problem:
    st.error(str(problem))
    st.stop()

mode = st.radio(
    "Data", ["Live", "Saved snapshot"], horizontal=True,
    help="Live reads Solana every few seconds. The snapshot is a fixed reading for repeatable numbers.",
)
live_mode = mode == "Live"
first, second, third = st.columns(3)
symbol = first.selectbox("Market", MARKETS)
direction = second.radio("Direction", ["Long", "Short"], horizontal=True)
size_usd = third.number_input(
    "Position size (USD)", min_value=100, max_value=50_000_000, value=10_000, step=1_000
)

st.fragment(phoenix_section, run_every=BOOK_SECONDS if live_mode else None)(
    symbol, size_usd, live_mode
)
st.fragment(jupiter_section, run_every=FAST_SECONDS if live_mode else None)(
    symbol, size_usd, direction, live_mode
)

st.subheader("Assumptions and limits")
st.markdown(
    """
- **Phoenix depth is an upper bound.** Spline quotes make up most of its book, and the risk limits
  of the traders providing them are not applied.
- **Overlapping quotes.** Phoenix spline quotes can overlap (SOL did in most live readings on
  2026-12-01). Phoenix resolves this with "slide prices" but does not publish the method, so the
  page shows a range: the cheapest resolution (a one-tick spread in the middle of the overlap) to
  the costliest (taker-side prices pushed one tick beyond the overlap). The true cost is assumed
  to lie between them.
- **One moment in time.** On Phoenix, opening and closing use the same book, with no price change
  between. On Jupiter, closing assumes no other recent trades.
- **Jupiter borrow rates rest on an assumption.** To work them out, we divide Jupiter's stored
  loan figure by 1,000,000,000. That scale comes from example code that Jupiter's docs link to,
  not from the text of the docs.
- **Jupiter limits.** Only the maximum size of one position is checked, not the pool's free
  funds or the caps on all traders' longs and shorts.
- **Not included yet:** funding and borrow fees while the position is open, network fees, fee
  discounts and liquidation.
"""
)
