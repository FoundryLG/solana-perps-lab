# PLAN.md

The team's working plan. Agents read and update this file, so a new session can pick up where
the last one stopped. Keep it short; replace old content instead of adding to it.

## Current goal
Venue Cost Comparator: For a given market, side, position size and holding period, which Solana perpetual futures venue (Pacifica, Phoenix or Jupiter Perps) costs least to enter, hold and exit?

## Decisions so far
- 2026-12-01: markets SOL, BTC, ETH; venues Pacifica, Phoenix, Jupiter Perps; read-only, no wallet or keys.
- 2026-12-01: total = entry and exit slippage + entry and exit taker fees + funding or borrow cost.
  Price held constant; exit uses the same book snapshot; an unfillable size shows "cannot fill".
- 2026-12-01: Drift/Velocity, maker orders, fee tiers and liquidation are out of version 1.
- 2026-12-01: Phoenix funding = fundingAmountPerUnit / markPrice (its fundingRate scale differs by market).

## Next steps
1. Done: repo setup; order-book cost formulas and tests.
2. `venues.py` and `snapshot.py`: Pacifica and Phoenix fetchers, first dated snapshots in `data/`.
3. Fees, funding, break-even hours and tests.
4. Streamlit page (replaces the Black-Scholes starter; remove its code and test then).
5. Jupiter, after confirming fee formulas.
6. README, critic review, deploy once data terms allow.

## Open questions
- Hand-worked order-book example from a team member (test reference).
- Official docs: Pacifica base taker fee; funding sign on both venues; Jupiter price impact and
  borrow units; whether Phoenix's book includes spline liquidity; data republishing terms.
- Until Jupiter price impact is confirmed, show its total as a lower bound, outside the "cheapest" pick.
- Teammates' names and GitHub usernames.
