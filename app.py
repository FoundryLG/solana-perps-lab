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

st.set_page_config(page_title="Solana Perps Cost Comparator", page_icon="📈")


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


def pair(low: float, high: float, unit: str, overlap: bool, sign: bool = False) -> str:
    """One number, or "low to high" while the Phoenix quotes overlap."""
    mark = "+" if sign else ""
    if not overlap:
        return f"{low:{mark},.2f} {unit}"
    return f"{low:{mark},.2f} to {high:{mark},.2f} {unit}"


def phoenix_section(
    symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool
) -> HoldingCost | None:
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
    rate, rate_time, funding_source = phoenix_funding(symbol, mid, live_mode)
    holding = funding_cost(quantity, direction.lower(), rate, hours)
    hourly = funding_cost(quantity, direction.lower(), rate, 1)
    result = None
    if cost is None:
        st.error(
            f"Cannot fill {size_usd:,} USD: the visible order book is not deep enough. "
            "No cost is shown for a partial fill."
        )
    else:
        low, high = cost
        result = HoldingCost(low.total, high.total, hourly)
        trade, funding_box, total = st.columns(3)
        trade.metric("Open and close", pair(low.total, high.total, "USD", overlap))
        funding_box.metric(f"Funding, {hours:g} h", f"{holding:+,.2f} USD")
        total_low, total_high = result.total(hours)
        total.metric("Total cost", pair(total_low, total_high, "USD", overlap))
        parts = {
            "Slippage when buying": "buy_slippage",
            "Slippage when selling": "sell_slippage",
            "Fee when buying": "buy_fee",
            "Fee when selling": "sell_fee",
        }
        rows = {label: (getattr(low, name), getattr(high, name)) for label, name in parts.items()}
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
        who = {1: "longs pay shorts", -1: "shorts pay longs", 0: "nobody pays"}[
            (rate > 0) - (rate < 0)
        ]
        st.caption(
            f"Funding now: {rate / mid:+.5%} of the position per hour ({who}), projected for the "
            f"current hour and held constant. As a {direction.lower()} you "
            f"{'pay' if hourly > 0 else 'receive' if hourly < 0 else 'neither pay nor receive'} it. "
            f"Funding reading: {funding_source.kind}"
            + (f" ({rate_time:%H:%M} UTC)" if funding_source.kind != "live" else "")
            + f". Reference price {mid:,.2f} USD (middle of the best bid and ask). 1 basis point "
            f"(bp) is 0.01%. Taker fee {fee:.3%} of each trade."
        )

    st.markdown("**How the cost of opening and closing grows with size**")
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
            alt.Chart(frame)
            .mark_area(color=BLUE, opacity=0.25)
            .encode(y="Low (bp):Q", y2="High (bp):Q", **axes)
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
    return result


def jupiter_section(
    symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool
) -> HoldingCost | None:
    st.subheader("Jupiter Perps")
    market, read_at, source = jupiter_reading(symbol, live_mode)
    describe(source, f"the {symbol} fee settings", read_at, market.slot)
    if size_usd > market.max_position_usd:
        st.error(
            f"Cannot fill {size_usd:,} USD: Jupiter's maximum for one {symbol} position is "
            f"{market.max_position_usd:,.0f} USD. No cost is shown."
        )
        return None
    trip = jupiter_round_trip(size_usd, direction.lower(), market.params, market.imbalance_usd)
    borrow = market.long_borrow_hourly if direction == "Long" else market.short_borrow_hourly
    hourly = borrow_cost(size_usd, borrow, 1)
    result = HoldingCost(trip.total_usd, trip.total_usd, hourly)
    trade, borrow_box, total = st.columns(3)
    trade.metric("Open and close", f"{trip.total_usd:,.2f} USD")
    borrow_box.metric(f"Borrow fee, {hours:g} h", f"{hourly * hours:,.2f} USD")
    total.metric("Total cost", f"{result.total(hours)[0]:,.2f} USD")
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
    st.caption(
        "Jupiter fills at the oracle price, so there is no slippage, only fees. Opening uses the "
        f"imbalance read now ({market.imbalance_usd:+,.0f} USD: long minus short trades in the "
        "last minute); closing assumes none. The borrow fee is charged on the full position at "
        f"{borrow:.5%} of it per hour, held constant."
    )
    return result


def comparison_section(
    phoenix: HoldingCost | None, jupiter: HoldingCost | None, size_usd: int, hours: float
) -> None:
    st.subheader(f"Comparison for {hours:g} hours")
    if phoenix is None or jupiter is None:
        st.info("A comparison needs both venues to fill this size.")
        return
    overlap = phoenix.upfront_low != phoenix.upfront_high
    p_low, p_high = phoenix.total(hours)
    (j_total, _) = jupiter.total(hours)
    st.table(
        pd.DataFrame(
            {
                "Open and close (USD)": [
                    pair(phoenix.upfront_low, phoenix.upfront_high, "", overlap).strip(),
                    f"{jupiter.upfront_low:,.2f}",
                ],
                "While held (USD)": [f"{phoenix.hourly * hours:+,.2f}", f"{jupiter.hourly * hours:+,.2f}"],
                "Total (USD)": [pair(p_low, p_high, "", overlap).strip(), f"{j_total:,.2f}"],
                "Total (bp)": [
                    pair(to_bps(p_low, size_usd), to_bps(p_high, size_usd), "", overlap).strip(),
                    f"{to_bps(j_total, size_usd):,.2f}",
                ],
            },
            index=["Phoenix", "Jupiter Perps"],
        )
    )
    winner = cheaper_venue(phoenix, jupiter, hours)
    if winner == "first":
        st.success(
            f"**Phoenix is cheaper** for this size and holding time, by {j_total - p_high:,.2f} "
            f"to {j_total - p_low:,.2f} USD."
        )
    elif winner == "second":
        st.success(
            f"**Jupiter Perps is cheaper** for this size and holding time, by {p_low - j_total:,.2f} "
            f"to {p_high - j_total:,.2f} USD."
        )
    else:
        st.info("**Too close to call:** the Phoenix range includes the Jupiter total.")

    crossings = [
        breakeven_hours(up, phoenix.hourly, jupiter.upfront_low, jupiter.hourly)
        for up in (phoenix.upfront_low, phoenix.upfront_high)
    ]
    found = sorted(h for h in crossings if h is not None)
    if not found:
        st.caption("Holding longer never changes which venue is cheaper (at today's rates).")
    elif len(found) == 1 or abs(found[0] - found[1]) < 0.05:
        st.caption(
            f"Which venue is cheaper changes after about {found[0]:,.1f} hours of holding "
            "(at today's rates)."
        )
    else:
        st.caption(
            f"Which venue is cheaper changes after about {found[0]:,.1f} to {found[1]:,.1f} hours "
            "of holding (at today's rates)."
        )

    longest = max(48.0, 2 * hours, 2 * max(found, default=0))
    points = []
    for step in range(0, 41):
        held = longest * step / 40
        for name, venue in (("Phoenix", phoenix), ("Jupiter Perps", jupiter)):
            low, high = venue.total(held)
            points.append({"Hours held": held, "Venue": name, "Low": low, "High": high,
                           "Cost (USD)": (low + high) / 2})
    chart = pd.DataFrame(points)
    colors = alt.Scale(domain=["Phoenix", "Jupiter Perps"], range=[BLUE, ORANGE])
    base = alt.Chart(chart).encode(x=alt.X("Hours held:Q"))
    layers = base.mark_line(strokeWidth=2).encode(
        y=alt.Y("Cost (USD):Q", title="Total cost (USD)"),
        color=alt.Color("Venue:N", scale=colors, legend=alt.Legend(orient="top", title=None)),
        tooltip=["Venue:N", alt.Tooltip("Hours held:Q", format=".1f"),
                 alt.Tooltip("Low:Q", format=",.2f"), alt.Tooltip("High:Q", format=",.2f")],
    )
    if overlap:
        layers = layers + base.mark_area(opacity=0.2).encode(
            y="Low:Q", y2="High:Q", color=alt.Color("Venue:N", scale=colors, legend=None)
        )
    st.altair_chart(layers)
    st.caption(
        "Total cost against holding time. A line that falls earns money while held (for example "
        "a short when Phoenix longs pay). The shaded band is the Phoenix range."
    )


def results(symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool) -> None:
    phoenix = phoenix_section(symbol, size_usd, direction, hours, live_mode)
    jupiter = jupiter_section(symbol, size_usd, direction, hours, live_mode)
    comparison_section(phoenix, jupiter, size_usd, hours)


live_price()

st.title("Solana Perps Cost Comparator")
st.write(
    "What does it cost to open a perpetual futures position and close it again? "
    "This page compares **Phoenix** and **Jupiter Perps** on fees, slippage and the cost of "
    "holding the position (funding on Phoenix, borrow fees on Jupiter)."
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
first, second, third, fourth = st.columns(4)
symbol = first.selectbox("Market", MARKETS)
direction = second.radio("Direction", ["Long", "Short"], horizontal=True)
size_usd = third.number_input(
    "Position size (USD)", min_value=100, max_value=50_000_000, value=10_000, step=1_000
)
hours = fourth.number_input("Holding time (hours)", min_value=0.0, max_value=8_760.0, value=24.0, step=1.0)

st.fragment(results, run_every=FAST_SECONDS if live_mode else None)(
    symbol, size_usd, direction, hours, live_mode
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
- **Holding costs are held constant.** Phoenix funding is projected for the current hour with
  Phoenix's own published formula, and Jupiter's borrow rate is today's rate. Both change over time,
  and the price of the asset moving (profit or loss) is not part of the cost.
- **Not included:** network fees, fee discounts and tiers, limit orders and liquidation.
"""
)
