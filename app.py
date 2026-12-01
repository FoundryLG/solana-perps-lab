"""Streamlit user interface. Formulas live in pricing.py; data loading in the other modules.

Run with:  streamlit run app.py
"""
from datetime import UTC, datetime

import altair as alt
import pandas as pd
import streamlit as st

import oracle
from pricing import mid_price, round_trip_cost, to_bps
from snapshot import latest_snapshot, load_book, load_market_state
from venues import MARKETS

BLUE, ORANGE = "#2a78d6", "#eb6834"
REFRESH_SECONDS = 5
STALE_SECONDS = 90
HISTORY_POINTS = 120
CHART_SIZES = [1_000 * step for step in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1_000, 2_000, 5_000)]

st.set_page_config(page_title="Solana Perps Cost Comparator", page_icon="📈")


@st.cache_data(ttl=REFRESH_SECONDS, show_spinner=False)
def current_sol_price() -> oracle.OraclePrice:
    # Cached, so all viewers share one request to the RPC server every few seconds.
    return oracle.fetch_sol_price()


@st.fragment(run_every=REFRESH_SECONDS)
def live_price() -> None:
    history = st.session_state.setdefault("sol_prices", {})
    try:
        latest = current_sol_price()
    except (OSError, ValueError):
        st.warning("The live SOL price is unavailable right now. Trying again shortly.")
        return
    history[latest.publish_time_utc] = latest.price
    for old in sorted(history)[:-HISTORY_POINTS]:
        del history[old]
    prices = [history[time] for time in sorted(history)]

    age = latest.age_seconds(datetime.now(UTC))
    st.metric(
        "Live SOL/USD (Pyth price on Solana)",
        f"{latest.price:,.3f} USD",
        delta=f"{prices[-1] - prices[0]:+,.3f} since you opened the page" if prices[1:] else None,
        chart_data=prices if prices[1:] else None,
        border=True,
    )
    st.caption(
        f"Published {latest.publish_time_utc:%H:%M:%S} UTC, {max(age, 0):.0f} s ago. "
        f"Uncertainty ±{latest.confidence:,.3f} USD. Checks every {REFRESH_SECONDS} s. "
        "This price is for reference: the costs below use the saved snapshot."
    )
    if age > STALE_SECONDS:
        st.warning(f"This price is more than {STALE_SECONDS} seconds old.")


@st.cache_data
def load_snapshot(book_path: str, state_path: str, symbol: str):
    return load_book(book_path, symbol), load_market_state(state_path, symbol)


live_price()

st.title("Solana Perps Cost Comparator")
st.write(
    "What does it cost to open a perpetual futures position and close it again? "
    "**This first version covers Phoenix only**; Jupiter Perps and funding costs come next."
)

try:
    book_path, state_path = latest_snapshot()
except FileNotFoundError as problem:
    st.error(str(problem))
    st.stop()

left, right = st.columns(2)
symbol = left.selectbox("Market", MARKETS)
size_usd = right.number_input(
    "Position size (USD)", min_value=100, max_value=50_000_000, value=10_000, step=1_000
)

book, state = load_snapshot(book_path, state_path, symbol)
bids, asks = book.pairs("bids"), book.pairs("asks")
mid = mid_price(bids, asks)
quantity = size_usd / mid

st.info(
    f"Saved snapshot, not live: Phoenix {symbol} order book read "
    f"{book.time_utc:%Y-%m-%d %H:%M} UTC (Solana slot {book.slot:,}). Mid price {mid:,.2f} USD."
)

st.subheader("Round-trip cost")
cost = round_trip_cost(bids, asks, quantity, state.taker_fee_fraction)
if cost is None:
    st.error(
        f"Cannot fill {size_usd:,} USD: the visible order book is not deep enough. "
        "No cost is shown for a partial fill."
    )
else:
    total, bps, units = st.columns(3)
    total.metric("Total cost", f"{cost.total:,.2f} USD")
    bps.metric("Share of position", f"{to_bps(cost.total, size_usd):,.2f} bp")
    units.metric("Position", f"{quantity:,.4f} {symbol}")
    parts = {
        "Slippage when buying": cost.buy_slippage,
        "Slippage when selling": cost.sell_slippage,
        "Fee when buying": cost.buy_fee,
        "Fee when selling": cost.sell_fee,
    }
    st.table(
        pd.DataFrame(
            {
                "USD": [f"{value:,.2f}" for value in parts.values()],
                "Basis points": [f"{to_bps(value, size_usd):,.2f}" for value in parts.values()],
            },
            index=list(parts),
        )
    )
    st.caption(
        f"Average buy price {cost.buy_price:,.4f} USD, average sell price "
        f"{cost.sell_price:,.4f} USD. 1 basis point (bp) is 0.01%. Slippage is the distance from "
        f"the mid price. Taker fee {state.taker_fee_fraction:.3%} of each trade. "
        "A long and a short cost the same here."
    )

st.subheader("How cost grows with size")
curve = []
for size in CHART_SIZES:
    point = round_trip_cost(bids, asks, size / mid, state.taker_fee_fraction)
    if point is not None:
        curve.append({"Size (USD)": size, "Cost (bp)": to_bps(point.total, size)})
st.altair_chart(
    alt.Chart(pd.DataFrame(curve))
    .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(color=BLUE, size=60))
    .encode(
        x=alt.X("Size (USD):Q", scale=alt.Scale(type="log"), axis=alt.Axis(format="~s")),
        y=alt.Y("Cost (bp):Q", title="Round-trip cost (bp)"),
        tooltip=[
            alt.Tooltip("Size (USD):Q", format=",.0f"),
            alt.Tooltip("Cost (bp):Q", format=".2f"),
        ],
    )
)
st.caption("Size axis is logarithmic. Sizes the book cannot fill are left out.")

st.subheader("Order book depth")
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
st.caption("Amount available within 1% of the mid price.")

levels = book.bids + book.asks
spline_share = sum(v.spline_quantity for v in levels) / sum(v.quantity for v in levels)
st.subheader("Assumptions and limits")
st.markdown(
    f"""
- **Depth is an upper bound.** {spline_share:.0%} of the quantity in this book comes from spline
  quotes, and the risk limits of the traders providing them are not applied.
- **One moment in time.** Opening and closing use the same snapshot, with no price change between.
- **Calm moments are favored.** When spline quotes overlap, the book is read again.
- **Not included yet:** funding while the position is open, Jupiter Perps, network fees,
  fee discounts and liquidation.
- **Jupiter borrow rates will rest on an assumption.** They are not shown yet. To work them out,
  we divide Jupiter's stored loan figure by 1,000,000,000. That scale comes from example code
  that Jupiter's docs link to, not from the text of the docs.
"""
)
