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
- 2026-12-01: Phoenix is read by `phoenix.py` (Python only). `phoenix_reader/` (Rust, MIT crate) is kept
  only as the independent check that produced `tests/fixtures/phoenix_accounts_*`.
- 2026-12-01: Phoenix base taker fee 0.035% (on-chain field, matches the docs fee page).
- 2026-12-01: Jupiter test passed outside the repo. Program `PERPHjGBqRHArX4DySjwM6UJHiR3sWAatqfdBS2qQJu`
  publishes its account layout (Anchor IDL) on-chain; SOL, BTC, ETH and USDC custody accounts decode
  in Python. Fee parameters match the examples in https://docs.jup.ag/user-docs/trade/perps/fees
  (base 6 bps, linear and additive price impact, jump-rate borrow curve; shorts use USDC custody).
  Decoded `debt` appears scaled by 1e9: inferred from a utilization match, not documented.
- 2026-12-01: **the app must run on any computer**, so running it needs only Python. Rust is optional
  (regenerating a test fixture).
- 2026-12-01: live SOL/USD at the top of the page, from Pyth price accounts (`oracle.py`).
- 2026-12-01: first page (Phoenix only, no funding) replaced the Black-Scholes starter.
- 2026-12-01: extra price impact uses the **current imbalance read from the chain** (confirmed):
  `priceImpactBuffer.openInterest` is 60 one-second buckets, index = unix second % 60, USD x 1e6.
  Current imbalance = sum of buckets whose second is less than 60 s old (0 if `lastUpdated` is).
  Take "now" from the Clock sysvar. Opening a long or closing a short adds; the reverse subtracts.
  Checked on 110 one-second reads: nothing changed outside the updated seconds, and flow equalled
  minus the change in short size in 7 of 7 cases. The julianfssen example ignores long/short and has
  no license: do not copy it.
- 2026-12-01: public RPC accepted 110 of 110 reads at one per second (12 KB each, median 0.13 s).
- 2026-12-01: refresh timing agreed: price and Jupiter every 1 s, Phoenix every 5 s (selected market).
- 2026-12-01: decoded debt = (debt - borrowLendInterestsAccured) / 1e9 (DEBT_POWER in the linked
  example code).
- 2026-12-01: Jupiter round trip: the open uses the current imbalance, a later close assumes none.
- 2026-12-01: the page discloses the borrow debt scale assumption; keep that note beside Jupiter
  borrow figures once they are shown.
- 2026-12-01: layout changed to a wide one-screen dashboard (sidebar controls, three columns, three small
  charts); checked by screenshot at 1920x1080, 1440x800 (no scrolling) and 1366x768 (2 px over).
- 2026-12-02: page redesigned (Jacob): answer banner, a card per venue, charts as tabs under the comparison. Fits 1440x900; at 1366x768 only the assumptions expander is below the fold.

## Next steps
1. Done: repo setup; order-book formulas; Phoenix reader and snapshot; Jupiter test; first page.
2. Done: Python Phoenix reader, live page (price + Jupiter 1 s, Phoenix 5 s), fallbacks, overlap range (B).
3. Done: `jupiter.py`, first Jupiter snapshot, fee, price impact and borrow formulas, tests.
4. Done: holding time, Phoenix funding projection, Jupiter borrow cost, comparison and break-even.
5. Done: funding projection checked against a real settlement; README filled in.
6. Done: critic review, deploy (https://perps-lab.streamlit.app/), screenshots. Overlap range still unverified against a real trade.

- 2026-12-01: live finding: SOL book overlapped in 38 of 40 reads, BTC 0 of 8, ETH 1 of 8. Reading again
  does not help (the overlap persists), so live SOL mostly shows the last usable reading or the snapshot.

- 2026-12-01: overlapping Phoenix books are priced as a range (option B): low = one-tick spread centred on
  the overlap, high = taker side pushed one tick beyond it. Snapshots keep an overlapping book after 5 reads.

- 2026-12-01: projection checked against the real 22:00 UTC settlement: predicted = realized for SOL, BTC, ETH
  (all in the baseline regime; a large-premium hour is untested).
- 2026-12-01: Phoenix funding = projection of the current hour from the on-chain accumulator (`funding.py`,
  a port of Phoenix's Rust projection), held constant over the holding time. Jupiter borrow rate held constant.

## Open questions
- Spline depth ignores risk limits (upper bound). Apply them, or show resting-only as a lower bound?
- Phoenix slide prices: method unpublished. The range assumes they stay within one tick of the overlap;
  unverified. A real trade or Phoenix's code could confirm it.
- Funding history needs repeated readings or transaction events. Confirm the sign. Docs say payments
  use the index price and 1/8 of the 8-hour rate.
- Publishing decoded on-chain data: not confirmed. 2026-12-07: the team decided not to ask (course assignment;
  repository to be made private afterwards).
- Jupiter: the on-chain IDL states no license. Only the per-position size limit is read; pool
  liquidity and global long/short caps are not checked.
- Done 2026-12-02 (Jacob): hand-worked order-book and funding examples in tests/test_phoenix_by_hand.py.
