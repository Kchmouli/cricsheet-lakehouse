# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-29 | P0 combined story discovery & lead framing

Merged `editorial-story-variety-20261229` (`5c50683`) into `main`, added match-level `multi_century` combined story discovery (`History.match_compare`, `1563433` three centuries in one women's ODI vs 5/626 earlier matches), elevated `>= 60%` share leads (`1561123` T Suri 74.3%), gated competition record headlines against bilateral tour noise (`1493258` David Warner rank 1/5,796 BBL losing scores), added format-qualified chase ranks (`1527255` Wolvaardt 3rd/4,522 women's T20I chases), and resolved verified full names in `big_stand`. Verified 76/76 editorial + private-archive tests (`CRICKET_RESEARCH_ROOT=data`, 0 skips), 402 offline tests (337 passed, 65 optional skips), matched two-day benchmark (`48.89 s`, 5/5 gender split, 4/3/2/1 level mix, 0 duplicates), and Edge review check (`0` JS errors, `Ideas (5)`, `To review (5)`). Next: P1 research caching, unusual statistical combinations, and the 3-series taxonomy.

## 2026-12-29 | Story variety and previews

Grouped batting and partnership narratives, removed duplicate opening copy, surfaced archive ranks and corrected count formatting. Focused offline tests passed. Private archive checks skipped. Next run a matched daily replay.

## 2026-12-29 | CricByNumbers research benchmark

Audited generators and rank suppression, added archive comparisons, follow-up evidence and configurable daily scoring, and verified the [five reference cases](RESEARCH_AUDIT.md). The matched shortlist took 62.42 s versus 44.95 s and had no repeated subjects. Tests had 337 passes and 59 optional skips. Edge checked both screen sizes. Next proposed work is profiling archive research and auditing edition coverage. No publication or approval actions.

## 2026-12-29 | Verified player names, generator guardrails & review desk

Added `player_names.py` + `test_player_names.py` (Wikidata CC0 `P2697`/`P2698` sync against `people.csv` with surname/initial validation; 1,406 verified local entries seeded in ignored `data/player-names.json`, 90 mismatches rejected) and wired verified full-name display with Cricsheet fallback across `daily.py`, `critical_draft.py`, `recap_draft.py`, `record_research.py`, and `preflight.py`. Added slide page-number and duplicate-image export guardrails in `series.py`/`preflight.py`, plain-English card/caption wording (`Result:` vs `Final:`, `matched or beat it`, no methodology notes on public cards), and a `Copy caption` button plus `editorial_rank.py` research views in `review.html`. Verified 383 offline tests (`324 passed, 59 skipped`, 0 failures), 10/10 per-platform `approval.check` replays across all 5 A2.2 drafts, and headless Edge verification of `data/social/review.html` (`0` JS errors, `Ideas (5)`, `To review (5)`). Next: owner review/manual posting and Jan 2–8 launch-week refresh.

## 2026-12-29 | End-to-end storytelling & workflow audit

Audited ingestion -> catalog -> ideas -> draft export -> preflight -> review desk and closed all discovered handoff gaps. Built `critical_draft.py` (A2.2 storytelling cards/threads + unbeaten chase Final stories) wired into `preflight.py` and `approval.py`, unified `on_demand.py` (`critical`, `spells`, `toss`, `knockout`, `form`), added `v0.7.1` descriptive insights (`toss_bias`, `knockout_split`, `form_cycle`) to daily Ideas, and added auto-advance to tomorrow in `review.py` once today's Ideas are remembered. Refreshed `README.md`, `ANALYTICS_AUDIT.md`, `OPERATIONS.md`, `STORYTELLING.md`, `LAUNCH.md`, `API.md`, and `COVERAGE.md` to match `v0.7.1` and the unified storytelling workflow. Verified 50/50 regression tests, doc link checks, `git diff --check`, exported and visually inspected 4 A2.2 storytelling drafts (Maxwell, Kapp, Wolvaardt, ILT20 Final; all `Check passed` and `Pending`), and rebuilt `data/social/review.html`. Next: launch-week A2.2 draft generation when the Jan 2/5/8 window opens, or `0.8.0` work.
