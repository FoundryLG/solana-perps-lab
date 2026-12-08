# Solana Perps Venue Cost Comparator

MSF 8615 Derivatives, Villanova University · Team: Luis G., Jacob Shelton, Luke Martini

**Live app:** https://perps-lab.streamlit.app/

Backup screenshots (2026-12-07): [saved snapshot](docs/screenshots/saved-snapshot.png), [Phoenix depth](docs/screenshots/phoenix-depth.png), [live, dark mode](docs/screenshots/live-dark.png).

## The question
For a given market, side, position size and holding period, which Solana perpetual futures venue (Phoenix or Jupiter Perps) costs least to enter, hold and exit?

*Status: the page compares Phoenix and Jupiter Perps for SOL, BTC and ETH: the cost to open and close, the cost of holding (Phoenix funding, Jupiter borrow fee), which venue is cheaper and the break-even holding time, from live Solana data or a saved snapshot.*

## Inputs and outputs
- **Inputs** (sidebar):
  - **Data:** Live (reads Solana every few seconds) or Saved snapshot (fixed, repeatable numbers).
  - **Market:** SOL, BTC or ETH perpetual futures.
  - **Direction:** Long or Short. It changes who pays funding and which Jupiter custody sets the borrow rate.
  - **Position size (USD):** notional value of the position, 100 to 50,000,000 USD. A hypothetical input, not an observed trade.
  - **Holding time (hours):** 0 to 8,760 hours. A hypothetical input.
- **Outputs:**
  - **Answer banner:** which venue is cheaper for this trade, or "Too close to call" when Phoenix's cost range overlaps Jupiter's total.
  - **A card per venue:** cost to open and close in USD and basis points (slippage and taker fees on Phoenix; base, price impact and additive fees on Jupiter), holding cost per hour (Phoenix funding, Jupiter borrow fee) and total cost for the holding time. A negative holding cost means the position receives it. "Cannot fill" when the size exceeds Phoenix's visible depth or Jupiter's position limit.
  - **Break-even:** the holding time after which the cheaper venue changes, at today's rates, if there is one.
  - **Charts:** total cost by position size, Phoenix order-book depth, and total cost by holding time.
  - **Live SOL/USD price** from Pyth, and whether each venue's numbers come from a live reading, the last usable reading or the saved snapshot.
- Total cost excludes price moves: it is the cost of trading, not the profit or loss.

## Data

| File in `data/` | Source | Date and time saved | Terms of use: can it be public? |
|---|---|---|---|
| `phoenix_book_2026-12-01.csv` | Phoenix accounts on Solana mainnet, read through the public RPC server: SOL, BTC, ETH order books, resting and spline quantity per price | 2026-12-01, UTC time and Solana slot on each row | Public blockchain data; our reading is that it can be published, not yet confirmed |
| `phoenix_market_2026-12-01.csv` | Same accounts: base taker fee and funding running total | 2026-12-01 | Same as above |
| `phoenix_funding_2026-12-01.csv` | Same Phoenix accounts: each market's funding accumulator (running total, integrated premium, interval, caps, band settings), the index price used to scale the band, and decimals | 2026-12-01, time and slot on each row | Same as above |
| `jupiter_custody_2026-12-01.csv` | Jupiter Perps custody accounts and Solana's clock, public RPC: fee settings, position limit, 60-second imbalance, utilization and hourly borrow rates for SOL, BTC, ETH | 2026-12-01, Solana time and slot on each row | Public blockchain data; not yet confirmed. Jupiter's published account layout states no license |

Jupiter's values are decoded by `jupiter.py` (Python only). Utilization and borrow rates are
**computed** from stored values with the documented formula; fee settings and positions are observed.

The Phoenix data is read straight from the blockchain, without Phoenix's API or website. It is
decoded by `phoenix.py` (Python only), following the layouts in the MIT-licensed decoder in Phoenix's
[Rise SDK](https://github.com/Ellipsis-Labs/rise-public). Run `python snapshot.py` to save a new dated
snapshot. The public RPC server is rate limited and not meant for production traffic
([Solana docs](https://solana.com/docs/references/clusters)).

**Live data on the page** is not saved. One request per second reads the SOL/USD price from
[Pyth](https://github.com/pyth-network/pyth-crosschain) price accounts, Jupiter's settings and Solana's
clock together. A Phoenix book (about 1.6 MB) is read every 5 seconds for the selected market. If the
server fails, the page keeps the last usable reading and waits longer between tries, and if there is
none it shows the saved snapshot, saying so. An overlapping Phoenix book is shown as a range. Choose "Saved snapshot" for fixed numbers.

How to read it:
- Spline quantity ignores each provider's risk limits, so depth is an **upper bound**. In this
  snapshot splines were most of the visible depth.
- A market is read up to 5 times until its best bid is below its best ask, and `read_attempts` records
  how many reads it took; a book that is still overlapping is saved as it is. On 2026-12-01 the SOL book
  overlapped in 38 of 40 live reads (BTC 0 of 8, ETH 1 of 8). `tick_usd` is the price step; files saved
  before it was added have none. The saved 2026-12-01 SOL book shows 6 reads because it was taken before the limit
  of 5.
- Times are when our computer read the accounts. The slot is Solana's own ordering.

## Method
**Order-book cost** (built). A market order walks the visible book from the best price. The fill
price is the quantity-weighted average of the prices used. Slippage cost in USD is
(fill price - mid) x quantity for a buy and (mid - fill price) x quantity for a sell, where mid is
the average of the best bid and ask on the same venue. It includes half the spread. If the visible
depth cannot fill the whole order, no cost is reported.

Each Phoenix price level adds resting limit orders and spline quotes. Spline quotes from different
providers can overlap; Phoenix then moves them to
[slide prices](https://docs.phoenix.trade/phoenix/matching-engine/spline-liquidity) before matching.
We found no published method for those prices, so an overlapping book is priced as a **range**. With L
the best ask, H the best bid and a price step `tick`: the *low* case moves asks below the middle of L and
H up, and bids above it down, leaving a one-tick spread; the *high* case moves asks up to H to H + tick
and bids down to L to L - tick. Moved quotes keep their quantity. The true cost is assumed to lie between
the two, which is an assumption: slide prices could in principle fall outside one tick of the overlap.
Slippage is measured from the middle of the best bid and ask; the total does not depend on that choice.

**Round-trip cost** (built). Quantity = position size in USD / mid price. The position is bought and
sold against the same snapshot. Total = slippage on both trades + the taker fee on both trades, where
each fee is quantity x average fill price x fee rate (0.035% on Phoenix,
[fee docs](https://docs.phoenix.trade/phoenix/matching-engine/fees)). A long and a short cost the same
until funding is added. Basis points are the cost divided by the position size, x 10,000.

**Jupiter fees** (built), from
[Jupiter's fee docs](https://docs.jup.ag/user-docs/trade/perps/fees). In basis points (bp = 0.01%):
a base fee on opening and on closing; a linear price impact fee, trade size / impact scalar rounded up
to a whole bp; and an additive fee, (imbalance after the trade / threshold) ^ exponent rounded up, then
divided by the fee factor and rounded up, charged only if the trade makes the imbalance worse and
leaves it above the threshold. The three together are capped. The imbalance is the net long-minus-short
flow of the past 60 seconds, read from the custody account.

**Jupiter borrow fee.** Position size x hourly rate x hours, rate held constant. The annual rate rises
along two straight segments with utilization = (locked + debt) / (owned + debt); hourly = annual /
8,760. Longs use the market's own custody, shorts the USDC custody. The stored debt has nine extra
decimal places, a scale taken from the
[example code](https://github.com/julianfssen/jupiter-perps-anchor-idl-parsing) Jupiter's docs link to.

**Phoenix funding** (built). Funding settles every hour; positive means longs pay shorts
([Phoenix docs](https://docs.phoenix.trade/phoenix/margin-and-risk/funding-rate)). The page projects what
will settle for the current hour from the market's on-chain accumulator, using a Python port
(`funding.py`) of the projection in Phoenix's own MIT-licensed code: the premium integrated so far plus
the premium now carried to the end of the hour, pushed toward the interest rate by at most the band
(`F = P + clamp(I - P, -R, R)`, 8-hour rate F, one eighth paid per hour; I = 0.01%, R = 0.05% for crypto
markets), divided by the period and capped. Funding for a holding time = quantity x USD per unit per hour
x hours, with the projected amount **held constant**. A short receives what a long pays. The index price
only scales the band; the middle of the best bid and ask is used. The running total in
`phoenix_market_*.csv` is not used for costs. **Checked against a real settlement** (the readings were not saved, so no test repeats this): 63 readings were
taken from 21:42 to 22:03 UTC on 2026-12-01. Twelve seconds before the 22:00 settlement the projection
was 9 lots (SOL), 75 (BTC) and 21 (ETH); the running total then rose by exactly 9, 75 and 21. All three
markets were at the baseline interest rate, so this does not test the band logic when the premium is
large; that part rests on the Rust comparison and the by-hand cases.

**Holding costs and comparison.** Total cost = open and close + holding cost x hours. Jupiter's holding
cost is its borrow fee. The page names the cheaper venue only if one venue is cheaper even at the other's
best case (Phoenix has a range while quotes overlap); otherwise it says too close to call. The
break-even is the holding time where the two totals are equal, hours = (upfront B - upfront A) /
(hourly A - hourly B), shown only if positive.

**Not built:** network fees, fee tiers, limit orders, liquidation, price moves and changing rates.

**Checked against Jupiter's website** (by hand, not repeated by a test). On 2026-12-07 (US time) Luis read the SOL
borrow rate on jup.ag/perps: 0.0014% per hour long and 0.0006% short. The deployed app, read at 00:45 UTC on
2026-12-08, showed 0.00141% and 0.00056%. Both agree at the four decimals Jupiter shows; the two were not read at
the same instant. The website's open fee plus price impact, 6.94 USD (0.06% + 0.01%), also matches the app's 7 bp
on that position size.

## Tests
Run `pytest`. The main formulas are compared with numbers established independently; other tests check
consistency, plausibility, failure handling or that the page shows what the formulas give:
- `tests/test_costs.py`: the fee matches Phoenix's documented example; round-trip cost matches money paid
  minus money received; unfillable sizes and bad fees.
- `tests/test_oracle.py`: decoding of a made-up Pyth account built field by field; rejects partly
  verified, wrong-asset or wrong-owner accounts.
- `tests/test_jupiter.py`: Jupiter's documented worked examples (base, linear, additive and borrow fees);
  by-hand imbalance and curve points; account decoding compared with stored output of a second decoder (not kept in this repository) on
  real account bytes; borrow rates worked from the raw fields; parameters compared with those printed in the docs.
- `tests/test_phoenix.py`: the Python reader gives the same books, fees and funding totals as Phoenix's
  Rust decoder on the same real account bytes; Phoenix's documented spline example; resting orders built
  byte by byte; address derivation against the Solana CLI.
- `tests/test_funding.py`: the projection reproduces Phoenix's Rust calculator on real account bytes
  (relative difference below 1e-9) and the documented formula worked by hand (no premium, a premium
  inside the band, above it, negative); the cap; funding cost signs for longs and shorts.
- `tests/test_phoenix_by_hand.py`: Phoenix numbers worked by hand from the saved 2026-12-01 files: a 150 SOL round trip (slippage and fees), funding for SOL, BTC and ETH against Phoenix's published formula, and the projection against the funding Phoenix actually settled between the two saved files. Summary in docs/phoenix-verification.md.
- `tests/test_comparison.py`: totals, break-even and "cheaper" worked by hand on made-up numbers.
- `tests/test_overlap.py`: the two bounding resolutions and the cost range worked by hand on a small book;
  fees on both ends; the range collapses for a book that does not overlap; low never exceeds high.
- `tests/test_live.py`: one request gives price and Jupiter; a bad part does not hide a good part; the
  retry wait doubles after failures and resets.
- `tests/test_app.py`: runs the page without a network: shown costs equal the formulas, the saved and
  last-usable fallbacks, an oversized trade is refused on both venues, and the assumptions are shown.
- `tests/test_orderbook.py`: fill prices match a second method (cumulative depth); identities such as
  a small round trip costing the spread; unfillable, empty, crossed and invalid inputs. Uses made-up
  books. A hand-worked example on the real saved book is in tests/test_phoenix_by_hand.py.
- `tests/test_venues.py`: invalid books are rejected, crossed books are flagged, save and reload, and
  checks on the saved snapshots (books ordered, any overlapping book has a price step, fee equal to the documented base fee).
- `cargo test --locked --manifest-path phoenix_reader/Cargo.toml` (optional): the Rust program that
  produced the expected values in `tests/fixtures/` reproduces Phoenix's spline example. Rust is only
  needed to regenerate that fixture.

The agent skill in `.agents/skills/check-the-numbers/` tells coding agents how to add checks like these.

## How to run
In a GitHub Codespace, or in VS Code on your laptop (first follow
[`docs/local-setup.md`](docs/local-setup.md); this also works where Codespaces are blocked):
```
pip install -r requirements.txt
pytest
streamlit run app.py
```
This needs only Python (3.12 or later) and works on Windows, Mac or Linux. Live data needs an
internet connection; "Saved snapshot" works offline. No Rust or Solana tools are needed.
New to Streamlit? [`docs/streamlit.md`](docs/streamlit.md) explains how an app works (the script
reruns from top to bottom on every click), with caching, layout and deployment.

## Limitations
What the app cannot tell you:
- **Price and rates are held constant.** The total ignores price moves, and funding and borrow rates stay at today's values for the whole holding time. Real rates change every hour.
- **Exit uses today's book.** The close is priced against the same snapshot as the open; the real book at exit will differ. Jupiter's close assumes no imbalance in the 60-second window.
- **Phoenix depth is an upper bound.** Spline quotes ignore each provider's risk limits, and they were most of the visible depth. So Phoenix's cost may be understated, which favors Phoenix at large sizes.
- **The saved snapshot is not one instant.** On 2026-12-01 the book was read at 18:34, Jupiter at 19:09 and funding at 21:44 UTC.
- **Overlapping Phoenix books are a range, not a price.** The live SOL book overlapped in 38 of 40 reads. The range assumes slide prices stay within one tick of the overlap; Phoenix has not published its method, so this is unverified.
- **Jupiter limits are partly checked.** Only the per-position size limit is read; pool liquidity and global long/short caps are not.
- **Jupiter's debt scale is inferred.** The 1e9 scale on stored debt comes from Jupiter's linked example code, not its docs; the page says so beside the borrow figures. One comparison of the short rate with Jupiter's website agreed (see Method), to the website's rounding only.
- **Funding's band logic is only partly tested on real data.** The projection matched a real settlement, but all three markets were at the baseline rate, so a large-premium hour is untested on chain.
- **Not modelled:** network fees, fee tiers, limit (maker) orders, liquidation and margin.
- **Live data depends on a public, rate-limited RPC server.** When it fails, the page shows the last usable reading or the saved snapshot and says which.

Observed versus assumed: order books, fees, fee settings, funding accumulators, custody balances and the SOL price are read from Solana. Utilization and borrow rates are computed from stored values with Jupiter's formula. Position size and holding time are the user's scenario. Constant rates, the exit book and the overlap range are assumptions.

## AI use
The team used Claude Code (Claude Sonnet 5.5) to plan the app, write the data readers, formulas, page and tests, and Claude (Claude Opus 5.5, with Claude in Chrome) to redesign the page, work Phoenix numbers by hand, update this README and run examiner practice. Each formula is checked against numbers established independently (documented examples, a second decoder, Phoenix's own Rust code, hand calculations and a real funding settlement); see Tests. Every use, with what was kept and how it was checked, is in `AI_LOG.md`.

## Team contributions
| Name | GitHub username | Main contributions |
|---|---|---|
| Luis G. | FoundryLG | Repository setup; data readers (phoenix.py, jupiter.py, oracle.py, live.py, snapshot.py); cost, funding and borrow formulas and their tests; first app pages |
| Jacob Shelton | jshelt03 | Page design (app.py); Phoenix verification (tests/test_phoenix_by_hand.py, docs/phoenix-verification.md) |
| Luke Martini | lukemartini15 | README (inputs and outputs, limitations, AI use, status); examiner practice in AI_LOG.md |

---

## Project objective: explain and verify
The team can explain what the app computes, why the method fits the question, and how each
displayed number was verified, and every member presents part of the group demo. The team is
responsible for the output, whoever or whatever wrote the code. The evidence: tests against
independent numbers (`tests/`) and `AI_LOG.md` (AI use, the critic's review, examiner practice),
scored against [`RUBRIC.md`](RUBRIC.md). Every member also makes at least one commit under their
own GitHub account (criterion 7).

## Files in this repository
| File | Who uses it | What it is for |
|---|---|---|
| `README.md` | You | This page: the question, data, method, checks, limitations and team |
| `AI_LOG.md` | You | How you used AI, the critic's findings and your fixes, and examiner practice |
| `RUBRIC.md` | You read it | How the app is graded |
| `AGENTS.md` | The agent | Standing rules it reads every session. Add a rule when it repeats a mistake |
| `PLAN.md` | The agent | Notes on the current task, so a new session can pick up where the last one stopped |
| `app.py`, `pricing.py`, `tests/`, `data/` | Code | The page, the formulas, the checks, the dated data files |
| `docs/` | You, when needed | Guides: [laptop setup](docs/local-setup.md), [coding agents](docs/agent-setup.md), [Streamlit](docs/streamlit.md), [git as a team](docs/git-and-teamwork.md) |

To read a `.md` file with its formatting: on github.com, click it. In a Codespace, right-click it
and choose **Open Preview** (Ctrl+Shift+V).

## Working with agents
Set up the agent you want with [`docs/agent-setup.md`](docs/agent-setup.md): GitHub Copilot (free
for students), Antigravity CLI, Codex or Claude Code. All of them read `AGENTS.md`. Use each tool's
built-in plan mode to plan a step. Two review helpers live in `.github/agents/`:
- `critic`: adversarial review in a new session; cannot edit files; findings go in `AI_LOG.md`
- `examiner`: asks practice questions for the group demo and scores them against `RUBRIC.md`

In Copilot, pick them from the agent menu. In other tools, start a new session and ask the agent
to read the file and follow it (`docs/agent-setup.md` has the prompt).

## Working as a team
See [`docs/git-and-teamwork.md`](docs/git-and-teamwork.md): pull before you start, one owner per
file, push when a piece of work is done, and what to do when git reports a merge conflict.
