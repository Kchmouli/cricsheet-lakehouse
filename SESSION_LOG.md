# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-31 | WPL 2027 pre-tournament A2.2 card decks (Batch 1 & Batch 2)

Added `cricsheet_lakehouse/wpl_cards.py`, reusable A2.2 visual primitives (`title_strip`, `split_bar`, 4-point `sparkline`, `versus_split`, `diverging_phases`) in `brand.py`, and `"wpl_draft"` replay verification in `preflight.py`. Rendered all 10 pre-tournament WPL 2027 decks (`31` portrait PNG cards: Intro, 4-Season Evolution, Kotambi vs Wankhede Venues, Match 1 RCB vs MI Preview, What Makes a WPL Champion, and all 5 Franchise Blueprints) under `data/social/a2-wpl2027-v2-*` and rebuilt `data/social/review.html`. Verified `20/20` `approval check` runs (`blockers: []`, `warnings: []`, `decision: "pending"`), `test_brand` (`5/5`), `test_approval` (`12/12`), and live `test_wpl_research` (`3/3`, `0` skips). Next: owner review in `data/social/review.html` and pre-launch refresh before Jan 14.

## 2026-12-30 | WPL 2027 end-to-end research & tournament coverage sprint

Implemented `cricsheet_lakehouse/wpl_research.py`, `cricsheet_lakehouse/wpl_operations.py`, `run-wpl-daily.ps1`, `tests/test_wpl_research.py`, and `on_demand wpl` covering Phases 1–7 for WPL 2027 (Jan 14 – Feb 7, 2027). Independently reconciled all 88 WPL 2023–2026 matches (`176` innings, `27,366` runs, `1,077` wickets, `19,988` legal balls, `4/4` editions + Orange/Purple Caps) and built incremental `data/wpl-2027/wpl.sqlite`, Reports `00`–`06` (including 5 franchise profiles), 5 SVG charts, 9 CSV/JSON datasets, all 22 match packets (20 populated + 2 playoff templates), 20-piece pre-tournament editorial library (`human_approval_required: true`), 6 non-fabricating milestone workflows (`awaiting_data`), `league_desk.py` tournament desk sync (`20` WPL 2027 fixtures), and offline hub `data/wpl-2027/index.html`. Verified `3/3` live-archive WPL tests (`0` skips, `25.3s`) and `469` full offline tests (`399 passed, 70 optional skips, 0 failures`, `67.0s`). Preserved IPL/BBL, Schema 9, blind benchmarks, holdouts, and owner approval gates. Next: owner review of `data/wpl-2027/index.html` and commit/push decision.

## 2026-12-30 | Multi-league coverage

[Integrated both Super Smash competitions](LEAGUE_DESK.md#multi-league-update), transactional imports, 48 selected player figures and standings with bonus points and head-to-head rules. Verified 75 passing tests, two optional skips and separate historical views. Twenty-one results await Cricsheet. Compare the official women's table when updated.

## 2026-12-30 | Tournament desk

[Added tournament views and provisional player figures](LEAGUE_DESK.md). Verified eight archived and nine supplemental BBL cards, retained earlier replay coverage and checked standings expiry. Targeted checks passed 61 with two optional skips. Next compare provisional figures to new Cricsheet releases.

## 2026-12-30 | Competition scope policy & data-completeness guardrails

Added `cricsheet_lakehouse/competition_policy.json`, `competition_policy.py`, `coverage_profile.py`, and `coverage_guardrails.py`, wired into `insight_rank.py`, `daily.py`, `review.py`, `strategic_mart.py`, `strategic_editorial.py`, `strategic_projects.py`, `on_demand.py`, and `api.py`. Enforces three explicit tiers (`always_on_league`: all 57 Cricsheet club leagues; `always_on_icc_tournament`: Men's & Women's T20/ODI World Cups + WTC; `on_demand_bilateral`: off by default unless explicitly allowlisted by series, team pair, or date window), tags all 2,553 season slices + 1,424 competition rollups (`complete` / `partial_historical` / `in_progress_incomplete`), suppresses unsafe streaks/milestones on incomplete slices while preserving valid single-match & tactical insights, re-scopes partial-slice superlatives to `"in recorded Cricsheet matches"`, and attaches standardized `coverage` provenance everywhere. Verified `79/79` targeted + live-catalog tests (`0` skips), `448` full offline tests (`379 passed, 69 optional skips, 0 failures`), and exported live `data/strategic/datasets/coverage_profiles.{json,csv}` in `19s`. Frozen blind-benchmark replays (`replay_day`) remain untouched. Next: commit and push if approved.
