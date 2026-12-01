# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

The project rules shared by every coding agent are in `AGENTS.md`, imported here. Edit rules there
rather than repeating them in this file.

@AGENTS.md

## Commands

The app must run on any computer: running it may need only Python. Dependencies live in `.venv` (git-ignored). CI runs `pytest -q` on Python 3.12 on every push and
pull request, so avoid syntax or library features newer than 3.12. The app needs no build step and there is no linter; the Rust reader (Rust 1.89+) is
built by cargo when first run.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # first time only
.venv/bin/pytest -q                                                  # all tests
.venv/bin/pytest tests/test_orderbook.py                             # one file
.venv/bin/pytest "tests/test_orderbook.py::test_rejects_bad_quantity" # one test
.venv/bin/pytest -k round_trip                                       # tests matching a name
.venv/bin/streamlit run app.py                                       # app at http://localhost:8501
.venv/bin/python snapshot.py                                         # save today's on-chain data (cargo)
cargo test --locked --manifest-path phoenix_reader/Cargo.toml        # Rust decoder tests
```

`pytest.ini` puts the repo root on the import path, so tests use `from pricing import ...`.

## Architecture

The app compares the cost of entering, holding and exiting a perpetual futures position on Phoenix
and Jupiter Perps (SOL, BTC, ETH). Data comes **only from Solana accounts** through an RPC server:
no venue APIs, wallet, keys or transactions. `PLAN.md` holds the current step, decisions and open
questions; read it first.

Total cost = entry and exit slippage + entry and exit fees + funding or borrow cost over the holding
period. Data flows one way:

- `phoenix_reader/` (Rust) downloads Phoenix accounts, decodes them with the MIT crate
  `phoenix-rise-accounts`, merges resting orders with spline quotes and prints JSON.
- `venues.py` runs the reader and converts its output to `Book` and `MarketState`.
- `snapshot.py` saves dated files in `data/`, so the app and tests work without the network.
- `jupiter.py` (standard library only) decodes Jupiter custody accounts into `JupiterMarket`.
- `rpc.py` is the one RPC call used by `oracle.py` and `jupiter.py`.
- `pricing.py` holds pure cost formulas.
- `app.py` is the UI only: costs come from the newest saved snapshot.
- `oracle.py` (standard library only) reads the live SOL/USD price from Pyth accounts. It is the one
  live read in the page; `tests/test_app.py` replaces it so tests need no network.

**Current state:** the page shows Phoenix round-trip cost (slippage and fees) and the live price.
Jupiter's reader and formulas exist but are not on the page. Phoenix funding cost and the venue
comparison do not exist yet.

## Conventions that span files

- `pricing.py` takes a book side as `(price, quantity)` pairs, best price first (`Book.pairs`).
- A book that cannot fill the whole order gives `None`, which the app must show as "cannot fill".
  Never report a partial fill's cost. Invalid input raises `ValueError`.
- A locked or crossed Phoenix book (`Book.is_crossed`) is not priced: overlapping spline quotes are
  repriced by an unpublished method.
- Spline quantity ignores trader risk limits, so depth is an upper bound. Say so wherever shown.
- Funding is a running total in USD per base unit; a cost needs two readings. `AGENTS.md` asks for
  annual decimals and time in years, so make any per-interval quantity explicit in its name.
- Jupiter Perps has no order book or funding rate: it charges fees (whole bps) plus an hourly
  borrow fee. `tests/fixtures/` holds real account bytes for its decoder; Jupiter's docs worked
  examples are the references for its formulas.
- Never make the page depend on Rust, cargo or the Solana CLI.
- Do not call venue APIs. Phoenix's terms restrict automated access to its services, and Jupiter's
  API license bars sharing its data.

## Review helpers outside `.claude/`

Claude Code does not load these automatically; read the file and follow it:

- `.agents/skills/check-the-numbers/SKILL.md`: whenever a calculation or displayed number changes.
- `.github/agents/critic.agent.md` (fresh session, edits nothing) and
  `.github/agents/examiner.agent.md` (demo practice).
