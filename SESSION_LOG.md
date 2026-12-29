# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-29 | P2 descriptive analytics (rows 22, 24, 26, 27)

Added `descriptive_analytics.py` and `test_descriptive_analytics.py` covering Row 22 (batting order reconstruction with retired-hurt returns and opportunity vs performance), Row 24 (venue-matched toss advantage excluding uncontested/revised matches), Row 26 (verified stage-map knockout vs group comparison scoped strictly to knockout editions), and Row 27 (time-safe rolling `W`-innings form cycles vs prior self and peer baselines). Verified 4/4 unit tests and live catalog checks across IPL, IT20 women, and Test data. Next: commit P1.1–P2 locally on `main`.

## 2026-12-29 | P1.3 on-demand opponent filters & verified country labels

Extended `locations.py` (`on_demand locations`) with `--opponent` filtering, verified `country` / `by_country` splits (unsourced countries stay `"unknown"`), and scoped domestic/club eligibility (`--level club --competition --gender`). Added regression tests in `test_locations.py` (25 passed, 1 skipped across `test_locations`, `test_context`, `test_eligibility`, `test_career`) and validated live across men's Test, women's T20I, men's BBL, and women's WBBL samples. Next: commit P1.1–P1.3 or start P2 descriptive gaps.

## 2026-12-29 | P1.2 tactical bowling pressure & spell effectiveness

Added `bowling_spells.py` for delivery-exact spell replay (`legal_balls`, bowler-`charged_runs` excluding byes/legbyes, bowler-credited wickets only, discrete spell breaks/returns including mid-over injury replacements, entry/exit RRR and wickets in hand, and `compare_state_matched_spells` isolating shortened/DLS innings by default). Upgraded `critical_insights.detect_return_spells` to use charged runs and entry wickets in hand. Verified 5 new unit tests in `test_bowling_spells.py` (57/57 affected tests passed) and 15/15 live archive matches (DLS, interrupted, and standard; 287 spells). Next: commit P1.1 + P1.2 or start P1.3.

## 2026-12-29 | P1.1 held-out shortlist comparison & fixes

Compared Baseline vs Upgraded shortlists across four held-out fixture days (`2026-12-26` to `2026-12-29`, 20 picks each): weak/low-consequence picks fell from `7/20` to `0/20`, editorial warnings fell from `5` to `0`, and story mix balanced to `7 batting / 5 bowling / 8 team-match`. Fixed three edge cases surfaced on Dec 27–28: scoped `+14 final / title` to recent (`<= 30d`) or fixture/matchup-linked finals with `-20 older outside fixture` penalty (`insight_rank.py`), added shared-over team attribution and defending-bowler chase headlines (`flagship_insights.py`), and added regression tests (`58/58` passed). Next: P1.2 tactical bowling under pressure & spell effectiveness or commit.

## 2026-12-29 | P0.4 launch-slot recheck

Audited `data/social/launch-plan.json` (7 slots + 5 reserves) read-only with no advance copy generated. Confirmed Jan 3/6/9 (`launch-week/2027-01-{03,06,09}-1`) are blocked as multi-match international ODI aggregates, while the other 4 days and 5 reserves pass `approval.check` (0 blockers) but all 12 lack A2.2 `.a2-images` markers (`Older artwork`). Verified single-match/flagship fallbacks for Jan 3/6/9 (`1325551`, `1325549`, 2026 Zimbabwe ODI powerplay Repeat Pattern) and fixed singular-wicket wording in `flagship_insights.py`. Next: commit checkpoint or start P1.1/P1.2.
