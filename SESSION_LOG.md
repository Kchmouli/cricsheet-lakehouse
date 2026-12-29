# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-29 | Rolling peer comparisons

Form windows now compare batting runs per innings or bowling economy with other players from the selected career span before each window starts. The full-span summary remains available. Match start dates can overlap in multi-day cricket, so completion-time forecasting remains unverified. Passed 15 tests with one historical snapshot skip. Independent latest-window counts matched for JE Root (19,836 peer innings) and JM Anderson (14,909).

## 2026-12-29 | Analytics correctness review

Verified standard limited-overs quotas and targets by default in toss analysis (IPL 1,185 decisive matches, previously 1,195). Separated placement games from title knockouts and aligned case handling. Labelled the full-span peer benchmark including the player. Ten suites passed with 98 successes and 3 historical-data skips. Next decision is whether historical comparisons need per-window peer benchmarks.

## 2026-12-29 | P2 descriptive analytics (rows 22, 24, 26, 27)

Added `descriptive_analytics.py` and `test_descriptive_analytics.py` covering Row 22 (batting order reconstruction with retired-hurt returns and opportunity vs performance), Row 24 (venue-matched toss advantage excluding uncontested/revised matches), Row 26 (verified stage-map knockout vs group comparison scoped strictly to knockout editions), and Row 27 (time-safe rolling `W`-innings form cycles vs prior self and peer baselines). Verified 4/4 unit tests and live catalog checks across IPL, IT20 women, and Test data. Next: commit P1.1–P2 locally on `main`.

## 2026-12-29 | P1.3 on-demand opponent filters & verified country labels

Extended `locations.py` (`on_demand locations`) with `--opponent` filtering, verified `country` / `by_country` splits (unsourced countries stay `"unknown"`), and scoped domestic/club eligibility (`--level club --competition --gender`). Added regression tests in `test_locations.py` (25 passed, 1 skipped across `test_locations`, `test_context`, `test_eligibility`, `test_career`) and validated live across men's Test, women's T20I, men's BBL, and women's WBBL samples. Next: commit P1.1–P1.3 or start P2 descriptive gaps.

## 2026-12-29 | P1.2 tactical bowling pressure & spell effectiveness

Added `bowling_spells.py` for delivery-exact spell replay (`legal_balls`, bowler-`charged_runs` excluding byes/legbyes, bowler-credited wickets only, discrete spell breaks/returns including mid-over injury replacements, entry/exit RRR and wickets in hand, and `compare_state_matched_spells` isolating shortened/DLS innings by default). Upgraded `critical_insights.detect_return_spells` to use charged runs and entry wickets in hand. Verified 5 new unit tests in `test_bowling_spells.py` (57/57 affected tests passed) and 15/15 live archive matches (DLS, interrupted, and standard; 287 spells). Next: commit P1.1 + P1.2 or start P1.3.
