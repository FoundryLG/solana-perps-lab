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
- 2026-12-01: Jupiter test passed outside the repo. Program `PERPHjGBqRHArX4DySjwM6UJHiR3sWAatqfdBS2qQJu`
  publishes its account layout (Anchor IDL) on-chain; SOL, BTC, ETH and USDC custody accounts decode
  in Python. Fee parameters match the examples in https://docs.jup.ag/user-docs/trade/perps/fees
  (base 6 bps, linear and additive price impact, jump-rate borrow curve; shorts use USDC custody).
  Decoded `debt` appears scaled by 1e9: inferred from a utilization match, not documented.
- 2026-12-01: **the app must run on any computer**, so running it needs only Python. Rust is only
  used to save new Phoenix snapshots, for now.
- 2026-12-01: live SOL/USD at the top of the page, from Pyth price accounts (`oracle.py`).
- 2026-12-01: first page (Phoenix only, no funding) replaced the Black-Scholes starter.

## Next steps
1. Done: repo setup; order-book formulas; Phoenix reader and snapshot; Jupiter test; first page.
2. Team reviews the page.
3. Jupiter reader in Python, dated snapshot, fee, price impact and borrow formulas, tests.
4. Funding cost, holding period, break-even hours, venue comparison.
5. Rewrite the Phoenix reader in Python so saving or refreshing data also runs anywhere.
6. README, critic review, deploy.

## Open questions
- Spline depth ignores risk limits (upper bound). Apply them, or show resting-only as a lower bound?
- Phoenix slide prices: method unpublished. Reading only uncrossed books favors calm moments.
- Funding history needs repeated readings or transaction events. Confirm the sign. Docs say payments
  use the index price and 1/8 of the 8-hour rate.
- Publishing decoded on-chain data: confirm with the instructor.
- Jupiter: confirm the `debt` scale; choose the recent-imbalance assumption for the additive fee;
  the on-chain IDL states no license.
- Hand-worked order-book example from a team member (test reference).
- Teammates' names and GitHub usernames.
