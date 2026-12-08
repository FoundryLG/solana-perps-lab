"""Streamlit user interface. Formulas live in pricing.py; data reading in the other modules.

Run with: streamlit run app.py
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
    cheaper_venue,
    jupiter_round_trip,
    overlap_cost_range,
    to_bps,
    verdicts_over_time,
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
    page_icon=":material/candlestick_chart:",
    layout="wide",
    initial_sidebar_state="expanded",
)
# One look for the whole page. Colors use transparency so they work in light and dark mode.
st.markdown(
    """
<style>
header[data-testid="stHeader"] {height: 2.2rem; background: transparent;}
.stAppDeployButton {display: none;}
.block-container {padding: 1.9rem 1.6rem 0.6rem 1.6rem; max-width: 100%;}
div[data-testid="stVerticalBlock"] {gap: 0.5rem;}
[data-testid="stMetric"] {padding: 0;}
[data-testid="stMetricLabel"] p {font-size: 0.8rem; opacity: 0.75; text-transform: uppercase;
  letter-spacing: 0.04em;}
[data-testid="stMetricValue"] {font-size: 1.6rem; font-weight: 650;}
/* A cost range wraps onto a second line instead of being cut off */
[data-testid="stMetricValue"], [data-testid="stMetricValue"] * {white-space: normal !important;
  overflow: visible !important; text-overflow: clip !important;}
[data-testid="stTable"] table {font-size: 0.9rem;}
[data-testid="stTable"] td, [data-testid="stTable"] th {padding: 0.25rem 0.6rem;}
[data-testid="stCaptionContainer"] {line-height: 1.35;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {font-size: 0.8rem;}
.app-title {font-size: 1.55rem; font-weight: 700; line-height: 1.2; margin: 0;}
.app-subtitle {opacity: 0.75; font-size: 0.95rem; margin-top: 0.2rem;}
.icon {font-family: 'Material Symbols Rounded'; font-weight: normal; font-style: normal;
  line-height: 1; letter-spacing: normal; text-transform: none; white-space: nowrap;
  -webkit-font-feature-settings: 'liga'; font-feature-settings: 'liga'; vertical-align: -0.18em;}
.venue-head {display: flex; align-items: center; gap: 0.55rem; margin-bottom: 0.1rem;}
.venue-icon {font-size: 1.35rem; opacity: 0.9;}
.verdict-main .icon {font-size: 1.5rem; color: var(--accent); margin-right: 0.35rem;}
.venue-dot {width: 0.7rem; height: 0.7rem; border-radius: 50%; display: inline-block;}
.venue-name {font-size: 1.15rem; font-weight: 650;}
.venue-kind {font-size: 0.78rem; opacity: 0.7; border: 1px solid rgba(128,128,128,0.4);
  border-radius: 999px; padding: 0.05rem 0.5rem;}
.verdict {border-radius: 12px; padding: 0.6rem 1.1rem; border: 1px solid rgba(128,128,128,0.25);
  border-left: 6px solid var(--accent); background: rgba(128,128,128,0.06); margin-bottom: 0.9rem;}
.verdict-main {font-size: 1.3rem; font-weight: 650;}
.verdict-setup {font-size: 0.95rem; font-weight: 400; opacity: 0.75; margin-left: 0.6rem;}
.verdict-detail {font-size: 0.88rem; opacity: 0.85; margin-top: 0.1rem;}
.side-section {font-size: 0.75rem; font-weight: 700; letter-spacing: 0.08em;
  text-transform: uppercase; opacity: 0.6; margin: 0.7rem 0 0.1rem 0;}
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
    change = prices[-1] - prices[0] if prices[1:] else None
    st.metric(
        "Live SOL/USD (Pyth price on Solana)",
        f"{latest.price:,.3f} USD",
        delta=f"{change:+,.3f} since you opened the page" if change else None,
        help="For reference only. Costs below use each venue's own prices.",
    )
    st.caption(
        f"Published {latest.publish_time_utc:%H:%M:%S} UTC, {age:.0f} s ago · "
        f"±{latest.confidence:,.3f} USD · checked every {FAST_SECONDS} s"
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
            if context.jupiter and symbol in context.jupiter:
                good[("jupiter", symbol)] = (context.jupiter[symbol], context.read_at)
                return context.jupiter[symbol], context.read_at, Source("live")
            reason = "its accounts could not be decoded or the market is closed to new positions"
        if ("jupiter", symbol) in good:
            return (*good[("jupiter", symbol)], Source("last", reason))
    market = saved_jupiter(symbol)
    return market, market.time_utc, Source("saved", reason)


def describe(source: Source, what: str, read_at: datetime, slot: int | None = None) -> None:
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


def venue_header(name: str, color: str, kind: str, icon: str) -> None:
    st.markdown(
        f'<div class="venue-head"><span class="icon venue-icon" style="color:{color}">{icon}</span>'
        f'<span class="venue-name">{name}</span><span class="venue-kind">{kind}</span></div>',
        unsafe_allow_html=True,
    )


@dataclass(frozen=True)
class PhoenixView:
    """What the charts need from the Phoenix column."""

    cost: HoldingCost | None
    book: object
    fee: float
    mid: float
    overlap: bool
    not_live: tuple[str, ...]  # inputs that did not come from a live reading


def phoenix_block(
    symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool
) -> PhoenixView:
    venue_header("Phoenix", BLUE, "order book", "menu_book")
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
    if funding_source.kind != "live":
        describe(funding_source, f"{symbol} funding", rate_time)
    old = tuple(
        name
        for name, used in (("Phoenix book", source), ("Phoenix funding", funding_source))
        if used.kind != "live"
    )
    holding = funding_cost(quantity, direction.lower(), rate, hours)
    hourly = funding_cost(quantity, direction.lower(), rate, 1)
    if cost is None:
        st.error(
            f"Cannot fill {size_usd:,} USD: the visible order book is not deep enough. "
            "No cost is shown for a partial fill."
        )
        return PhoenixView(None, book, fee, mid, overlap, old)

    low, high = cost
    result = HoldingCost(low.total, high.total, hourly)
    total_low, total_high = result.total(hours)
    total, share = st.columns(2)
    total.metric(
        "Total cost",
        pair(total_low, total_high, "USD", overlap),
        help="Slippage and fees to open and close, plus funding for the hours held.",
    )
    share.metric(
        "Share of position",
        pair(to_bps(total_low, size_usd), to_bps(total_high, size_usd), "bp", overlap),
        help="Total cost as basis points of the position size. 1 bp = 0.01%.",
    )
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
    with st.expander("Cost breakdown", icon=":material/receipt_long:"):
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
        levels = book.bids + book.asks
        share_spline = sum(v.spline_quantity for v in levels) / sum(v.quantity for v in levels)
        who = {1: "longs pay shorts", -1: "shorts pay longs", 0: "nobody pays"}[(rate > 0) - (rate < 0)]
        st.caption(
            f"Slippage is measured from the reference price {mid:,.2f} USD (middle of the best "
            f"bid and ask). Taker fee {fee:.3%} of each trade. {share_spline:.0%} of the book "
            "comes from spline quotes, whose providers' risk limits are not applied, so depth is "
            f"an upper bound. Funding is {rate / mid:+.5%} of the position per hour ({who}), "
            "projected for the current hour and held constant. "
            f"Funding reading: {funding_source.kind}"
            + (f" ({rate_time:%Y-%m-%d %H:%M} UTC)." if funding_source.kind != "live" else ".")
        )
    you = "pay" if hourly > 0 else "receive" if hourly < 0 else "neither pay nor receive"
    st.caption(f"**Order book:** you pay slippage and fees, and as a {direction.lower()} you **{you}** funding.")
    return PhoenixView(result, book, fee, mid, overlap, old)


@dataclass(frozen=True)
class JupiterView:
    cost: HoldingCost | None
    market: object
    not_live: tuple[str, ...]


def jupiter_block(
    symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool
) -> JupiterView:
    venue_header("Jupiter Perps", ORANGE, "oracle pool", "water_drop")
    market, read_at, source = jupiter_reading(symbol, live_mode)
    describe(source, f"the {symbol} fee settings", read_at, market.slot)
    old = ("Jupiter settings",) if source.kind != "live" else ()
    if size_usd > market.max_position_usd:
        st.error(
            f"Cannot fill {size_usd:,} USD: Jupiter's maximum for one {symbol} position is "
            f"{market.max_position_usd:,.0f} USD. No cost is shown."
        )
        return JupiterView(None, market, old)
    trip = jupiter_round_trip(size_usd, direction.lower(), market.params, market.imbalance_usd)
    borrow = market.long_borrow_hourly if direction == "Long" else market.short_borrow_hourly
    hourly = borrow_cost(size_usd, borrow, 1)
    result = HoldingCost(trip.total_usd, trip.total_usd, hourly)
    total, share = st.columns(2)
    total.metric(
        "Total cost",
        f"{result.total(hours)[0]:,.2f} USD",
        help="Fees to open and close, plus the borrow fee for the hours held.",
    )
    share.metric(
        "Share of position",
        f"{to_bps(result.total(hours)[0], size_usd):,.2f} bp",
        help="Total cost as basis points of the position size. 1 bp = 0.01%.",
    )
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
    with st.expander("Cost breakdown", icon=":material/receipt_long:"):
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
            "Opening uses the imbalance read now "
            f"({market.imbalance_usd:+,.0f} USD: long minus short trades in the last minute); "
            "closing assumes none. The borrow fee is "
            f"{borrow:.5%} of the position per hour, charged on the full size and held constant."
        )
    st.caption("**Oracle price:** no slippage; you pay fees to open and close, plus a borrow fee.")
    return JupiterView(result, market, old)


def verdict_block(
    phoenix: HoldingCost | None, jupiter: HoldingCost | None, symbol: str, size_usd: int,
    hours: float, direction: str, not_live: tuple[str, ...] = (),
) -> None:
    """The answer to the page's question, in one sentence, at the top."""
    setup = f"for a {direction.lower()} of {size_usd:,} USD of {symbol}, held {hours:g} h"
    icon = "emoji_events"
    if phoenix is None or jupiter is None:
        icon = "block"
        main, detail, accent = (
            "No comparison for this size",
            "A comparison needs both venues to fill this size. See the messages below.",
            "rgba(128,128,128,0.6)",
        )
    else:
        overlap = phoenix.upfront_low != phoenix.upfront_high
        p_low, p_high = phoenix.total(hours)
        j_total = jupiter.total(hours)[0]
        winner = cheaper_venue(phoenix, jupiter, hours)
        totals = f"Phoenix {pair(p_low, p_high, 'USD', overlap)} · Jupiter Perps {j_total:,.2f} USD"
        if winner == "first":
            saving = pair(j_total - p_high, j_total - p_low, "USD", overlap)
            main, accent = f"Phoenix is cheaper by {saving}", BLUE
        elif winner == "second":
            saving = pair(p_low - j_total, p_high - j_total, "USD", overlap)
            main, accent = f"Jupiter Perps is cheaper by {saving}", ORANGE
        else:
            main, accent, icon = "Too close to call", "rgba(128,128,128,0.6)", "balance"
            totals += " (the Phoenix range includes the Jupiter total)"
        detail = (
            f"Total cost to open, hold and close: {totals}. Phoenix's cost may be understated, "
            "most for large sizes, because spline providers' risk limits are not applied."
        )
        if not_live:
            detail += f" <b>Not live: {', '.join(not_live)}.</b>"
    st.markdown(
        f'<div class="verdict" style="--accent:{accent}">'
        f'<div class="verdict-main"><span class="icon">{icon}</span>{main}'
        f'<span class="verdict-setup">{setup}</span></div>'
        f'<div class="verdict-detail">{detail}</div></div>',
        unsafe_allow_html=True,
    )


def comparison_block(
    phoenix: HoldingCost | None, jupiter: HoldingCost | None, size_usd: int, hours: float,
) -> None:
    venue_header("Side by side", "rgba(128,128,128,0.9)", f"{hours:g} h held", "compare_arrows")
    if phoenix is None or jupiter is None:
        st.info("A comparison needs both venues to fill this size.")
        return
    overlap = phoenix.upfront_low != phoenix.upfront_high
    p_low, p_high = phoenix.total(hours)
    j_total = jupiter.total(hours)[0]
    st.table(
        pd.DataFrame(
            {
                "USD": [pair(p_low, p_high, "", overlap), f"{j_total:,.2f}"],
                "bp": [
                    pair(to_bps(p_low, size_usd), to_bps(p_high, size_usd), "", overlap),
                    f"{to_bps(j_total, size_usd):,.2f}",
                ],
                "USD per hour": [f"{phoenix.hourly:+,.4f}", f"{jupiter.hourly:+,.4f}"],
            },
            index=["Phoenix", "Jupiter Perps"],
        )
    )
    st.caption(f"**Break-even:** {breakeven_text(phoenix, jupiter)}")


def breakeven_text(phoenix: HoldingCost, jupiter: HoldingCost) -> str:
    """Which venue is cheaper at each holding time, in words."""
    names = {"first": "Phoenix is cheaper", "second": "Jupiter Perps is cheaper",
             "unclear": "it is too close to call"}
    answers = verdicts_over_time(phoenix, jupiter)
    if len(answers) == 1:
        return (f"{names[answers[0][1]]} at any holding time, at today's rates. A negative amount "
                "per hour is earned while the position is open.")
    parts = [
        f"{names[answer]} until about {end:,.1f} h"
        for (_, answer), (end, _) in zip(answers, answers[1:])
    ]
    return f"{', then '.join(parts)}, then {names[answers[-1][1]]} (at today's rates)."


CHART_HEIGHT = 225
VENUE_COLORS = alt.Scale(domain=["Phoenix", "Jupiter Perps"], range=[BLUE, ORANGE])


def size_chart(phoenix: PhoenixView, jupiter: JupiterView, direction: str) -> None:
    st.caption("Open-and-close cost by position size.")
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
        x=alt.X("Size:Q", title="Position size (USD, log scale)", scale=alt.Scale(type="log"),
                axis=alt.Axis(format="~s")),
        color=alt.Color("Venue:N", scale=VENUE_COLORS, legend=alt.Legend(orient="top", title=None)),
        tooltip=["Venue:N", alt.Tooltip("Size:Q", format=",.0f"),
                 alt.Tooltip("Low:Q", format=".2f"), alt.Tooltip("High:Q", format=".2f")],
    )
    layers = base.mark_line(strokeWidth=2, point=True).encode(y=alt.Y("Low:Q", title="Cost (bp)"))
    if phoenix.overlap:
        layers = layers + base.mark_area(opacity=0.2).encode(y="Low:Q", y2="High:Q")
    st.altair_chart(layers.properties(height=CHART_HEIGHT))


def depth_chart(phoenix: PhoenixView) -> None:
    st.caption("USD available at or better than each price, within 1% of the middle.")
    depth = []
    for label, side in (("Bids (buyers)", "bids"), ("Asks (sellers)", "asks")):
        running = 0.0
        for price, available in phoenix.book.pairs(side):
            running += price * available
            if abs(price / phoenix.mid - 1) <= 0.01:
                depth.append({"Price": price, "Depth": running, "Side": label})
    base = alt.Chart(pd.DataFrame(depth)).encode(
        x=alt.X("Price:Q", title="Price (USD)", scale=alt.Scale(zero=False)),
        y=alt.Y("Depth:Q", title="Cumulative depth (USD)", axis=alt.Axis(format="~s")),
        color=alt.Color(
            "Side:N",
            scale=alt.Scale(domain=["Bids (buyers)", "Asks (sellers)"], range=[BLUE, ORANGE]),
            legend=alt.Legend(orient="top", title=None),
        ),
        tooltip=["Side:N", alt.Tooltip("Price:Q", format=",.2f"),
                 alt.Tooltip("Depth:Q", format=",.0f")],
    )
    # Between two prices, a bid depth belongs to the higher price and an ask depth to the lower
    bid_line, ask_line = (
        base.transform_filter(alt.datum.Side == label).mark_line(interpolate=step, strokeWidth=2)
        for label, step in (("Bids (buyers)", "step-before"), ("Asks (sellers)", "step-after"))
    )
    st.altair_chart((bid_line + ask_line).properties(height=CHART_HEIGHT))


def hours_chart(phoenix: HoldingCost | None, jupiter: HoldingCost | None, hours: float) -> None:
    st.caption("Where the lines cross, the cheaper venue changes. A shaded Phoenix range shows both of its ends.")
    if phoenix is None or jupiter is None:
        st.caption("Needs both venues to fill this size.")
        return
    overlap = phoenix.upfront_low != phoenix.upfront_high
    longest = max(48.0, 2 * hours, 2 * verdicts_over_time(phoenix, jupiter)[-1][0])
    points = []
    for step in range(41):
        held = longest * step / 40
        for name, venue in (("Phoenix", phoenix), ("Jupiter Perps", jupiter)):
            low, high = venue.total(held)
            points.append({"Hours": held, "Venue": name, "Low": low, "High": high})
    base = alt.Chart(pd.DataFrame(points)).encode(x=alt.X("Hours:Q", title="Hours held"))
    layers = base.mark_line(strokeWidth=2).encode(
        y=alt.Y("Low:Q", title="Total cost (USD)"),
        color=alt.Color("Venue:N", scale=VENUE_COLORS, legend=alt.Legend(orient="top", title=None)),
        tooltip=["Venue:N", alt.Tooltip("Hours:Q", format=".1f"),
                 alt.Tooltip("Low:Q", format=",.2f"), alt.Tooltip("High:Q", format=",.2f")],
    )
    if overlap:
        high_line = base.mark_line(strokeWidth=2).encode(
            y="High:Q", color=alt.Color("Venue:N", scale=VENUE_COLORS, legend=None)
        )
        band = base.mark_area(opacity=0.2).encode(
            y="Low:Q", y2="High:Q", color=alt.Color("Venue:N", scale=VENUE_COLORS, legend=None)
        )
        layers = layers + high_line + band
    st.altair_chart(layers.properties(height=CHART_HEIGHT))


def breakeven_chart(phoenix: HoldingCost | None, jupiter: HoldingCost | None) -> None:
    """Total cost against days held. Dashed lines mark where the cheaper venue changes."""
    st.caption(
        "Fees and slippage are paid once; funding and borrow build up every day. "
        "Dashed lines mark the days held where the cheaper venue changes."
    )
    if phoenix is None or jupiter is None:
        st.caption("Needs both venues to fill this size.")
        return
    names = {"first": "Phoenix", "second": "Jupiter Perps", "unclear": "Too close to call"}
    answers = verdicts_over_time(phoenix, jupiter)
    flips = [hours / 24 for hours, _ in answers[1:]]
    longest = max(30.0, 1.5 * flips[-1]) if flips else 30.0
    points = []
    for step in range(61):
        days = longest * step / 60
        for name, venue in (("Phoenix", phoenix), ("Jupiter Perps", jupiter)):
            low, high = venue.total(days * 24)
            points.append({"Days": days, "Venue": name, "Low": low, "High": high})
    base = alt.Chart(pd.DataFrame(points)).encode(x=alt.X("Days:Q", title="Days held"))
    color = alt.Color("Venue:N", scale=VENUE_COLORS, legend=alt.Legend(orient="top", title=None))
    layers = base.mark_line(strokeWidth=2).encode(
        y=alt.Y("Low:Q", title="Total cost (USD)"), color=color,
        tooltip=["Venue:N", alt.Tooltip("Days:Q", format=".1f"),
                 alt.Tooltip("Low:Q", format=",.2f"), alt.Tooltip("High:Q", format=",.2f")],
    )
    if phoenix.upfront_low != phoenix.upfront_high:
        layers = layers + base.mark_area(opacity=0.2).encode(y="Low:Q", y2="High:Q", color=color)
    if flips:
        rules = pd.DataFrame({"Days": flips})
        layers = layers + alt.Chart(rules).mark_rule(strokeDash=[4, 4], color="gray").encode(
            x="Days:Q", tooltip=[alt.Tooltip("Days:Q", title="Cheaper venue changes (days)", format=".1f")]
        )
    st.altair_chart(layers.properties(height=CHART_HEIGHT))
    if not flips:
        st.caption(f"**{names[answers[0][1]]}** stays cheaper at any holding period, at today's rates.")
        return
    steps = [f"**{names[answers[0][1]]}**"]
    steps += [f"after {start / 24:,.1f} days ({start:,.1f} h) **{names[answer]}**" for start, answer in answers[1:]]
    st.caption("Cheaper: " + ", then ".join(steps) + " (at today's funding and borrow rates).")


def results(symbol: str, size_usd: int, direction: str, hours: float, live_mode: bool) -> None:
    answer = st.container()  # filled last, shown first
    left, middle, right = st.columns([5, 5, 5])
    with left, st.container(border=True):
        phoenix = phoenix_block(symbol, size_usd, direction, hours, live_mode)
    with middle, st.container(border=True):
        jupiter = jupiter_block(symbol, size_usd, direction, hours, live_mode)
    with right, st.container(border=True):
        comparison_block(phoenix.cost, jupiter.cost, size_usd, hours)
    with answer:
        not_live = phoenix.not_live + jupiter.not_live if live_mode else ()
        verdict_block(phoenix.cost, jupiter.cost, symbol, size_usd, hours, direction, not_live)
    with right:
        by_size, book_depth, by_hours, by_days = st.tabs([":material/bar_chart: By size", ":material/stacked_line_chart: Phoenix depth",
                                                           ":material/schedule: By hours held", ":material/event: Break-even"])
    with by_size:
        size_chart(phoenix, jupiter, direction)
    with book_depth:
        depth_chart(phoenix)
    with by_hours:
        hours_chart(phoenix.cost, jupiter.cost, hours)
    with by_days:
        breakeven_chart(phoenix.cost, jupiter.cost)


def theme_switch() -> None:
    """Light or dark mode for this browser.

    Streamlit has no command to change the theme from Python. It remembers each visitor's
    choice (the Settings menu) in the browser's local storage, so the toggle writes that same
    choice and reloads the page. The storage key below is Streamlit's own (version 1.68); if a
    later Streamlit changes it, the toggle stops working but the Settings menu still does.
    """
    current = st.context.theme.type  # "light" or "dark", as the browser shows it now
    dark = st.toggle(
        ":material/dark_mode: Dark mode", value=current == "dark",
        help="Switches this browser between light and dark mode. The page reloads and the "
        "inputs return to their defaults.",
    )
    wanted = "Dark" if dark else "Light"
    if current is not None and wanted.lower() != current:
        st.html(
            "<script>localStorage.setItem('stActiveTheme-' + window.location.pathname + '-v2', "
            f"JSON.stringify('{wanted}')); window.location.reload();</script>",
            unsafe_allow_javascript=True,
        )


# ---- page
try:
    _ = (latest_snapshot(), latest_jupiter_snapshot(), latest_funding_snapshot())
except FileNotFoundError as problem:
    st.error(str(problem))
    st.stop()

with st.sidebar:
    st.markdown("#### :material/candlestick_chart: Perps Cost Comparator")
    st.caption("Phoenix vs Jupiter Perps on Solana: fees, slippage and holding costs.")
    mode = st.radio(
        ":material/sensors: Data", ["Live", "Saved snapshot"], horizontal=True,
        help="Live reads Solana every few seconds. The snapshot is a fixed reading for repeatable numbers.",
    )
    st.markdown('<div class="side-section">Your trade</div>', unsafe_allow_html=True)
    symbol = st.selectbox(":material/token: Market", MARKETS, help="The perpetual futures market to trade.")
    direction = st.radio(
        ":material/swap_vert: Direction", ["Long", "Short"], horizontal=True,
        help="Long profits if the price rises, short if it falls. It changes who pays funding.",
    )
    size_usd = st.number_input(
        ":material/payments: Position size (USD)", min_value=100, max_value=50_000_000, value=10_000, step=1_000,
        help="Notional value of the position, not the collateral posted.",
    )
    hours = st.number_input(
        ":material/schedule: Holding time (hours)", min_value=0.0, max_value=8_760.0, value=24.0, step=1.0,
        help="How long the position stays open before it is closed. 0 = open and close at once.",
    )
    with st.expander("How to read this page", icon=":material/menu_book:"):
        st.markdown(
            """
- **Total cost** = open + close + holding cost. Price moves (your profit or loss) are not included.
- **Slippage**: on an order book, a market order fills at worse prices as it uses up each level.
- **Funding** (Phoenix): paid hourly between longs and shorts. Negative means you receive it.
- **Borrow fee** (Jupiter): paid hourly on the full position size.
- **bp**: basis point, 0.01% of the position size.
"""
        )
    theme_switch()
live_mode = mode == "Live"

title, price = st.columns([3, 2], vertical_alignment="center")
with title:
    st.markdown(
        '<div class="app-title"><span class="icon" style="color:#2a78d6">candlestick_chart</span> '
        "Solana Perps Cost Comparator</div>"
        '<div class="app-subtitle">Which venue costs less to open, hold and close a perpetual '
        "futures position: Phoenix or Jupiter Perps?</div>",
        unsafe_allow_html=True,
    )
with price:
    live_price()

st.fragment(results, run_every=FAST_SECONDS if live_mode else None)(
    symbol, size_usd, direction, hours, live_mode
)

with st.expander("Assumptions and limits", icon=":material/info:"):
    st.markdown(
        """
- **Phoenix depth is an upper bound.** Spline quotes make up most of its book, and the risk limits
  of the traders providing them are not applied. So Phoenix's cost may be understated, which favors
  Phoenix at large sizes.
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
st.caption(
    "Data: Solana accounts read through a public RPC server (Phoenix, Jupiter Perps, Pyth). "
    "No venue APIs, wallets or keys. For education only, not investment advice. "
    "How the numbers are checked: README.md and docs/phoenix-verification.md."
)
