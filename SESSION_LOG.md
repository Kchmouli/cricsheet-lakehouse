# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-30 | Competition scope policy & data-completeness guardrails

Added `cricsheet_lakehouse/competition_policy.json`, `competition_policy.py`, `coverage_profile.py`, and `coverage_guardrails.py`, wired into `insight_rank.py`, `daily.py`, `review.py`, `strategic_mart.py`, `strategic_editorial.py`, `strategic_projects.py`, `on_demand.py`, and `api.py`. Enforces three explicit tiers (`always_on_league`: all 57 Cricsheet club leagues; `always_on_icc_tournament`: Men's & Women's T20/ODI World Cups + WTC; `on_demand_bilateral`: off by default unless explicitly allowlisted by series, team pair, or date window), tags all 2,553 season slices + 1,424 competition rollups (`complete` / `partial_historical` / `in_progress_incomplete`), suppresses unsafe streaks/milestones on incomplete slices while preserving valid single-match & tactical insights, re-scopes partial-slice superlatives to `"in recorded Cricsheet matches"`, and attaches standardized `coverage` provenance everywhere. Verified `79/79` targeted + live-catalog tests (`0` skips), `448` full offline tests (`379 passed, 69 optional skips, 0 failures`), and exported live `data/strategic/datasets/coverage_profiles.{json,csv}` in `19s`. Frozen blind-benchmark replays (`replay_day`) remain untouched. Next: commit and push if approved.

## 2026-12-30 | Strategic cricket analytics & hypothesis research engine

Implemented Phases 1–15 ([STRATEGIC_ANALYTICS_AUDIT.md](STRATEGIC_ANALYTICS_AUDIT.md), `strategic_mart.py`, `strategic_analytics.py`, `strategic_hypotheses.py`, `strategic_editorial.py`, `strategic_dashboard.py`, `strategic_projects.py`, plus `/v1/strategic/*` API routes and `on_demand strategic` CLI) while keeping `analytics.sqlite` Schema 9, blind benchmark decks, holdouts, and owner approval gates untouched. Built incremental `data/strategic/research_mart.sqlite` across `2,000` matches (IPL `1,242`, BBL `670`, WPL `88`) with all 15 logical Gold datasets (CSV + JSON), 13-section offline `data/strategic/dashboard.html`, 3-series `data/strategic/editorial_briefs.json`, and all 5 flagship IPL research reports & SVG charts (`project_1..5`). Full offline test suite passed (`442` tests: `374 passed, 68 optional skips, 0 failures`), live-archive strategic + Explorer checks passed (`16/16`, `0` skips), incremental mart refresh ran in `0.21s` (`136.23s` full 3-comp pipeline, `441 MB` peak RAM), and headless Edge passed desktop/mobile checks across all 13 dashboard sections (`0` errors). Blocked source fields (pace/spin style, club home/away, league points deductions) explicitly documented. Next: owner review of strategic reports/dashboard and decision to commit/push.

## 2026-12-30 | Editorial variety and match context

[Replayed 30 benchmark dates](INDEPENDENT_VALIDATION.md#editorial-follow-up) with one selection per story type. Verified 150 factual cores, 378 passing tests, 59 optional skips and the new blind follow-up in desktop and mobile Edge. Matched both private exports to their decks. Scoring weights and the holdout stayed unchanged. Next investigate obvious stories and the nine dates without a head-to-head pick.

## 2026-12-30 | Independent validation

[Replayed 30 dates and ten holdouts](INDEPENDENT_VALIDATION.md) against the prior release. Reconciled 23,660 games and 400 selected cores. Fixed cutoff isolation, dismissal, rotation, venue cache and scoring defects. Verified 367 passing tests, 59 optional skips and two blind decks. Coverage ends 21 December. Await blind ratings and retain the milestone hold.

## 2026-12-30 | Connected research and 30-date trial

Rebuilt the local review, linked match and season evidence, separated model and selection diagnostics, and [reviewed 150 recommendations](RESEARCH_AUDIT.md#findings-across-the-30-dates). Found 64 leads. No date had five. Verified 358 passing tests, 59 optional skips, source totals and desktop/mobile checks. Refresh passed with no changes through 21 December. Hold current milestones. Next compare lead choices and repeat exposure across consecutive days.
