# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-29 | Phase 2 matchups, drought/comeback, A2.2 card polish & 2.4× speedup

Polished all four flagship A2.2 drafts (Wolvaardt, Tanish Suri, Three centuries, Agar & Sangha) with single-line non-breaking kickers, cricket all-out notation (`96 (28.1)`), Cricsheet `info.city` venues, stacked multi-line centurions, and `Tanish Suri` / `Hasini Perera` verified names (`1,471` local entries). Built Phase 2 editorial upgrades: `fixture_matchups()` over `duels` with 540-day active-player gate and exact same-games opposition baselines (surfacing Shreyanka Patil 4/29 in 24 balls vs Wolvaardt vs 222/1 in 123 balls against all other India bowlers); standalone `drought_comeback` discovery with archive-wide drought rankings and `Longest comparable droughts` curiosity lists (`Hasini Perera` 69-innings maiden fifty wait on `1513739`, rank 4/295, scoring 89 vs 76 for `late_surge`); and bit-identical performance optimizations (`win_model.fit_logistic`, `eligibility` LRU cache, indexed `flagship_insights` player query, bulk-loaded & pre-bucketed `History`) cutting `daily()` from `62.50s` to `26.32s` (`2.37×` faster). Verified 408 offline tests (`342 passed, 66 optional skips`), 70/70 targeted private-archive + editorial + model tests (`0` skips), `12/12` `approval.check` replays, and live Edge check on `data/social/review.html`. Next: owner approval/manual posting or Phase 3 (`player_matchup`/`drought_comeback` A2.2 export & Jan 2–8 catalog refresh).

## 2026-12-29 | Phase 1 editorial intelligence, curiosity & calibration

Built combined achievements (`multi_century` + 5-wicket haul on `1563433`, new `opposing_spells` on `1386123` Agar+Sangha 8 ov 20 runs = 1/502 BBL matches, enriched `bowling_pair` share/dismissals, `late_surge` rate jump & finishers, `chase_bundle`, `century_without_six`), automatic `Who ranked higher?` curiosity lists (`1527255` Wolvaardt vs Matthews 132 & Wyatt 124), plain-English rank phrasing, calibrated `editorial_rank.assess()` across all 8 dimensions, High/Medium/Low milestone tiering with double-club context (Sams 1 run from first BBL 1,000r/100w) and catalog lag warnings, grammar/dedup cleanup, and 59 more Wikidata CC0 names (`1,465` local total). Verified 77/77 private-archive + editorial tests (`0` skips), 403 offline tests (`337 passed, 66 optional skips`), and live Edge check on `data/social/review.html` (`0` JS errors, `Ideas (5)`, `To review (5)`). Next: Phase 2 (head-to-head fixture matchups, drought/comeback stories, and `History` pool caching).

## 2026-12-29 | P0 combined story discovery & lead framing

Merged `editorial-story-variety-20261229` (`5c50683`) into `main`, added match-level `multi_century` combined story discovery (`History.match_compare`, `1563433` three centuries in one women's ODI vs 5/626 earlier matches), elevated `>= 60%` share leads (`1561123` T Suri 74.3%), gated competition record headlines against bilateral tour noise (`1493258` David Warner rank 1/5,796 BBL losing scores), added format-qualified chase ranks (`1527255` Wolvaardt 3rd/4,522 women's T20I chases), and resolved verified full names in `big_stand`. Verified 76/76 editorial + private-archive tests (`CRICKET_RESEARCH_ROOT=data`, 0 skips), 402 offline tests (337 passed, 65 optional skips), matched two-day benchmark (`48.89 s`, 5/5 gender split, 4/3/2/1 level mix, 0 duplicates), and Edge review check (`0` JS errors, `Ideas (5)`, `To review (5)`). Next: P1 research caching, unusual statistical combinations, and the 3-series taxonomy.

## 2026-12-29 | Story variety and previews

Grouped batting and partnership narratives, removed duplicate opening copy, surfaced archive ranks and corrected count formatting. Focused offline tests passed. Private archive checks skipped. Next run a matched daily replay.

## 2026-12-29 | CricByNumbers research benchmark

Audited generators and rank suppression, added archive comparisons, follow-up evidence and configurable daily scoring, and verified the [five reference cases](RESEARCH_AUDIT.md). The matched shortlist took 62.42 s versus 44.95 s and had no repeated subjects. Tests had 337 passes and 59 optional skips. Edge checked both screen sizes. Next proposed work is profiling archive research and auditing edition coverage. No publication or approval actions.
