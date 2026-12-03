# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

The project rules shared by every coding agent are in `AGENTS.md`, imported here. Edit rules there
rather than repeating them in this file.

@AGENTS.md

## Commands

The app must run on any computer: running it needs only Python. Dependencies live in `.venv`
(git-ignored). CI runs `pytest -q` on Python 3.12 (and the optional Rust tests) on every push and pull
request, so avoid syntax or library features newer than 3.12. There is no build step or linter.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # first time only
.venv/bin/pytest -q                                                  # all tests
.venv/bin/pytest tests/test_orderbook.py                             # one file
.venv/bin/pytest "tests/test_orderbook.py::test_rejects_bad_quantity" # one test
.venv/bin/pytest -k round_trip                                       # tests matching a name
.venv/bin/streamlit run app.py                                       # app at http://localhost:8501
.venv/bin/python snapshot.py                                         # save today's on-chain data
cargo test --locked --manifest-path phoenix_reader/Cargo.toml        # optional: Rust decoder, only for regenerating fixtures
```

`pytest.ini` puts the repo root on the import path, so tests use `from pricing import ...`.

## Architecture

The app compares the cost of entering, holding and exiting a perpetual futures position on Phoenix
and Jupiter Perps (SOL, BTC, ETH). Data comes **only from Solana accounts** through an RPC server:
no venue APIs, wallet, keys or transactions. `PLAN.md` holds the current step, decisions and open
questions; read it first.

Total cost = entry and exit slippage + entry and exit fees + funding or borrow cost over the holding
period. Data flows one way:

- `rpc.py` is the one RPC call (plus a retry gate). `phoenix.py`, `jupiter.py` and `oracle.py`
  read and decode accounts with the standard library only; `live.py` combines the price and
  Jupiter into one request per second.
- `venues.py` holds the `Book` and `MarketState` shapes. `snapshot.py` saves and loads dated files in
  `data/`, so the page and tests work without the network.
- `funding.py` holds the Phoenix funding projection; `pricing.py` holds the other pure cost formulas
  (including `HoldingCost` and the break-even).
- `app.py` is the UI only. Live mode reads through `live.py`; the page falls back to the last usable
  reading, then to the newest snapshot. `tests/test_app.py` replaces `live` so tests need no network.
- `phoenix_reader/` (Rust, optional) uses Phoenix's own decoder. It produced the expected values in
  `tests/fixtures/phoenix_accounts_*.json.gz`, which `tests/test_phoenix.py` compares the Python
  reader against. It is not needed to run the app.

**Current state:** live page with SOL price, Phoenix and Jupiter fees, slippage, holding costs, a
comparison with break-even, and fallbacks. Layout: wide, controls in the sidebar, a slim live-price row,
then an answer banner and three columns (Phoenix, Jupiter, comparison with the charts as tabs below it), sized to fit one screen
(about 1366x768 and up) without scrolling; long text goes in expanders. Keep it that way: check with a
screenshot after layout changes. Page logic is one fragment, `results`, in `app.py`.

## Conventions that span files

- `pricing.py` takes a book side as `(price, quantity)` pairs, best price first (`Book.pairs`).
- A book that cannot fill the whole order gives `None`, which the app must show as "cannot fill".
  Never report a partial fill's cost. Invalid input raises `ValueError`.
- A locked or crossed Phoenix book (`Book.is_crossed`) is priced as a range with
  `pricing.overlap_cost_range` (needs `Book.tick_usd`), because Phoenix reprices overlapping spline
  quotes by an unpublished method. Never show a single number for it.
- Spline quantity ignores trader risk limits, so depth is an upper bound. Say so wherever shown.
- Phoenix's stored funding is a running total; a cost uses the projection in `funding.py` (USD per base
  unit per hour, positive = longs pay). `AGENTS.md` asks for annual decimals and time in years, so make
  any per-hour or per-interval quantity explicit in its name.
- Jupiter Perps has no order book or funding rate: it charges fees (whole bps) plus an hourly
  borrow fee. `tests/fixtures/` holds real account bytes for its decoder; Jupiter's docs worked
  examples are the references for its formulas.
- Never make the page depend on Rust, cargo or the Solana CLI.
- The Dark mode toggle in `app.py` writes Streamlit's own browser setting (`stActiveTheme-<path>-v2`, Streamlit 1.68) and reloads. After a Streamlit upgrade, check it still switches; the Settings menu always works.
- Do not call venue APIs. Phoenix's terms restrict automated access to its services, and Jupiter's
  API license bars sharing its data.

## Review helpers outside `.claude/`

Claude Code does not load these automatically; read the file and follow it:

- `.agents/skills/check-the-numbers/SKILL.md`: whenever a calculation or displayed number changes.
- `.github/agents/critic.agent.md` (fresh session, edits nothing) and
  `.github/agents/examiner.agent.md` (demo practice).
