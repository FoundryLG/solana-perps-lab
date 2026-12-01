"""Streamlit user interface. Formulas live in pricing.py; data reading in the other modules.

Run with:  streamlit run app.py
"""
from dataclasses import dataclass
from datetime import UTC, datetime

import altair as alt
import pandas as pd
import streamlit as st

import live
from funding import funding_cost
from pricing import (
    HoldingCost,
    borrow_cost,
    breakeven_hours,
    cheaper_venue,
    jupiter_round_trip,
    overlap_cost_range,
    to_bps,
)
from snapshot import (
    latest_funding_snapshot,
    latest_jupiter_snapshot,
    latest_snapshot,
    load_book,
    load_jupiter,
    load_market_state,
    saved_funding_per_hour,
)
from venues import MARKETS

BLUE, ORANGE = "#2a78d6", "#eb6834"
FAST_SECONDS = 1  # SOL price and Jupiter share one request
BOOK_SECONDS = 5  # a Phoenix book is about 1.6 MB, so it is read less often
STALE_SECONDS = 90
HISTORY_POINTS = 120
CHART_SIZES = [1_000 * step for step in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1_000, 2_000, 5_000)]
SERVER_ERRORS = (OSError, ValueError, RuntimeError)  # includes "waiting to retry"

st.set_page_config(
    page_title="Solana Perps Cost Comparator",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)
# Use the whole window and tighten spacing so the main view fits without scrolling
st.markdown(
    """
    <style>
    header[data-testid="stHeader"] {height: 2.2rem; background: transparent;}
    .block-container {padding: 2.4rem 1.5rem 0.5rem 1.5rem; max-width: 100%;}
    [data-testid="stMetricValue"] {font-size: 1.55rem;}
    [data-testid="stMetric"] {padding-top: 0.1rem; padding-bottom: 0.1rem;}
    h4 {padding: 0; margin: 0; font-size: 1.25rem;}
    h3 {padding: 0; margin: 0;}
    div[data-testid="stVerticalBlock"] {gap: 0.45rem;}
    [data-testid="stTable"] td, [data-testid="stTable"] th {padding: 0.25rem 0.6rem;}
    [data-testid="stCaptionContainer"] {line-height: 1.25;}
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=FAST_SECONDS, show_spinner=False)
def read_context() -> live.LiveContext:
    # Cached, so all viewers share one request to the RPC server every second.
    return live.fetch_context()


@st.cache_data(ttl=BOOK_SECONDS, show_spinner=False)
def read_book(symbol: str):
    return live.fetch_book(symbol)


@st.cache_data(ttl=BOOK_SECONDS, show_spinner=False)
def read_funding(symbol: str, index_price: float):
    return live.fetch_funding(symbol, index_price)


@st.cache_data(show_spinner=False)
def saved_funding(symbol: str):
    return saved_funding_per_hour(latest_funding_snapshot(), symbol)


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
    number, note = st.columns([2, 5])
    number.metric("Live SOL/USD (Pyth price on Solana)", f"{latest.price:,.3f} USD")
    change = f"{prices[-1] - prices[0]:+,.3f} since you opened the page · " if prices[1:] else ""
    note.caption(
        f"{change}published {latest.publish_time_utc:%H:%M:%S} UTC, {age:.0f} s ago · "
        f"±{latest.confidence:,.3f} USD · checked every {FAST_SECONDS} s · for reference only"
    )
    if age > STALE_SECONDS:
        note.warning(f"This price is more than {STALE_SECONDS} seconds old.")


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


def phoenix_funding(symbol: str, index_price: float, live_mode: bool):
    """(funding in USD per base unit per hour, time of reading, Source)."""
    good, reason = good_readings(), ""
    if live_mode:
        try:
            # four significant digits keep the cache key steady while the price ticks
            rate = read_funding(symbol, float(f"{index_price:.4g}"))
        except SERVER_ERRORS:
            reason = "the live read failed"
        else:
            good[("funding", symbol)] = (rate, datetime.now(UTC))
            return rate, datetime.now(UTC), Source("live")
        if ("funding", symbol) in good:
            return (*good[("funding", symbol)], Source("last", reason))
    rate, when = saved_funding(symbol)
    return rate, when, Source("saved", reason)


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
    age = seconds_since(read_at)
    if source.kind == "live":
        st.caption(f":green[●] Live: {what} read {read_at:%H:%M:%S} UTC, {age:.0f} s ago · slot {slot:,}")
        if age > STALE_SECONDS:
            st.warning(f"This reading is more than {STALE_SECONDS} seconds old.")
    elif source.kind == "last":
        st.warning(
            f"Showing the last usable live reading of {what} ({read_at:%H:%M:%S} UTC, "
            f"{age:.0f} s ago) because {source.reason}. Trying again."
        )
    else:
        note = f" (live data is not used: {source.reason})" if source.reason else ""
        st.info(f"Saved snapshot, not live{note}: {what} read {read_at:%Y-%m-%d %H:%M} UTC.")


def pair(low: float, high: float, unit: str, overlap: bool, sign: bool = False) -> str:
    """One number, or "low to high" while the Phoenix quotes overlap."""
    mark = "+" if sign else ""
    text = f"{low:{mark},.2f}" if not overlap else f"{low:{mark},.2f} to {high:{mark},.2f}"
    return f"{text} {unit}".strip()


@dataclass(frozen=True)
class PhoenixView:
    """What the charts need from the Phoenix column."""

    cost: HoldingCost | None
    book: object
    fee: float
    mid: float
    overlap: bool


def phoenix_block(
    symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool
) -> PhoenixView:
    st.markdown("#### Phoenix")
    book, fee, source = phoenix_reading(symbol, live_mode)
    describe(source, f"the {symbol} book", book.time_utc, book.slot)
    bids, asks = book.pairs("bids"), book.pairs("asks")
    mid = (bids[0][0] + asks[0][0]) / 2
    quantity = size_usd / mid
    overlap = book.is_crossed
    if overlap:
        st.warning(
            f"{symbol} quotes overlap, so costs are a range: Phoenix does not publish how it "
            "resolves this (see Assumptions)."
        )

    cost = overlap_cost_range(bids, asks, book.tick_usd, quantity, fee)
    rate, rate_time, funding_source = phoenix_funding(symbol, mid, live_mode)
    holding = funding_cost(quantity, direction.lower(), rate, hours)
    hourly = funding_cost(quantity, direction.lower(), rate, 1)
    if cost is None:
        st.error(
            f"Cannot fill {size_usd:,} USD: the visible order book is not deep enough. "
            "No cost is shown for a partial fill."
        )
        return PhoenixView(None, book, fee, mid, overlap)

    low, high = cost
    result = HoldingCost(low.total, high.total, hourly)
    total_low, total_high = result.total(hours)
    st.metric("Total cost", pair(total_low, total_high, "USD", overlap))
    st.table(
        pd.DataFrame(
            {
                "USD": [pair(low.total, high.total, "", overlap), f"{holding:+,.2f}"],
                "bp": [
                    pair(to_bps(low.total, size_usd), to_bps(high.total, size_usd), "", overlap),
                    f"{to_bps(holding, size_usd):+,.2f}",
                ],
            },
            index=["Open and close", f"Funding, {hours:g} h"],
        )
    )
    with st.expander("Breakdown"):
        parts = {
            "Slippage buying": "buy_slippage",
            "Slippage selling": "sell_slippage",
            "Fee buying": "buy_fee",
            "Fee selling": "sell_fee",
        }
        rows = {label: (getattr(low, name), getattr(high, name)) for label, name in parts.items()}
        st.table(
            pd.DataFrame(
                {
                    "USD": [pair(a, b, "", overlap) for a, b in rows.values()],
                    "bp": [
                        pair(to_bps(a, size_usd), to_bps(b, size_usd), "", overlap)
                        for a, b in rows.values()
                    ],
                },
                index=list(rows),
            )
        )
        who = {1: "longs pay shorts", -1: "shorts pay longs", 0: "nobody pays"}[
            (rate > 0) - (rate < 0)
        ]
        st.caption(
            f"Funding now {rate / mid:+.5%} of the position per hour ({who}), projected for the "
            f"current hour and held constant; as a {direction.lower()} you "
            f"{'pay' if hourly > 0 else 'receive' if hourly < 0 else 'neither pay nor receive'} it. "
            f"Funding reading: {funding_source.kind}"
            + (f" ({rate_time:%H:%M} UTC)" if funding_source.kind != "live" else "")
            + f". Reference price {mid:,.2f} USD (middle of the best bid and ask). "
            f"Taker fee {fee:.3%} of each trade. 1 bp = 0.01%."
        )
        levels = book.bids + book.asks
        share = sum(v.spline_quantity for v in levels) / sum(v.quantity for v in levels)
        st.caption(
            f"{share:.0%} of the book comes from spline quotes, whose providers' risk limits are "
            "not applied, so depth is an upper bound."
        )
    return PhoenixView(result, book, fee, mid, overlap)


@dataclass(frozen=True)
class JupiterView:
    cost: HoldingCost | None
    market: object


def jupiter_block(
    symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool
) -> JupiterView:
    st.markdown("#### Jupiter Perps")
    market, read_at, source = jupiter_reading(symbol, live_mode)
    describe(source, f"the {symbol} fee settings", read_at, market.slot)
    if size_usd > market.max_position_usd:
        st.error(
            f"Cannot fill {size_usd:,} USD: Jupiter's maximum for one {symbol} position is "
            f"{market.max_position_usd:,.0f} USD. No cost is shown."
        )
        return JupiterView(None, market)
    trip = jupiter_round_trip(size_usd, direction.lower(), market.params, market.imbalance_usd)
    borrow = market.long_borrow_hourly if direction == "Long" else market.short_borrow_hourly
    hourly = borrow_cost(size_usd, borrow, 1)
    result = HoldingCost(trip.total_usd, trip.total_usd, hourly)
    st.metric("Total cost", f"{result.total(hours)[0]:,.2f} USD")
    st.table(
        pd.DataFrame(
            {
                "USD": [f"{trip.total_usd:,.2f}", f"{hourly * hours:+,.2f}"],
                "bp": [
                    f"{to_bps(trip.total_usd, size_usd):,.2f}",
                    f"{to_bps(hourly * hours, size_usd):+,.2f}",
                ],
            },
            index=["Open and close", f"Borrow fee, {hours:g} h"],
        )
    )
    with st.expander("Breakdown"):
        legs = {"Fee to open": trip.opening, "Fee to close": trip.closing}
        st.table(
            pd.DataFrame(
                {
                    "Base (bp)": [f"{leg.base_bps}" for leg in legs.values()],
                    "Size impact (bp)": [f"{leg.linear_bps}" for leg in legs.values()],
                    "Imbalance (bp)": [f"{leg.additive_bps}" for leg in legs.values()],
                    "Total (bp)": [f"{leg.total_bps}" for leg in legs.values()],
                    "USD": [f"{leg.total_usd:,.2f}" for leg in legs.values()],
                },
                index=list(legs),
            )
        )
        st.caption(
            "Jupiter fills at the oracle price: fees only, no slippage. Opening uses the imbalance "
            f"read now ({market.imbalance_usd:+,.0f} USD: long minus short trades in the last "
            "minute); closing assumes none. The borrow fee is charged on the full position at "
            f"{borrow:.5%} of it per hour, held constant."
        )
    return JupiterView(result, market)


def comparison_block(
    phoenix: HoldingCost | None, jupiter: HoldingCost | None, size_usd: int, hours: float,
    direction: str,
) -> None:
    st.markdown("#### Comparison")
    st.caption(f"{direction} {size_usd:,} USD held {hours:g} hours")
    if phoenix is None or jupiter is None:
        st.info("A comparison needs both venues to fill this size.")
        return
    overlap = phoenix.upfront_low != phoenix.upfront_high
    p_low, p_high = phoenix.total(hours)
    j_total = jupiter.total(hours)[0]
    winner = cheaper_venue(phoenix, jupiter, hours)
    if winner == "first":
        st.success(
            f"**Phoenix is cheaper** by {j_total - p_high:,.2f} to {j_total - p_low:,.2f} USD."
            if overlap
            else f"**Phoenix is cheaper** by {j_total - p_low:,.2f} USD."
        )
    elif winner == "second":
        st.success(
            f"**Jupiter Perps is cheaper** by {p_low - j_total:,.2f} to {p_high - j_total:,.2f} USD."
            if overlap
            else f"**Jupiter Perps is cheaper** by {p_low - j_total:,.2f} USD."
        )
    else:
        st.info("**Too close to call:** the Phoenix range includes the Jupiter total.")
    st.table(
        pd.DataFrame(
            {
                "Total (USD)": [pair(p_low, p_high, "", overlap), f"{j_total:,.2f}"],
                "Total (bp)": [
                    pair(to_bps(p_low, size_usd), to_bps(p_high, size_usd), "", overlap),
                    f"{to_bps(j_total, size_usd):,.2f}",
                ],
                "Per hour held (USD)": [f"{phoenix.hourly:+,.4f}", f"{jupiter.hourly:+,.4f}"],
            },
            index=["Phoenix", "Jupiter Perps"],
        )
    )
    crossings = [
        breakeven_hours(up, phoenix.hourly, jupiter.upfront_low, jupiter.hourly)
        for up in (phoenix.upfront_low, phoenix.upfront_high)
    ]
    found = sorted(h for h in crossings if h is not None)
    if not found:
        st.caption("Holding longer never changes which venue is cheaper (at today's rates).")
    elif len(found) == 1 or abs(found[0] - found[1]) < 0.05:
        st.caption(f"The cheaper venue changes after about {found[0]:,.1f} h (at today's rates).")
    else:
        st.caption(
            f"The cheaper venue changes after about {found[0]:,.1f} to {found[1]:,.1f} h "
            "(at today's rates)."
        )


CHART_HEIGHT = 225
VENUE_COLORS = alt.Scale(domain=["Phoenix", "Jupiter Perps"], range=[BLUE, ORANGE])


def size_chart(phoenix: PhoenixView, jupiter: JupiterView, direction: str) -> None:
    st.markdown("**Open-and-close cost in bp, by size in USD (log scale)**")
    book, rows = phoenix.book, []
    bids, asks = book.pairs("bids"), book.pairs("asks")
    for size in CHART_SIZES:
        point = overlap_cost_range(bids, asks, book.tick_usd, size / phoenix.mid, phoenix.fee)
        if point is not None:
            rows.append({"Venue": "Phoenix", "Size": size,
                         "Low": to_bps(point[0].total, size), "High": to_bps(point[1].total, size)})
        market = jupiter.market
        if size <= market.max_position_usd:
            trip = jupiter_round_trip(size, direction.lower(), market.params, market.imbalance_usd)
            bp = to_bps(trip.total_usd, size)
            rows.append({"Venue": "Jupiter Perps", "Size": size, "Low": bp, "High": bp})
    frame = pd.DataFrame(rows)
    base = alt.Chart(frame).encode(
        x=alt.X("Size:Q", title=None, scale=alt.Scale(type="log"), axis=alt.Axis(format="~s")),
        color=alt.Color("Venue:N", scale=VENUE_COLORS, legend=alt.Legend(orient="top", title=None)),
        tooltip=["Venue:N", alt.Tooltip("Size:Q", format=",.0f"),
                 alt.Tooltip("Low:Q", format=".2f"), alt.Tooltip("High:Q", format=".2f")],
    )
    layers = base.mark_line(strokeWidth=2, point=True).encode(y=alt.Y("Low:Q", title=None))
    if phoenix.overlap:
        layers = layers + base.mark_area(opacity=0.2).encode(y="Low:Q", y2="High:Q")
    st.altair_chart(layers.properties(height=CHART_HEIGHT))


def depth_chart(phoenix: PhoenixView) -> None:
    st.markdown("**Phoenix book: cumulative USD within 1%, by price**")
    depth = []
    for label, side in (("Bids (buyers)", "bids"), ("Asks (sellers)", "asks")):
        running = 0.0
        for price, available in phoenix.book.pairs(side):
            running += price * available
            if abs(price / phoenix.mid - 1) <= 0.01:
                depth.append({"Price": price, "Depth": running, "Side": label})
    st.altair_chart(
        alt.Chart(pd.DataFrame(depth))
        .mark_line(interpolate="step-after", strokeWidth=2)
        .encode(
            x=alt.X("Price:Q", title=None, scale=alt.Scale(zero=False)),
            y=alt.Y("Depth:Q", title=None, axis=alt.Axis(format="~s")),
            color=alt.Color(
                "Side:N",
                scale=alt.Scale(domain=["Bids (buyers)", "Asks (sellers)"], range=[BLUE, ORANGE]),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=["Side:N", alt.Tooltip("Price:Q", format=",.2f"),
                     alt.Tooltip("Depth:Q", format=",.0f")],
        )
        .properties(height=CHART_HEIGHT)
    )


def hours_chart(phoenix: HoldingCost | None, jupiter: HoldingCost | None, hours: float) -> None:
    st.markdown("**Total cost in USD, by hours held**")
    if phoenix is None or jupiter is None:
        st.caption("Needs both venues to fill this size.")
        return
    overlap = phoenix.upfront_low != phoenix.upfront_high
    breaks = [breakeven_hours(phoenix.upfront_low, phoenix.hourly, jupiter.upfront_low, jupiter.hourly)]
    longest = max(48.0, 2 * hours, 2 * max((b for b in breaks if b), default=0))
    points = []
    for step in range(41):
        held = longest * step / 40
        for name, venue in (("Phoenix", phoenix), ("Jupiter Perps", jupiter)):
            low, high = venue.total(held)
            points.append({"Hours": held, "Venue": name, "Low": low, "High": high,
                           "Cost": (low + high) / 2})
    base = alt.Chart(pd.DataFrame(points)).encode(x=alt.X("Hours:Q", title=None))
    layers = base.mark_line(strokeWidth=2).encode(
        y=alt.Y("Cost:Q", title=None),
        color=alt.Color("Venue:N", scale=VENUE_COLORS, legend=alt.Legend(orient="top", title=None)),
        tooltip=["Venue:N", alt.Tooltip("Hours:Q", format=".1f"),
                 alt.Tooltip("Low:Q", format=",.2f"), alt.Tooltip("High:Q", format=",.2f")],
    )
    if overlap:
        layers = layers + base.mark_area(opacity=0.2).encode(
            y="Low:Q", y2="High:Q", color=alt.Color("Venue:N", scale=VENUE_COLORS, legend=None)
        )
    st.altair_chart(layers.properties(height=CHART_HEIGHT))


def results(symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool) -> None:
    left, middle, right = st.columns([5, 5, 4])
    with left:
        phoenix = phoenix_block(symbol, size_usd, direction, hours, live_mode)
    with middle:
        jupiter = jupiter_block(symbol, size_usd, direction, hours, live_mode)
    with right:
        comparison_block(phoenix.cost, jupiter.cost, size_usd, hours, direction)
    first, second, third = st.columns([5, 5, 4])
    with first:
        size_chart(phoenix, jupiter, direction)
    with second:
        depth_chart(phoenix)
    with third:
        hours_chart(phoenix.cost, jupiter.cost, hours)


# ---- page
try:
    _ = (latest_snapshot(), latest_jupiter_snapshot(), latest_funding_snapshot())
except FileNotFoundError as problem:
    st.error(str(problem))
    st.stop()

with st.sidebar:
    st.markdown("### Solana Perps Cost Comparator")
    mode = st.radio(
        "Data", ["Live", "Saved snapshot"], horizontal=True,
        help="Live reads Solana every few seconds. The snapshot is a fixed reading for repeatable numbers.",
    )
    symbol = st.selectbox("Market", MARKETS)
    direction = st.radio("Direction", ["Long", "Short"], horizontal=True)
    size_usd = st.number_input(
        "Position size (USD)", min_value=100, max_value=50_000_000, value=10_000, step=1_000
    )
    hours = st.number_input(
        "Holding time (hours)", min_value=0.0, max_value=8_760.0, value=24.0, step=1.0
    )
    st.caption(
        "What does it cost to open a perpetual futures position, hold it and close it? "
        "Phoenix and Jupiter Perps compared on fees, slippage and holding costs."
    )
live_mode = mode == "Live"

live_price()

st.fragment(results, run_every=FAST_SECONDS if live_mode else None)(
    symbol, size_usd, direction, hours, live_mode
)

with st.expander("Assumptions and limits"):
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
- **Holding costs are held constant.** Phoenix funding is projected for the current hour with
  Phoenix's own published formula, and Jupiter's borrow rate is today's rate. Both change over time,
  and the price of the asset moving (profit or loss) is not part of the cost.
- **Jupiter borrow rates rest on an assumption.** To work them out, we divide Jupiter's stored
  loan figure by 1,000,000,000. That scale comes from example code that Jupiter's docs link to,
  not from the text of the docs.
- **Jupiter limits.** Only the maximum size of one position is checked, not the pool's free
  funds or the caps on all traders' longs and shorts.
- **Not included:** network fees, fee discounts and tiers, limit orders and liquidation.
"""
    )
