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

## 2. Critic review
Run the critic agent in a **new chat session**, before each milestone and before the demo. Log every
finding, including the ones you decide not to fix, and say why. Check each finding yourself: a
second agent's opinion is not proof.

| Date | Commit reviewed | Finding | Severity (high/med/low) | What we did | Test added |
|---|---|---|---|---|---|
| | | | | | |

## 3. Examiner practice
Before the demo, run the examiner agent with `RUBRIC.md` and paste its report here. Practice scores
do not determine grades.

- Date and commit reviewed:
- Team members (3-5), GitHub usernames, and own-commit links:
- Evidence inspected and evidence it could not see:

| Criterion | Level | Maximum | Awarded | Evidence and next step |
|---|---|---|---|---|
| 1. Finance | | 25 | | |
| 2. Verification | | 25 | | |
| 3. Working app | | 10 | | |
| 4. Data and privacy | | 10 | | |
| 5. Agent supervision | | 10 | | |
| 6. Group presentation and demo (practice) | | 15 | | |

| Student | GitHub username | Own-account commit link | Criterion 7 (5 or 0) |
|---|---|---|---|
| | | | |

Use the level conversion in `RUBRIC.md`. Mark evidence the examiner could not see "not assessed",
and report a complete total only when every criterion is assessed.
