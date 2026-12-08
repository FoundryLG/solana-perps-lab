# AI log

Three records in one file: how you used AI, what the critic found, and your examiner practice. Add
rows as you go; the rubric (criterion 5) looks for this file.

## 1. AI use
One row per meaningful use, as the syllabus requires. It also shows which parts you need to be able
to explain at the demo.

| Date | Who | Tool and model | What we asked | What we kept or changed | How we checked it |
|---|---|---|---|---|---|
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Plan a Solana perps app, set up the repo from the template, build order-book cost functions and tests | Chose the Venue Cost Comparator and approved the plan; added order-book functions, `tests/test_orderbook.py` and notes in README, AGENTS and PLAN (team review pending) | pytest, 33 passed: second-method and identity checks; hand calculation pending |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Create `CLAUDE.md` for the repo | Added `CLAUDE.md`, which imports `AGENTS.md` (team review pending) | Ran the full, single-test and name-filter pytest commands |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Commit and push, then build the Pacifica and Phoenix data fetchers and first snapshots | Added `venues.py`, `snapshot.py`, `tests/test_venues.py` and Pacifica snapshots; held back Phoenix data over its terms (team review pending) | pytest, 54 passed: documented examples, round trip and data checks; funding sign and units read from official docs |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Find open routes to the data, then use only on-chain Solana data | Dropped venue APIs in the plan; tested a throwaway Phoenix decoder using the MIT Rise crate (not yet in the repo) | Live reads of SOL, BTC, ETH; funding total moved by the same 0.0009 USD per SOL hourly amount seen earlier; crossed SOL books left open |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Replace the venue API code with an on-chain Phoenix reader and save a snapshot | Deleted uncommitted Pacifica data; added `phoenix_reader/`, new `venues.py`, `snapshot.py`, tests, a Rust test job and updated notes (team review pending) | pytest, 53 passed; cargo test, 3 passed against the docs spline example; fee matches docs |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Commit and push, then test Jupiter on-chain | Committed locally (push blocked by missing GitHub `workflow` permission); decoded Jupiter custody accounts with a throwaway script, not yet in the repo | Parameters match Jupiter's fee docs; borrow rates close to an API reading taken during planning |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Build the first Streamlit page with a live SOL price, runnable on any computer | Added the page, `oracle.py`, fee and round-trip formulas and tests; removed the Black-Scholes starter (team review pending) | pytest, 72 passed: docs fee example, second-method cost check, page run without a browser; one live price read; page not yet checked by eye |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Confirm how to read Jupiter's current imbalance, and test one request per second | Adopted the 60-bucket rule and long/short signs; rejected a published example that ignores side (team review pending) | 110 live reads: window rule held in every change; flow matched short-size change 7 of 7 |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Step 2: Jupiter reader, snapshot, fee and borrow formulas | Added `jupiter.py`, `rpc.py`, Jupiter formulas, snapshot support, tests and notes (team review pending) | pytest, 101 passed: Jupiter's documented examples, second-decoder check on real account bytes, parameters against docs |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Disclose the borrow debt assumption on the page, then commit and push | Confirmed the closing assumption; added the page note and a test for it | pytest, 102 passed |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Step 3: Python Phoenix reader and live page with fallbacks | Added `phoenix.py`, `live.py`, retry gate, live page with Phoenix and Jupiter; removed the Rust subprocess path; kept the Rust program as a cross-check (team review pending) | pytest, 125 passed; Python reader equals Phoenix's Rust decoder on real account bytes; page run once against the real blockchain; overlap rate measured live |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Commit and push step 3, then price overlapping Phoenix books as a range (option B) | Added the range formulas, tick in books and snapshots, page range display and tests (team review pending) | pytest, 139 passed; range worked by hand on a small book; page run against live SOL |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Commit and push the overlap range, then add holding time, funding cost, Jupiter borrow cost and a comparison | Added `funding.py` (port of Phoenix's projection), funding snapshot, `HoldingCost`/break-even, page changes and tests (team review pending) | pytest, 162 passed; projection equals Phoenix's Rust calculator on real bytes and the docs formula by hand; projected funding 12 s before the 22:00 UTC settlement equalled what settled for SOL, BTC and ETH (baseline regime only) |
| 2026-12-01 | Luis G. | Claude Code, Claude Sonnet 5.5 | Commit and push the funding step, then redesign the page to fit one window | Rebuilt the layout as a wide dashboard (sidebar controls, three columns, three charts, expanders); updated page tests (team review pending) | pytest, 162 passed; screenshots at 1920x1080, 1440x800 and 1366x768 show no scrolling except 2 px at 1366x768 |
| 2026-12-02 | Jacob S. | Claude (claude.ai with Claude in Chrome), Claude Opus 5.5 | Make the page more professional and easier to approach | New layout in `app.py`: the answer in a banner at the top, one card per venue, short plain-English captions with details moved into tooltips and expanders, a glossary in the sidebar, charts as tabs beside the comparison, blue accent in `.streamlit/config.toml` (follows light or dark mode). The data reading and fallback functions were copied unchanged from the old `app.py` by a script; no formula changed | pytest, all tests pass, `tests/test_app.py` unchanged; screenshots at 1440x900 (light) and 1366x768 (dark); live and saved-snapshot modes checked by eye in the Codespace |
| 2026-12-02 | Jacob S. | Claude (claude.ai with Claude in Chrome), Claude Opus 5.5 | Confirm that the Phoenix calculations are correct | Added `tests/test_phoenix_by_hand.py` and `docs/phoenix-verification.md`: a 150 SOL round trip worked by hand on the saved book (11.93 USD), funding for SOL, BTC and ETH against Phoenix's published formula, and against the funding Phoenix actually settled between the two saved files | Expected values worked by hand from the files in `data/` and Phoenix's fee and funding docs (read 2026-12-02); breaking the book-walk and funding code on purpose made the new tests fail; all tests pass |
| 2026-12-02 | Jacob S. | Claude (claude.ai with Claude in Chrome), Claude Opus 5.5 | Add icons and a light/dark mode switch | Material icons on the inputs, venue headers, answer banner, tabs and expanders; a Dark mode toggle in the sidebar that saves the same choice as Streamlit's Settings menu in the browser and reloads the page (Streamlit has no command for this; the storage key is Streamlit 1.68's own). No formula changed | pytest, all tests pass; switched light to dark and back in a headless browser and checked the page color and the saved choice; screenshots checked |
| 2026-12-07 | Luke M. | Claude (Claude Code with Claude in Chrome), Claude Opus 5.5 | Read the course instructions and rubric, find what is missing, fill in the README, and run examiner practice | README: team line, status, inputs and outputs, limitations, AI use and team table, drafted by Claude from app.py, PLAN.md, the README's method section and docs/phoenix-verification.md, committed from Luke's account in his browser at his request (bd5dfba). Examiner practice: Claude followed .github/agents/examiner.agent.md and asked the questions; for answers 2-5 Luke used Claude's example answers as a template and rewrote them in his own words (disclosed in section 3) | Each README claim compared with app.py, PLAN.md and docs/phoenix-verification.md; the $11.93 figure checked in docs/phoenix-verification.md; tests workflow passed on bd5dfba (GitHub Actions run 12) |
| 2026-12-07 | Luis G. | Claude Code, Claude Sonnet 5.5 | Check the repo is ready, clean it up, run the critic in a separate agent and fix its findings | Removed template text, updated PLAN, pinned Streamlit 1.68; fixed the critic's findings (section 2) in app, formulas, tests and docs (team review pending) | pytest, 182 passed; see section 2 |
| 2026-12-07 | Luis G. | Claude Code, Claude Sonnet 5.5 | Add the app link and screenshots, fix cut-off cost ranges, rerun examiner practice and log it | README link, `docs/screenshots/`, wrapping CSS in `app.py`, examiner report in section 3, two stale descriptions corrected (team review pending) | pytest, 182 passed; deployed app loaded signed out; range display checked with a forced overlap |
| 2026-12-07 | Luis G. | Claude Code, Claude Sonnet 5.5 | Compare Jupiter borrow rates and open fee with Jupiter's website (a gap named in the second examiner run) | Recorded the comparison in README Method and Limitations | Luis read jup.ag/perps by hand (0.0014% long, 0.0006% short per hour; open fee 6.94 USD); Claude read the deployed app at 00:45 UTC 2026-12-08 (0.00141%, 0.00056%) |
| 2026-12-08 | Luke M. | Claude (Claude Code with Claude in Chrome), Claude Opus 5.5 | Add a break-even holding period chart as a new tab next to By size, Phoenix depth and By hours held | Luke chose the feature and where it goes; Claude wrote `breakeven_chart` in `app.py` (total cost for both venues against days held, a dashed line where the cheaper venue changes, and a sentence naming the cheaper venue), reusing `HoldingCost` and `verdicts_over_time` unchanged; no formula changed. Committed from Luke's account in his browser at his request (23320fd) | pytest, 182 passed; page loaded in a headless browser on the saved snapshot and the new tab checked by eye; crossovers checked with the existing formulas on the saved data (SOL long 250,000 USD: Jupiter cheaper until about 8.4 days, then Phoenix; 10,000 USD: no crossover, Phoenix cheaper both upfront and per hour) |

## 2. Critic review
Run the critic agent in a **new chat session**, before each milestone and before the demo. Log every
finding, including the ones you decide not to fix, and say why. Check each finding yourself: a
second agent's opinion is not proof.

| Date | Commit reviewed | Finding | Severity (high/med/low) | What we did | Test added |
|---|---|---|---|---|---|
| 2026-12-07 | d93abf3 | A funding fallback to saved data had no visible warning | high | Warning shown outside the expander with date; banner lists inputs that are not live | test_app.py: funding fallback |
| 2026-12-07 | d93abf3 | Break-even said the cheaper venue changes when it was too close to call before | high | Sentence now states the answer for each period of holding time | test_comparison.py: two verdict-over-time cases |
| 2026-12-07 | d93abf3 | Depth chart overstated bid depth between price levels | high | Bids drawn step-before, asks step-after | None (chart drawing) |
| 2026-12-07 | d93abf3 | A saved overlapping book would fail the tests | med | Test accepts an overlapping book that has a price step | test_venues.py updated |
| 2026-12-07 | d93abf3 | Borrow rate and some displayed results had no effective test | med | Added hand-worked borrow rates, unequal open/close fees, banner and break-even text | test_jupiter.py, test_app.py |
| 2026-12-07 | d93abf3 | Verdict did not say Phoenix cost may be understated | med | Said in the banner, assumptions and README | test_app.py: banner wording |
| 2026-12-07 | d93abf3 | README and verification doc claimed more than the repo shows | med | Narrowed the wording; settlement readings and second decoder are stated as not kept | Test renamed |
| 2026-12-07 | d93abf3 | Hours chart plotted a Phoenix midpoint and could miss a crossing | low | Draws both ends of the range; axis covers every change | None (chart drawing) |
| 2026-12-07 | d93abf3 | Saved snapshot combines readings hours apart | low | Funding time now shown and limitation documented; did not force one instant or one date | None |
| 2026-12-07 | d93abf3 | Cut-off downloads or malformed accounts could crash the page | low | Treated as a failed read | test_live.py |
| 2026-12-07 | d93abf3 | One closed Jupiter market removed live data for all three | low | Only that market is left out; a partial snapshot is not saved | test_jupiter.py |

**Team check, 2026-12-07 (Luis, on the deployed app, following steps suggested by Claude).** Luis reported that all three behaved as described:
- Depth chart (saved SOL): bid depth is small near the middle and grows as the price falls.
- Break-even (saved SOL, short, 1,000,000 USD): Jupiter Perps is cheaper until about 86 h, then Phoenix; at 100 h the winner has changed.
- Funding notice (saved snapshot): Phoenix shows a separate notice that SOL funding was read on 2026-12-01.

Not checked by hand: the warning when a live funding read fails (covered by `tests/test_app.py`) and the other findings.

## 3. Examiner practice
Before the demo, run the examiner agent with `RUBRIC.md` and paste its report here. Practice scores
do not determine grades.

- Date and commit reviewed: 2026-12-07, commit [bd5dfba](https://github.com/FoundryLG/solana-perps-lab/commit/bd5dfba). Run in Claude (Claude Opus 5.5) following `.github/agents/examiner.agent.md`, in the same session that edited the README, not a fresh one.
- Team members (3-5), GitHub usernames, and own-commit links: Luis G., FoundryLG, [680c7ef](https://github.com/FoundryLG/solana-perps-lab/commit/680c7ef); Jacob Shelton, jshelt03, [619f47f](https://github.com/FoundryLG/solana-perps-lab/commit/619f47f); Luke Martini, lukemartini15, [bd5dfba](https://github.com/FoundryLG/solana-perps-lab/commit/bd5dfba). Roster as Luke gave it; Luis's surname not supplied.
- Evidence inspected and evidence it could not see: read RUBRIC.md, README.md, PLAN.md, AI_LOG.md, app.py, docs/phoenix-verification.md, the commit history and the GitHub Actions results (tests passed on every commit, including bd5dfba). Not seen: a deployed Streamlit app (none yet), the app running, and local test output. Tests were not run by the examiner.
- Who answered: only Luke Martini; Luis and Jacob were not present. Luke answered question 1 unaided. For questions 2 to 5 he used example answers from Claude as a template, then rewrote them in his own words.

Questions and answer summaries:

1. *What question does the app answer, and why does venue choice matter?* Luke: shows which venue is cheaper for a perpetual futures position, counting fees, spread and funding, and gives a break-even point. Feedback: correct; name both venues (Phoenix, Jupiter Perps), the inputs (market, side, size, holding time), and that one is an order book and the other an oracle pool.
2. *How is the Phoenix cost to open and close a 10,000 USD SOL long computed, and in what units?* Luke (with AI help): quantity = size / mid; the buy walks the asks and the close walks back, each worse than mid; 0.035% taker fee (about 3.50 USD) on both trades; total in USD and basis points; "cannot fill" if depth runs out. Feedback: correct; define mid as halfway between best bid and ask, note slippage includes half the spread, and the close sells into the bids.
3. *How do you know the Phoenix number is right?* Luke (with AI help): Jacob worked a 150 SOL round trip by hand on the saved 2026-12-01 book, 11.93 USD, equal to the code, locked in by tests/test_phoenix_by_hand.py. Feedback: correct, confirmed in docs/phoenix-verification.md (11.928 USD, 10.85 bp, equal to 1e-9). It matches the code run on the saved snapshot, not a live reading. Also cite the comparison with Phoenix's Rust decoder and the real 22:00 UTC funding settlement.
4. *What happens when the SOL book overlaps?* Luke (with AI help): Phoenix's cost is shown as a range because Phoenix re-prices overlapping quotes by an unpublished method; a venue is called cheaper only if it wins against the other's best case, otherwise "Too close to call"; the one-tick assumption is unverified and listed as a limitation. Feedback: correct; be ready to say what the low and high ends assume.
5. *Name one team decision and why.* Luke (with AI help): read on-chain accounts instead of venue APIs, after holding back Phoenix API data over its terms of use; public data reflects the actual trading state and allowed checking the parser against Phoenix's open-source code on the same bytes; the cost is RPC rate limits, handled by falling back to the last good reading or the snapshot, which the page discloses. Feedback: correct and well reasoned.

| Criterion | Level | Maximum | Awarded | Evidence and next step |
|---|---|---|---|---|
| 1. Finance | 4 | 25 | 25.00 | A bounded question; method, units and signs documented in README Method; observed versus assumed now stated in Limitations. Next: keep the demo claims inside the stated scope (constant rates, no price moves). |
| 2. Verification | 4 | 25 | 25.00 | Independent benchmarks: documented examples, Phoenix's Rust code on real bytes, hand calculations on saved data, a real funding settlement; tolerances stated; tests pass in GitHub Actions. Next: a Jupiter check against a real trade, and note what the tests cannot establish (slide prices, large-premium funding). |
| 3. Working app | not assessed | 10 | not assessed | No deployed app to inspect and the examiner cannot run it; tests/test_app.py passes in CI. Next: deploy on Streamlit Community Cloud, add the link to the README, and keep screenshots as a backup. |
| 4. Data and privacy | 3 | 10 | 8.50 | Sources, dates, slots and terms documented per file; no keys or wallet. Gap: permission to publish decoded on-chain data is "not yet confirmed". Next: confirm with the instructor and record the answer. |
| 5. Agent supervision | 2 | 10 | 6.50 | AI use logged in detail with checks, but no critic review is recorded, and this examiner run was not in a fresh session. Next: run the critic in a new session, log each finding and the fix or reason. |
| 6. Group presentation and demo (practice) | 2 | 15 | 9.75 | One member answered; for answers 2-5 he used Claude's example answers as a template and rewrote them in his own words. Content was correct; unaided explanation was shown for question 1. Next: every member practices one question out loud without notes, including the overlap range and the Phoenix check. |

| Student | GitHub username | Own-account commit link | Criterion 7 (5 or 0) |
|---|---|---|---|
| Luis G. | FoundryLG | [680c7ef](https://github.com/FoundryLG/solana-perps-lab/commit/680c7ef) | 5 |
| Jacob Shelton | jshelt03 | [619f47f](https://github.com/FoundryLG/solana-perps-lab/commit/619f47f) | 5 |
| Luke Martini | lukemartini15 | [bd5dfba](https://github.com/FoundryLG/solana-perps-lab/commit/bd5dfba) | 5 |

Assessed team points: 74.75 of 85 available (criterion 3 not assessed, so no complete total out of 95). These are practice estimates; the instructor determines grades. This review does not prove numerical correctness, privacy compliance, or that every student understands the whole app.

### Second run, 2026-12-07, commit 2de6b29

- Run by a separate Claude agent (Claude Code) that started without the build conversation, following `.github/agents/examiner.agent.md`. The questions were asked, and feedback given, by the Claude Code session (Claude Sonnet 5.5) that had made the 2de6b29 changes.
- Roster: Luis G. (FoundryLG), Jacob Shelton (jshelt03), Luke Martini (lukemartini15).
- Evidence: the examiner read the repository, screenshots, commit history and GitHub Actions results. It did not run the tests or open the app. It was told by the other session that `pytest` gave 182 passed and that https://perps-lab.streamlit.app/ loaded signed out (checked before 2de6b29 was pushed).
- Who answered: only Luis. Jacob and Luke were not present. Questions 3, 4 and 2 are recorded below, in the order asked.

Question (Luis): *Switch to Short. Where does Jupiter's hourly borrow rate come from, which part rests on an assumption, and how much would it matter if it were wrong?*

- First answer: it comes from Jupiter's stored loan figure divided by 1 billion, a scale taken from example code linked in the docs; if wrong, the true fee would differ. Feedback: the assumption is correctly identified. Missing: utilization and the rate curve, the USDC pool for shorts, and the size of the effect.
- Follow-up, after reading that feedback: *why does higher utilization cost more, and what does the 1 billion change?* Answer: higher utilization is more expensive because fewer funds are available. Feedback: correct; what the 1 billion changes (the size of the debt, and so utilization) was not answered.

Question (assigned to Jacob, answered by Luis): *Short 1,000,000 USD of SOL on the saved snapshot. Which venue is cheaper at 24 hours, does that change if held longer, and why?*

- First answer: Jupiter is cheaper and stays cheaper as fees grow, mainly because of slippage and funding. Feedback: cheaper at 24 hours and the slippage reason are correct; it does not stay cheaper. Phoenix wins after about 86 hours because a Phoenix short receives funding while a Jupiter short pays the borrow fee.
- Second answer, after reading that feedback: Jupiter is ahead because of its set fee and no slippage, but Phoenix wins the longer it is held because it charges less per hour. Feedback: the logic is right; for this short, Phoenix does not charge per hour, it pays the holder.

Question (assigned to Jacob, answered by Luis): *How does the app get from 10,000 USD to Phoenix's open-and-close cost, and how do you know it is right?*

- First answer: it takes the percentage of fees and slippage from the amount; checked by redoing the percentages and comparing slippage with the reference price. Feedback: only the fee is a flat percentage; slippage comes from walking the order book, and the proof is the 150 SOL hand calculation (11.93 USD) and the comparison with Phoenix's decoder.
- Second answer, after reading that feedback: convert the mid price to SOL, find the average buy and sell prices and compare them with the mid. Feedback: the comparison with the mid is right; it is the 10,000 USD that is converted to SOL, at the mid, and the averages come from walking the book level by level. The proof was not addressed.
- Proof, after more feedback: a trade on Phoenix was worked by hand. Feedback: no trade was placed; a 150 SOL buy and sell was calculated on the saved order book, which checks the math, not that an order would fill at those prices.

| Criterion | Level | Maximum | Awarded | Evidence and next step |
|---|---|---|---|---|
| 1. Finance | 4 | 25 | 25.00 | Bounded question; units, signs, timing and assumptions stated. Next: keep "cheaper" tied to constant rates, today's book and upper-bound depth. |
| 2. Verification | 3 | 25 | 21.25 | Strong for Phoenix. Jupiter's borrow rate rests on an inferred debt scale that its test also uses. Next: compare SOL long and short borrow rates with Jupiter's website at the same moment and record them. |
| 3. Working app | 4 | 10 | 10.00 | Deployed, labelled, handles unfillable sizes and fallbacks; backup screenshots. Next: a team member checks the deployed app while live SOL quotes overlap. |
| 4. Data and privacy | 3 | 10 | 8.50 | Provenance documented. Permission to publish is not confirmed and the team has decided not to ask; a stricter grader could give 2. |
| 5. Agent supervision | 3 | 10 | 8.50 | Detailed log and 11 critic findings with fixes. Next: a team member checks the high and medium fixes and records how. |
| 6. Group presentation and demo | pending | 15 | pending | Only one member has practiced. Next: every member answers aloud, unaided. |

| Student | GitHub username | Own-account commit link | Criterion 7 |
|---|---|---|---|
| Luis G. | FoundryLG | [19a1a3d](https://github.com/FoundryLG/solana-perps-lab/commit/19a1a3d) | 5 |
| Jacob Shelton | jshelt03 | [b84a13e](https://github.com/FoundryLG/solana-perps-lab/commit/b84a13e) | 5 |
| Luke Martini | lukemartini15 | [bd5dfba](https://github.com/FoundryLG/solana-perps-lab/commit/bd5dfba) | 5 |

Assessed team points: 73.25 of 80 available; criterion 6 pending, so no total out of 95. These are practice estimates; the instructor determines grades. This review does not prove numerical correctness, privacy compliance, or that every student understands the whole app.

### Third run, 2026-12-07 (Jacob)

Run in Claude (Claude Opus 5.5) following .github/agents/examiner.agent.md, in the same session that built the Phoenix check, not a fresh one. Who answered: Jacob Shelton.

Question (Jacob): Take a 10,000 USD SOL long on Phoenix. How does the app get from 10,000 USD to the open-and-close cost, how do you know it is right, and what does that check not prove?

Answer: The app converts 10,000 USD to SOL at the mid, halfway between the best bid and ask (about 136 SOL at 73 USD). It walks the asks level by level to buy and the bids to sell, giving average prices. Slippage is each average's distance from the mid times quantity, covering half the spread plus price impact. A 0.035% taker fee is charged on each trade's dollar value, so it is paid twice. The total is shown in USD and bp, and the app says it cannot fill if depth runs out. Proof: the 150 SOL round trip worked by hand on the saved 2026-12-01 book (11.93 USD) equals the code and is locked in by tests/test_phoenix_by_hand.py, and the app's book matches Phoenix's open-source decoder on the same account data. Not proved: that a real order would fill at those prices, since spline depth ignores market makers' risk limits, and the check used a saved snapshot, not a live trade.

Feedback: Correct and complete on method, proof and limits. Small fix: the code matches to within 1e-9 USD, not exactly. Next: practice it aloud without notes before the demo.

Use the level conversion in `RUBRIC.md`. Mark evidence the examiner could not see "not assessed",
and report a complete total only when every criterion is assessed.
