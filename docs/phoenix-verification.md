# Are the Phoenix numbers right?

Checked by Jacob Shelton, 2026-12-02, against commit 5e47913 and the saved 2026-12-01 snapshot.
Run the checks with `pytest tests/test_phoenix.py tests/test_funding.py tests/test_phoenix_by_hand.py`.

## Short answer

Yes, for what the app claims. The Phoenix numbers in the table below were compared with a source that does
not share the app's code: Phoenix's own MIT-licensed Rust code, Phoenix's published documentation,
hand calculations from the saved data, and funding that Phoenix actually paid out. All agree. What
is **not** verified is listed at the end; those items are assumptions the page already discloses.

Like Jupiter, Phoenix is open to inspection: its program's accounts are public on Solana, and Phoenix
publishes the Rust code that reads them (github.com/Ellipsis-Labs/rise-public, MIT license). That code
is the independent reference for the decoder and the funding projection.

## Each Phoenix number on the page

| Number on the page | How the app gets it | Independent check | Result | Test |
|---|---|---|---|---|
| Order book (prices, sizes) | `phoenix.py` decodes the market and spline accounts | Phoenix's own Rust decoder on the same account bytes | Identical for SOL, BTC, ETH | `test_phoenix.py` |
| Spline quotes | `phoenix.py` expands each spline region per tick | The worked example in Phoenix's spline docs | Matches (bids 99, 98; asks 101, 102; 5 lots each) | `test_phoenix.py` |
| Taker fee 0.035% | Read from the market account | Phoenix fee docs: 3.5 bps taker; 10,000 USDC pays 3.50 | Matches | `test_costs.py`, `test_venues.py`, `test_phoenix_by_hand.py` |
| Open-and-close cost | Walk the book both ways, add both fees (`pricing.py`) | 150 SOL worked by hand on the saved book: 11.928233855 USD (10.85 bp) | Matches to 1e-9 USD | `test_phoenix_by_hand.py` |
| Funding per hour | Port of Phoenix's Rust projection (`funding.py`) | (a) Phoenix's Rust calculator on real bytes; (b) the published formula F = P + clamp(I - P, -R, R), worked by hand for SOL, BTC, ETH | (a) same to 1e-9; (b) within one lot, as expected from Phoenix's whole-lot rounding | `test_funding.py`, `test_phoenix_by_hand.py` |
| Funding vs. reality | Projection held constant | The projection for 22:00 UTC against the average funding settled at 19:00, 20:00 and 21:00 on 2026-12-01 (different hours, from the two saved files); a 22:00 same-hour check is described in the README, its readings not saved | Within one lot for all three markets | `test_phoenix_by_hand.py` |
| Funding sign | Positive means longs pay | Phoenix docs: mark above index, longs pay shorts | Matches; a short receives | `test_funding.py`, `test_app.py` |

The hand-worked funding numbers for the saved snapshot (21:44 UTC):

| Market | Premium P (8 h) | F after the band | Formula, USD per unit per hour | App |
|---|---|---|---|---|
| SOL | -0.0316% | 0.01% | 0.000915 | 0.0009 |
| BTC | +0.0005% | 0.01% | 0.7543 | 0.75 |
| ETH | -0.0328% | 0.01% | 0.02099 | 0.021 |

All three were inside the band, so F equals the interest rate (0.01% per 8 hours).

## What is still not verified

1. **Funding in a volatile hour.** On 2026-12-01 all three markets were at the baseline rate. The band
   logic for large premiums is checked only against Phoenix's Rust code and made-up numbers, never
   against a real settlement. To close this: save a funding snapshot during a big move and compare
   with the next settlement.
2. **Depth is an upper bound.** Spline sizes ignore each provider's risk limits, so the app may show
   more liquidity than can really be traded. This makes Phoenix's slippage, and so its total cost,
   a **lower bound**: the comparison leans toward Phoenix for large sizes.
3. **Overlapping quotes.** Phoenix does not publish how it resolves overlapping spline quotes. The app
   shows a range; the true cost is assumed to fall inside it.
4. **Index price.** Phoenix pays funding on the index price; the app uses the middle of the best bid and
   ask. The difference is a fraction of a basis point of a tiny hourly amount.
5. **Not modeled.** Referral discounts, Flight builder fees and network fees (Phoenix fee docs).

## A check a teammate can do by eye

Open Phoenix's trading page for SOL at the same moment the app shows a live SOL book, and compare the
best bid, best ask and hourly funding rate. Do this by hand in a browser only: the team decided not to
use Phoenix's API or automate its website (see `PLAN.md`).
