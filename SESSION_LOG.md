# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-30 | Independent validation

[Replayed 30 dates and ten holdouts](INDEPENDENT_VALIDATION.md) against the prior release. Reconciled 23,660 games and 400 selected cores. Fixed cutoff isolation, dismissal, rotation, venue cache and scoring defects. Verified 367 passing tests, 59 optional skips and two blind decks. Coverage ends 21 December. Await blind ratings and retain the milestone hold.

## 2026-12-30 | Connected research and 30-date trial

Rebuilt the local review, linked match and season evidence, separated model and selection diagnostics, and [reviewed 150 recommendations](RESEARCH_AUDIT.md#findings-across-the-30-dates). Found 64 leads. No date had five. Verified 358 passing tests, 59 optional skips, source totals and desktop/mobile checks. Refresh passed with no changes through 21 December. Hold current milestones. Next compare lead choices and repeat exposure across consecutive days.

## 2026-12-30 | Phase 3 matchup/drought A2.2 exporters, 3-series taxonomy & freshness check

Added `compose_matchup`/`export_matchup` (`on_demand matchup`) and `drought_comeback` A2.2 export in `critical_draft.py` with full replay checks in `preflight.py` and `approval.py`; exported and visually inspected `a2-story-patil-wolvaardt-matchup` (2 slides) and `a2-story-perera-drought-1513739` (3 slides). Wired the 3-series taxonomy (`Did You Know?` / `Behind the Numbers` / `Beyond the Scorecard`, 40%/40%/20% target) into `editorial_rank.py`, `daily.py`, and `review.py` with badges, filter views, and a live picks mix summary. Confirmed Dec 29 09:33 IST `added-2` landing ended at `2026-12-21` (`23,661` matches, healthy) while `cricsheet.org` timed out over IPv4/IPv6 at 00:22 IST Dec 30. Verified `57/57` targeted private-archive + editorial + draft tests (`0` skips), full offline suite, `16/16` `approval.check` replays across all 8 A2.2 drafts, and headless Edge check on `data/social/review.html`. Next: manual owner review/posting and retry live Cricsheet refresh when reachable.

## 2026-12-29 | Phase 2 matchups, drought/comeback, A2.2 card polish & 2.4× speedup

Polished all four flagship A2.2 drafts (Wolvaardt, Tanish Suri, Three centuries, Agar & Sangha) with single-line non-breaking kickers, cricket all-out notation (`96 (28.1)`), Cricsheet `info.city` venues, stacked multi-line centurions, and `Tanish Suri` / `Hasini Perera` verified names (`1,471` local entries). Built Phase 2 editorial upgrades: `fixture_matchups()` over `duels` with 540-day active-player gate and exact same-games opposition baselines (surfacing Shreyanka Patil 4/29 in 24 balls vs Wolvaardt vs 222/1 in 123 balls against all other India bowlers); standalone `drought_comeback` discovery with archive-wide drought rankings and `Longest comparable droughts` curiosity lists (`Hasini Perera` 69-innings maiden fifty wait on `1513739`, rank 4/295, scoring 89 vs 76 for `late_surge`); and bit-identical performance optimizations (`win_model.fit_logistic`, `eligibility` LRU cache, indexed `flagship_insights` player query, bulk-loaded & pre-bucketed `History`) cutting `daily()` from `62.50s` to `26.32s` (`2.37×` faster). Verified 408 offline tests (`342 passed, 66 optional skips`), 70/70 targeted private-archive + editorial + model tests (`0` skips), `12/12` `approval.check` replays, and live Edge check on `data/social/review.html`. Next: owner approval/manual posting or Phase 3 (`player_matchup`/`drought_comeback` A2.2 export & Jan 2–8 catalog refresh).

## 2026-12-29 | Phase 1 editorial intelligence, curiosity & calibration

Built combined achievements (`multi_century` + 5-wicket haul on `1563433`, new `opposing_spells` on `1386123` Agar+Sangha 8 ov 20 runs = 1/502 BBL matches, enriched `bowling_pair` share/dismissals, `late_surge` rate jump & finishers, `chase_bundle`, `century_without_six`), automatic `Who ranked higher?` curiosity lists (`1527255` Wolvaardt vs Matthews 132 & Wyatt 124), plain-English rank phrasing, calibrated `editorial_rank.assess()` across all 8 dimensions, High/Medium/Low milestone tiering with double-club context (Sams 1 run from first BBL 1,000r/100w) and catalog lag warnings, grammar/dedup cleanup, and 59 more Wikidata CC0 names (`1,465` local total). Verified 77/77 private-archive + editorial tests (`0` skips), 403 offline tests (`337 passed, 66 optional skips`), and live Edge check on `data/social/review.html` (`0` JS errors, `Ideas (5)`, `To review (5)`). Next: Phase 2 (head-to-head fixture matchups, drought/comeback stories, and `History` pool caching).
