# Project status

**29 December P0.4 launch-slot recheck.** Audited all 7 slots and 5 reserves in `data/social/launch-plan.json` (read-only; no advance copy generated ahead of the Jan 2/5/8 editorial window). Confirmed Jan 3, 6, and 9 (`launch-week/2027-01-{03,06,09}-1`) remain blocked because they are multi-match international men's ODI totals (`22 fixtures`, `aggregate_restriction`). All 4 surviving days (`Jan 4, 5, 7, 8`) and all 5 reserves pass `approval.check` with 0 blockers (`Jan 8` and 3 reserves carry `"Review team wording"` warnings), but **0 of 12** folders have A2.2 `.a2-images` markers—so all current launch-plan exports sit in `Older artwork` until regenerated with A2.2. Verified single-match & flagship fallbacks for the Jan 3/6/9 India vs Zimbabwe ODI slots: `1325551` (2022-08-22 Gill `130` / Raza `115` / Evans `+45.2` impact), `1325549` (2022-08-18 Chahar `+67.0` impact + `192*` 10-wicket chase), and live 2026 top-tier ODI Repeat Pattern `Zimbabwe keep losing wickets in overs 1-10` (plus `1443100` MJ Owen `+50.6` for Jan 5 BBL and `1493248` SB Harper `110` for Jan 7 BBL). Next: commit this checkpoint or proceed to P1.1/P1.2 (or regenerate A2.2 drafts when the editorial window opens / `--away-date` is provided).

**29 December Step 4 review-desk plumbing, editorial fixes & P0.3 handoff.** Refined the flagship/critical insight generator (`flagship_insights.py`, `critical_insights.py`, `insight_rank.py`, `daily.py`) after live editorial review: unified Top-tier international baselines across `win_model.py` and `state_par_window`, restricted chase-pressure history to Innings 2 chases with `>= 100` balls, ordered turning-point threads chronologically (powerplay -> middle recovery -> turning point -> player impact -> scope), added exact RAE/bowling/final-batter headlines and Throwback badges, split long sentences, and filtered low-consequence `rebuild` picks when flagship analytics qualify. Added `tier` support to `win_model.backtest()` and ran a strictly held-out 2026 calibration check (Innings 2 T20 chase Brier `0.114–0.123`; ODI `0.155–0.168`; `xRuns` RMSE beat naive run-rate across all 5 scopes; Innings 1 stays cautious at `0.214–0.249`). Updated `Open Review.cmd` to run `--check` and auto-load `data/fixture-week.json`, fixed `review.html` JS to expand all `<details>` (including deep-research threads) on "Request draft", verified P0.3 X/Instagram handoff (single post, X thread, Instagram carousel, A2.2 brand tag, revision invalidation, independent platform approvals, old/research-only isolation) in isolated tests, and rebuilt `data/social/review.html`.

**29 December Schema 8, xRuns/WP models & flagship analytics.** Upgraded local `data/analytics.sqlite` in place to Schema 8 (`23,660` `match_context` rows with toss/stage/canonical venue & format, `188,292` `team_phases` sub-phase rows including `post_powerplay` overs `7–9` / `11–20`). Added [win_model.py](cricsheet_lakehouse/win_model.py) (pure-stdlib time-safe Expected Runs & Win Probability with leave-one-out venue shrinkage and weighted IRLS; held-out `2025–2026` backtest across `3,511` matches cut `xRuns` RMSE up to 26% vs naive run-rate and achieved `0.018–0.052` ECE on IT20/ODI/club T20 male). Built the three flagship analytics in [flagship_insights.py](cricsheet_lakehouse/flagship_insights.py) — **Turning Point (`WPA`)**, **Impact Above Expectation (`RAE`)** ranked historically, and **Repeat Patterns** across `team_phases` — wired into [critical_insights.py](cricsheet_lakehouse/critical_insights.py), [insight_rank.py](cricsheet_lakehouse/insight_rank.py), and [daily.py](cricsheet_lakehouse/daily.py).

**29 December P0.2 rehearsal & critical-insight upgrade.** Added [critical_insights.py](cricsheet_lakehouse/critical_insights.py) and wired `kind="critical"` into [insight_rank.py](cricsheet_lakehouse/insight_rank.py) (with `source_counts`) and [daily.py](cricsheet_lakehouse/daily.py) HTML. Rehearsed P0.2 daily selection across four scenarios (fixture day, delayed result/hold, completed series + evergreen, quiet day) with historical fallbacks and no drafts: 0 repeated subjects, 0 leaked held series/tours. Fixed series/tour `gender`/`format` propagation and 5-year `clears_floor` matchup cap.

**29 December reconciliation.** [Coverage check](COVERAGE.md#29-december-2026-reconciliation) matched 19 of 32 tracked results. All 13 gaps await data. Latest catalog start date remains 21 December. Historical research only.

**28 December refresh.** Health passed. Catalog and insight store agree at version 1. Latest match date remains 21 December. Current claims are on HOLD. Dated historical review remains available.

**Story research.** The locations command reuses reviewed tour schedules across players, separates verified home, away and neutral fixtures and flags missing classifications. The career subcommand compares innings between consecutive sourced run or wicket milestones and compares pace across uneven intervals. It checks optional dated gaps against catalog totals. Optional storycraft --remember excludes subjects for seven days and discounts recent angles for three. [Delivery analysis and editorial feedback](STORYTELLING.md) are integrated with daily ranking. The local 24-example set and calculation JSON are in data/story-lab-20261229.*. No new drafts or owner actions.

**0.8.0 work.** Scheduled T20 bowling research includes overs 1-6 and 16-20, whole spells and repeated club wicket-taking. Daily ranking limits repeated match topics and adds batting, bowling and recovery comparisons to review summaries. Checked review has no current branded drafts and 30 older exports. January 3, 6 and 9 need replacement drafts after coverage exclusions. The review desk keeps launch planning under Drafts and can include ranked research with `--ideas data/fixture-week.json`. Daily review ranks fixture and evergreen ideas alongside stored leads and explains each pick. It skips unsupported totals and stops at nonpositive scores. Replayed recent milestone crossings can compete as research. Upcoming milestones remain separate. Recap comparison rules v2 require standard quotas and unadjusted targets on both sides. Local index refreshed 29 December with 13,041 historical comparisons. IPL/WPL single-edition leader checks cover 23 seasons. Recheck with `coverage --editions` after refresh. On-demand domestic T20 rate research exposes qualification thresholds and exact-ratio rankings. Rates remain research only. Basic international multi-match totals are research only. Scoped IPL/WPL queries link team renames. On-demand totals disclose sample ties before truncation. Local A2.2 default configured. Review separates older artwork and can copy revision or new post requests. Draft review now opens a searchable queue with a single-post preview and platform switcher. The owner queue supports optional per-platform evidence replay with review --check. Wicket milestones now compare bowling innings and legal balls through the crossing delivery. Batting pace compares innings and balls faced through the exact crossing delivery for runs, fours and sixes. Record watch shows gaps to tie and overtake competition leaders in runs, wickets, fours and sixes. Daily review compares listed appearances to reach runs, wickets, boundaries and all-rounder doubles within competition scope. Daily review detects recorded milestone crossings in recent matches and the latest changed IDs. Local schema 7 verified across 23,660 matches through 21 December. Two cross-team ID conflicts are excluded from milestones for those matches. Daily review groups four upcoming all-rounder doubles by player and competition scope. Daily review flags 11 recurring milestones including listed appearances and Player of the Match awards after a schema 7 refresh separately from the ranked picks. Scheduled sides receive a ranking bonus for historical match evidence in the same competition over the previous 30 days. Confirm the edition separately. Fixture and evergreen slots prefer fresh evidence and flag recent repeats in calendar and daily HTML. Daily recap ranking discounts matching indexed publications for 14 India calendar days even when prior export folders change. Review status recognizes exact exports recorded as published across folders on the same platform. The read-only final check combines replay failures, changed versions and duplicate warnings. Same-platform evidence overlap now prompts manual review, including partial thread matches. Older posts without fingerprints require manual comparison.

**[v0.7.0](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.7.0) published on GitHub on 28 December 2026.** All 243 pinned acceptance tests passed without skips. Both browser suites, the isolated wheel and the source package checks passed. The standalone source test run skipped 59 checks requiring optional inputs. Windows Delta logged checksum warnings. Offline Docker tests passed with 59 skips. Spark and Delta persisted data across two offline containers. Both hosted workflows passed at 177482a. Verified packages and checksums are local in data/dist070verified/release. All three GitHub asset hashes verified.

[On-demand insights](OPERATIONS.md#on-demand-insights) reads one local snapshot per request and returns research without writing drafts, visuals or candidate history. [Explicit selection](OPERATIONS.md#export-one-selected-insight) can export one checked local draft. [Dot-ball and boundary responses](OPERATIONS.md#next-delivery-responses) use local archives on demand. League shortcuts and two-sided matchups are supported. A refresh with the insight store now builds the recap queue once.

[Domestic tournament tracking](OPERATIONS.md#domestic-and-franchise-tournament-tracking) linked 218 matches across BBL, WBBL, ILT20 and two SMAT divisions. Four finals verified. WBBL and ILT20 have complete match numbering. [SMAT checks](COVERAGE.md#202627-tournament-check) found seven abandonments without play and one played match awaiting data (Vidarbha v Gujarat). [WBBL and ILT20](COVERAGE.md#champion-comparisons) are ready for historical review. [Five-over responses](OPERATIONS.md#five-over-responses) verified against 77 games. [Death-over review](OPERATIONS.md#first-innings-finishes) covers 48 matched finishes. [Chase review](OPERATIONS.md#chase-pressure) verified 66 live chases after 15 overs. [Chase contributions](OPERATIONS.md#chase-contributions) verified 494 player lines. [First-innings player comparisons](OPERATIONS.md#repeated-first-innings-finishes) verified 533 lines and 192 comparisons. SMAT and BBL remain on hold.

[Competition discovery](OPERATIONS.md#competition-discovery-and-drawn-tests) caught the missing women's Test. Daily refresh and seven-day check found no changes. Current claims remain on hold through the 21 December catalog cutoff.

[Bilateral tour reviews](OPERATIONS.md#bilateral-tour-reviews) link nine local series into four tours. England Men in Australia is ready for review. Three tours await results or data. Format results and player rankings stay separate.

[Read-only editorial ranking](OPERATIONS.md#editorial-shortlist-from-saved-insights) selects up to ten historical leads. [Unified daily review](OPERATIONS.md#unified-daily-review) combines scheduled and stored ideas in a local page. Local recap tracking enabled for nine bilateral series. The catalog through 21 December matched 19 official results. Five completed fixtures await local data and three scheduled fixtures need result checks.

[Persistent insight repository](OPERATIONS.md#persistent-insight-repository) initialized locally from catalog v1. 23,660 matches, 48,240 leads and 16,467 comparisons. No new scheduling. Series configuration remains optional.

[Partnership rarity](OPERATIONS.md#partnership-rarity) is available locally. The 2024 replay found 943 comparisons across 39 competition names.

[Five-over recoveries](OPERATIONS.md#recovery-after-a-wicket-cluster) appeared in 56 of 472 eligible follow-ups in the local 2024 replay.

[Historical bowling control](OPERATIONS.md#historical-bowling-control) supports --compare. Of 196 wicketless leads in the 2024 replay, 52 qualified across 24 competition names.

[Historical batting share](OPERATIONS.md#historical-batting-share) is available with --compare. The local 2024 replay found 603 eligible leads across 38 competition names.

**Local calendar.** [Evergreen stories](COVERAGE.md#daily-editorial-calendar) can accompany match-day previews on selected dates. 38 targeted tests passed.

**Local 0.7.0 work.** [Review queue](OPERATIONS.md#completed-match-review-queue) implemented as opt-in. [Ranked recap insights](OPERATIONS.md#reading-recap-insights) cover wicket clusters, wicketless control, batting share and repeated clusters. [Local recap drafts](OPERATIONS.md#local-recap-drafts) support X and Instagram for [Completed match and series reviews](ROADMAP.md#completed-match-and-series-reviews) after validated Cricsheet arrivals, including delayed files and corrections.

**Local checkpoint 2026-12-27.** Optional A2.2 graphics integrated locally.
See [local graphics](LAUNCH.md#optional-local-a2-graphics). Private files
remain external. Social posting still requires owner approval.

**Checkpoint 2026-12-26.** [v0.6.0](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.6.0)
published at 34fd6b3. Both asset hashes verified. All 122 acceptance
tests passed without skips. Both browser suites and the isolated wheel
passed. Existing schema 5 catalogs need no migration.

- [Editorial shortlist](API.md#editorial-shortlist) ranks 616 eligible
  historical IPL candidates across eight topics before review filtering.
  The default preview selects eight distinct stories. Review history
  stays local. No publishing or approval is automated.
- [Historical replay](REPLAY.md) validated 11,894,730 deliveries.
  Keep regressions pinned to version zero, including the Gold sources.
  Explorer serves 23,645 historical matches excluding void fixture 1473495.
- Four ambiguous squad entries remain unresolved. Revised chases remain
  excluded from pressure analysis. Treat rankings as descriptive.
- Launch local dashboards with `Open Explorer.cmd` or an offline IPL export.
  [API and measures](API.md) | [IPL guide](LIVE.md) | [Operations](OPERATIONS.md)

**v0.7.0 local features.** [Coverage and contextual drafts](COVERAGE.md)
support five measures in all 18 observed catalog groups. The local
inventory is data/coverage-v1.html. [Advanced T20 discovery](COVERAGE.md#advanced-t20-discovery)
now accepts named six-ball T20 and IT20 events. Of 38 domestic labels,
29 generated candidates. The other nine yielded
[scorecard highlights](COVERAGE.md#single-matches-and-short-tournaments).
[ODI profiles](COVERAGE.md#odi-profiles) cover middle-over economy,
paired acceleration and high required rates in chases. [Test fourth innings](COVERAGE.md#test-fourth-innings) now
covers 685 innings. [Test recovery](COVERAGE.md#test-recovery) covers 850
stands. [Test bowling](COVERAGE.md#test-bowling) covers 6,203 qualifying
bowling innings. [Domestic one-day profiles](COVERAGE.md#domestic-one-day-profiles)
cover seven of nine competitions. [Domestic multi-day profiles](COVERAGE.md#domestic-multi-day-profiles)
cover eight men's competition labels. The [format inventory](COVERAGE.md#content-coverage-by-format)
includes 17 international MDM fixtures. [International ODM](COVERAGE.md#international-one-day-profiles)
and [Hundred](COVERAGE.md#hundred-profiles) profiles now cover the last two
format gaps. The [preview queue](COVERAGE.md#fixture-preview-queue) reads local schedules.
[Advanced previews](COVERAGE.md#advanced-scheduled-previews) support format-specific profiles.
[Fixture discovery](COVERAGE.md#fixture-discovery) supports eight calendars.
The [editorial calendar](COVERAGE.md#daily-editorial-calendar) ranks local drafts.
[X threads and Instagram carousels](COVERAGE.md#x-and-instagram-drafts) support
[automatic format selection](COVERAGE.md#automatic-format-selection).
[Owner review log](COVERAGE.md#owner-review-log) tracks X and Instagram separately.
[Launch checklist](LAUNCH.md) and reserve drafts are ready for review.
[Visual review](COVERAGE.md#visual-review) shows platform decisions locally.
[Editorial freshness](OPERATIONS.md#editorial-freshness) checks source changes, refresh age and expected fixtures. [Scorecard checks](OPERATIONS.md#compare-scorecards) compare winners, innings and selected player figures.
[Historical approvals](LAUNCH.md#historical-evidence-before-approval) allow dated Cricsheet evidence during source delays. Current claims remain on hold when data is missing.
[Daily workflow](LAUNCH.md#proposed-launch-gate) uses today or tomorrow in IST. Advance generation requires explicit owner absence dates.
[Ten-ball scoring](LAUNCH.md#ten-balls-without-a-four-or-six) verified on 413 eligible innings across 78 matches.
[Matchup scouting](LAUNCH.md#rank-matchup-performances) tested across 90 eligible matches. [Weekly recommendations](LAUNCH.md#weekly-recommendations) connect fixture requests to archive cards. [Weekly validation](LAUNCH.md#validate-weekly-cards) found six passes and one copy warning. Regenerate rehearsal examples only when due. Squad data remains missing.

[Working agreement](AGENTS.md) | [Roadmap](ROADMAP.md) | [Recent work](SESSION_LOG.md)
