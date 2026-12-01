# PLAN.md

The team's working plan. Agents read and update this file, so a new session can pick up where
the last one stopped. Keep it short; replace old content instead of adding to it.

## Current goal
Venue Cost Comparator: For a given market, side, position size and holding period, which Solana perpetual futures venue (Phoenix or Jupiter Perps) costs least to enter, hold and exit?

## Decisions so far
- 2026-12-01: markets SOL, BTC, ETH; read-only, no wallet or keys.
- 2026-12-01: total = entry and exit slippage + entry and exit taker fees + funding or borrow cost.
  Price held constant; exit uses the same book snapshot; an unfillable size shows "cannot fill".
- 2026-12-01: maker orders, fee tiers and liquidation are out of version 1.
- 2026-12-01: **data comes only from Solana accounts** (public RPC), no venue APIs. Venues: Phoenix,
  then Jupiter Perps. Pacifica is dropped (no readable on-chain book found); Drift/Velocity is out.
- 2026-12-01: `phoenix_reader/` (Rust, `phoenix-rise-accounts` 0.14.0, MIT) decodes accounts; Python
  runs it and saves dated CSVs. The app will read saved snapshots.
- 2026-12-01: crossed or locked books are not priced; `snapshot.py` reads again (SOL needed 6 reads).
- 2026-12-01: Phoenix base taker fee 0.035% (on-chain field, matches the docs fee page).

## Next steps
1. Done: repo setup; order-book cost formulas and tests.
2. Done: on-chain Phoenix reader, first snapshot.
3. Test Jupiter Perps accounts on-chain (a second venue is needed for any comparison).
4. Fees, funding cost, break-even hours and tests.
5. Streamlit page (replaces the Black-Scholes starter; remove its code and test then).
6. README, critic review, deploy.

## Open questions
- Spline depth ignores risk limits (upper bound). Apply them, or show resting-only as a lower bound?
- Phoenix slide prices: method unpublished. Reading only uncrossed books favors calm moments.
- Funding history needs repeated readings or transaction events. Confirm the sign. Docs say payments
  use the index price and 1/8 of the 8-hour rate.
- Publishing decoded on-chain data: confirm with the instructor.
- Jupiter: a decoder we are licensed to use, price impact formula, borrow units.
- Hand-worked order-book example from a team member (test reference).
- Teammates' names and GitHub usernames.
