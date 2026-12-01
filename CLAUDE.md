# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

The project rules shared by every coding agent are in `AGENTS.md`, imported here. Edit rules there
rather than repeating them in this file.

@AGENTS.md

## Commands

Dependencies live in `.venv` (git-ignored). CI runs `pytest -q` on Python 3.12 on every push and
pull request, so avoid syntax or library features newer than 3.12. There is no build or lint step.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # first time only
.venv/bin/pytest -q                                                  # all tests
.venv/bin/pytest tests/test_orderbook.py                             # one file
.venv/bin/pytest "tests/test_orderbook.py::test_rejects_bad_quantity" # one test
.venv/bin/pytest -k round_trip                                       # tests matching a name
.venv/bin/streamlit run app.py                                       # app at http://localhost:8501
```

`pytest.ini` puts the repo root on the import path, so tests use `from pricing import ...`.

## Architecture

The app compares the cost of entering, holding and exiting a perpetual futures position on Pacifica,
Phoenix and Jupiter Perps (SOL, BTC, ETH). It only reads public data: no wallet, keys, orders or
on-chain program. `PLAN.md` holds the current step, decisions and open questions; read it first.

Total cost = entry and exit slippage + entry and exit fees + funding or borrow cost over the holding
period. Data flows one way:

- `venues.py` fetches each venue and normalizes it to one shape (book, hourly rates, fees).
- `snapshot.py` saves dated files in `data/`, so the app and tests work without live APIs.
- `pricing.py` holds pure cost formulas.
- `app.py` is the UI only, with a choice of saved snapshot or live data.

**Current state:** `pricing.py` has the order-book functions. `venues.py` and `snapshot.py` do not
exist yet, and `app.py` is still the template's Black-Scholes starter. The `bs_*` functions and
`tests/test_pricing.py` stay until the new page replaces that starter.

## Conventions that span files

- A book side is a list of `(price, quantity)` pairs, best price first, with quantity in base units.
- A book that cannot fill the whole order gives `None`, which the app must show as "cannot fill".
  Never report a partial fill's cost. Invalid input raises `ValueError`.
- Venues publish funding and borrow rates per hour, in differing units (fraction or percent).
  Convert at the `venues.py` boundary and state the unit in the docstring. `AGENTS.md` asks for
  annual decimals and time in years, so make any hourly quantity explicit in its name.
- Jupiter Perps has no order book or funding rate: it charges fees plus an hourly borrow fee. Until
  its price impact formula is confirmed from official docs, show its total as a lower bound and
  leave it out of the "cheapest venue" pick.
- Phoenix funding is `fundingAmountPerUnit / markPrice`. Do not use its `fundingRate` field, whose
  scale differs by market.

## Review helpers outside `.claude/`

Claude Code does not load these automatically; read the file and follow it:

- `.agents/skills/check-the-numbers/SKILL.md`: whenever a calculation or displayed number changes.
- `.github/agents/critic.agent.md` (fresh session, edits nothing) and
  `.github/agents/examiner.agent.md` (demo practice).
