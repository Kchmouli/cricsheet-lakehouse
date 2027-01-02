# Project status

## Current checkpoint · 2 January 2027

**Owner review is the active task.** Analytics and visual development remain
frozen. Open `data/wpl-2027/wpl-production-standalone.html` locally or
extract `data/wpl-2027/wpl-production.zip` and open `index.html`.
These private files need the local workspace. Git contains the generators,
tests and documentation.

- The [campaign guide](CAMPAIGN_LIBRARY.md) covers 56 drafts and 92 graphics.
  The original 13 selections occupy 22 slides. The [launch checklist](LAUNCH.md)
  distinguishes that selection from the 13 proposed historical primaries.
- The venue, opener and squad drafts remain blocked. Seven displaced launch
  drafts stay available as alternatives. No calendar entry grants approval.
- Both GitHub workflows passed for the production code at `ef2eefa`.
  See [contributing](CONTRIBUTING.md) for repository checks and
  [operations](OPERATIONS.md) for data refreshes. CI cannot verify private
  drafts, live fixtures or owner decisions.

## Historical checkpoints

Dates, counts, proposed next steps and review paths below describe earlier
snapshots. Follow the current checkpoint for today's workflow.

**2 January 2027 | Repository checkpoint.** Included the production
examples in source distributions and restored the page validation diagnostic.
Campaign assets remain local. The editorial freeze and approval holds continue.

**31 December 2026 | Final WPL production export.**
Open `data/wpl-2027/wpl-production-standalone.html` or extract
`data/wpl-2027/wpl-production.zip`. Both passed offline checks for all
92 graphics. The proposed calendar uses historical backups on 10 and
13 January. Two fixture drafts and one squad draft remain blocked.
Owner review is pending. Development is frozen.

**31 December 2026 | [Production review](CAMPAIGN_LIBRARY.md).**
Open `data/social/wpl-production.html` or extract `data/wpl-2027/wpl-production.zip`.
11 historical selections passed both checks. Two official previews remain
on publication hold. Owner decisions on seven launch conflicts are pending.
Production paused for review.

**31 December 2026 | [WPL editorial library](CAMPAIGN_LIBRARY.md).**
Development frozen for owner review. Open `data/social/wpl-library.html`
for 56 ranked stories and 92 graphics. Both platform checks passed for
53 historical stories. Two fixture and one squad draft remain blocked.
The main dashboard is refreshed. All 65 targeted tests passed.

**31 December 2026 | [Player comparisons](EDITORIAL_VALIDATION.md).**
Private WPL and IPL reports in `data/editorial-reports` compare players
with teammates over full and matched samples. The owner review dashboard
still contains V5.1.

**31 December 2026 | [Cross-phase and player research](PHASE_REVIEW.md).**
Private WPL and IPL reports under `data/phase-strategy` compare prior
and revised leads, with player evidence and league graphics. V5.1 remains
in owner review.

**31 December 2026 | [Strategy validation](STRATEGY_VALIDATION.md).**
Private WPL and IPL reports under `data/strategy-review` include four
seasons of league comparisons. The owner dashboard retains V5.1.

**31 December 2026 | [WPL V5.1](WPL_V51.md).** The refreshed
`data/social/review.html` includes all four editions. Ten V5.1 decks,
22 cards and 20 platform versions await owner review. Offline copies
are in `data/wpl-2027/v5.1-review.zip`.

**31 December 2026 | [WPL V5 proofs](WPL_V5.md).** Ten decks and 24 cards
await owner review in `data/wpl-2027/v5-review/index.html`. The sibling ZIP
includes captions and evidence. V2 and V4 remain available for comparison.

**31 December 2026 | [WPL campaign redesign](WPL_VISUALS.md).** Ten v4 decks
and 27 A2.2 cards are ready for owner review in `data/social/review.html`.
The revised campaign recomputes league wins and rankings separately from
the historical proxy tables. All 20 platform checks passed and remain pending.
See `data/social/wpl-2027-comparison.html` for covers and comparisons.
Recheck squads and fixtures before release. Original exports remain intact.

**31 December 2026 | WPL 2027 Pre-Tournament A2.2 Card Engine & Visual Primitives ([cards](cricsheet_lakehouse/wpl_cards.py), [brand](cricsheet_lakehouse/brand.py)).**
Added reusable CricByNumbers A2.2 editorial visual primitives (`title_strip`, `split_bar`, 4-point `sparkline` with 2026 red accent, `versus_split`, and `diverging_phases`) and live-replayed pre-tournament card decks wired into [preflight.py](cricsheet_lakehouse/preflight.py):
- **10 Pre-Tournament WPL 2027 Decks (`31` portrait PNG cards)**: Batch 1 (`intro`, `evolution`, `venues`, `opener_rcb_mi`) + Batch 2 (`champions`, `profile_rcb`, `profile_mi`, `profile_dc`, `profile_gg`, `profile_upw`) rendered under `data/social/a2-wpl2027-v2-*` and indexed in `data/social/review.html` (all `Pending`, nothing approved/scheduled/published).
- **Verification**: `20/20` `approval check` runs passed (`10` decks × X & Instagram, `blockers: []`, `warnings: []`), `test_brand` (`5/5`), `test_approval` (`12/12`), and live `test_wpl_research` (`3/3`, `0` skips) passed; visual inspection verified all upgraded layouts and canonical `MI 5–4 RCB` H2H. Next: manual owner review in `data/social/review.html` and pre-launch refresh before Jan 14.

**30 December 2026 | WPL 2027 End-to-End Research & Tournament Coverage Sprint ([runner](cricsheet_lakehouse/wpl_research.py), [operations](cricsheet_lakehouse/wpl_operations.py)).**
Completed Phases 1–7 for WPL 2027 (Jan 14 – Feb 7, 2027; 22 matches across Kotambi Stadium, Vadodara and Wankhede Stadium, Mumbai) while preserving IPL, BBL, `analytics.sqlite` Schema 9, frozen blind benchmarks, holdouts, and human-approval gates:
- **Phase 1 Data Readiness & Audit**: Independently reconciled all `88` WPL 2023–2026 matches (`22` per edition; `176` innings, `27,366` runs, `1,077` wickets, `19,988` legal balls, `134` players, `1` Super Over `1469306`, `0` DLS/shortened, `0` lineup conflicts) across `analytics.sqlite`, `wpl.sqlite`, `examples/wpl_evidence.py`, and `edition_checks.py` (`4/4` editions + Orange/Purple Caps). Verified official WPL 2027 fixtures, venues, and post-auction squads in `data/wpl-2027/registry.json`.
- **Phases 2–3 Strategic Mart & Historical Reports**: Generalized `strategic_mart` / `strategic_analytics` into incremental `data/wpl-2027/wpl.sqlite` (`15` Gold tables + `3,977` `coverage_profiles`) and generated Reports `00`–`06` (`00_data_readiness.md`, `01_wpl_evolution_2023_2026.md`, `02_what_makes_a_wpl_champion.md`, `03_five_team_comparison.md`, 5 franchise profiles under `04_franchise_profiles/`, `05_player_intelligence.md`, `06_venue_intelligence.md` keeping Wankhede's `0` WPL / `5` non-WPL women's T20s unpooled), 5 editorial SVG charts, and 9 CSV/JSON datasets.
- **Phases 4–7 Match Packets, Daily Ops, Editorial Library & Milestones**: Generated all `22` match research packets (`match_01.md`–`match_20.md` populated with 13 sections + `match_21.md` Eliminator & `match_22.md` Final templates), synced `20` WPL 2027 league fixtures into `league_desk.py` (`data/tournaments/evidence.sqlite` & `index.html`), added repeatable [run-wpl-daily.ps1](run-wpl-daily.ps1) and `on_demand wpl`, generated the `20`-piece CricByNumbers pre-tournament editorial library (`human_approval_required: true`, nothing scheduled/published), built 6 non-fabricating milestone workflows (`awaiting_data`), and published offline hub `data/wpl-2027/index.html`.
- **Verification**: `CRICKET_RESEARCH_ROOT=data` WPL end-to-end test suite passed **`3/3`** (`0` skips, `25.3s`); full offline test suite passed **`469` tests (`399 passed, 70 optional skips, 0 failures`, `67.0s`)**. Next: review `data/wpl-2027/index.html` and decide whether to commit and push.

**30 December 2026 | [Multi-league desk](LEAGUE_DESK.md#multi-league-update).**
Added 12 New Zealand Super Smash results and six upcoming fixtures across
both competitions. Men's standings reconciled. The women's available table
was a round behind. The read-only probe matched eight of 29 results and
found no changes across 269 feed records. Local bulk imports are repeatable.
The SportiCals refresh timed out. A later revision adds 48 selected figures
and calculates women's standings from NZC points awards. Next compare
the full official ladder and newly released cards. Publication remains held.

**30 December 2026 | [Tournament desk pilot](LEAGUE_DESK.md).** The local
dashboard reconciles 17 BBL results against eight archived games and previews
the SA20 opener. The recent probe found no revisions. Nine BBL games await
delivery data. The pilot uses manual observations. Live commercial feeds,
rights and wider fixture coverage remain unverified. Next reconcile new
releases and recheck the provisional comparisons. Publication remains held.
The wider 30-day probe found 269 unchanged files. The desk now rebuilds
phase comparisons from the same verified revisions as the scorecards and
keeps historical renders separate. All eight archived games reconciled.
The nine missing BBL games now have provisional batting runs and bowling
figures. The dashboard covers 17 completed matches. The earlier replay
retains eight player cards. Delivery coverage is unchanged.

**30 December 2026 | Competition scope policy & data-completeness guardrails ([policy](cricsheet_lakehouse/competition_policy.json)).**
Added tiered competition scoping and automated coverage-completeness accuracy guardrails across the daily insight engine, strategic research mart, editorial layer, CLI, and HTTP API while preserving `analytics.sqlite` Schema 9, frozen blind benchmark replays (`replay_day`), holdouts, and owner approval gates:
- **3-tier competition registry** ([competition_policy.json](cricsheet_lakehouse/competition_policy.json), [competition_policy.py](cricsheet_lakehouse/competition_policy.py)): Separates `always_on_leagues` (all `57` Cricsheet `level="club"` franchise & domestic leagues, even when partial/ongoing), `always_on_icc_tournaments` (`11` marquee ICC event groups covering Men's & Women's T20/ODI World Cups and ICC World Test Championship while excluding qualifiers/League 2), and `on_demand_bilaterals` (`1,356` bilateral/non-marquee international groups, off by default and activatable via explicit `BilateralAllowlist` by series name, team pair, or date window).
- **Automated coverage-completeness profiler** ([coverage_profile.py](cricsheet_lakehouse/coverage_profile.py), [strategic_mart.py](cricsheet_lakehouse/strategic_mart.py), [api.py](cricsheet_lakehouse/api.py), [on_demand.py](cricsheet_lakehouse/on_demand.py)): Tags every competition/season slice (`2,553` season slices + `1,424` rollups across all `23,660` matches, exported to `data/strategic/datasets/coverage_profiles.{json,csv}`) as `complete`, `partial_historical`, or `in_progress_incomplete`, tracking exact match-number gaps, Finals, known partial editions, WTC bilateral-storage structure, and Cricsheet's Afghanistan withholding. Persists `coverage_profiles` in `research_mart.sqlite` (with `--scope always-on`) and exposes `/v1/coverage-profiles`, `/v1/strategic/coverage`, and `on_demand coverage-profiles`.
- **Rule-level eligibility gates & transparent provenance** ([coverage_guardrails.py](cricsheet_lakehouse/coverage_guardrails.py), [insight_rank.py](cricsheet_lakehouse/insight_rank.py), [daily.py](cricsheet_lakehouse/daily.py), [review.py](cricsheet_lakehouse/review.py), [strategic_editorial.py](cricsheet_lakehouse/strategic_editorial.py)): Blocks streaks, droughts, career/competition milestones, `"X short of milestone"` alerts, and all-time rankings when coverage is incomplete or continuity is unverified; preserves safe single-match feats, in-match tactical swings, and match-relative comparisons; downgrades/re-scopes unqualified superlatives (`"highest ever"`, `"all-time"`, `"in [League] history"`) to `"in recorded Cricsheet matches"`; and attaches standardized `coverage` metadata + `Coverage:` HTML provenance to every surviving insight.
- **Verification**: All **`79/79`** targeted policy, guardrail, insight store, strategic analytics, Explorer, and blind-benchmark tests passed with live `23,660`-match catalog reconciliation (`CRICKET_RESEARCH_ROOT=data`, `0` skips); full offline test suite passed (`448` tests: `379 passed, 69 optional skips, 0 failures`, `43.25s`). Next: review changes and decide whether to commit and push.

**30 December 2026 | Strategic analytics, player evolution & hypothesis engine ([audit](STRATEGIC_ANALYTICS_AUDIT.md)).**
Implemented Phases 1–15 of the reusable strategic research platform across IPL (`1,242` matches, `2007/08`–`2026`, `19` verified Finals), BBL (`670`), and WPL (`88`) (`2,000` matches total) while preserving `analytics.sqlite` Schema 9, existing blind benchmark decks, holdouts, and human-approval gates:
- **Reusable analytical mart & engines** ([strategic_mart.py](cricsheet_lakehouse/strategic_mart.py), [strategic_analytics.py](cricsheet_lakehouse/strategic_analytics.py), [strategic_hypotheses.py](cricsheet_lakehouse/strategic_hypotheses.py), [strategic_editorial.py](cricsheet_lakehouse/strategic_editorial.py)): Incremental SHA-256-tracked `data/strategic/research_mart.sqlite` implementing all 15 logical Gold datasets (exported to CSV & JSON under `data/strategic/datasets/`), team batting/bowling phase analysis, phase differentials with completed-phase selection-bias checks, player evolution & change-point detection, 10-scenario opening-pair dependency engine, correlation & multivariable regression engine (Pearson, Spearman, RR/OR, Wilson & cluster bootstrap CIs, Benjamini–Hochberg FDR, OLS/logistic, one-side-per-match anti-duplication), 17-tag team identity, league-stage-only championship research, 12-step hypothesis protocol (6-tier verdict taxonomy), and 3-series CricByNumbers editorial briefs (`data/strategic/editorial_briefs.json`, research-only).
- **Interactive explorer, API & flagship IPL projects** ([strategic_dashboard.py](cricsheet_lakehouse/strategic_dashboard.py), [strategic_projects.py](cricsheet_lakehouse/strategic_projects.py), [api.py](cricsheet_lakehouse/api.py), [on_demand.py](cricsheet_lakehouse/on_demand.py)): Added 13-section offline `data/strategic/dashboard.html`, `/v1/strategic/*` API endpoints, and `on_demand strategic` CLI. Executed all 5 flagship IPL projects (`data/strategic/reports/project_1..5*.md` + SVG charts `data/strategic/charts/*.svg`): (1) Kohli raw SR `+24.7` (`130.0 → 154.7` in `2024–2026`, `+1.4` vs league inflation) alongside RCB's bowling jump to `#3`/`#4` in `2025–2026` titles; (2) SRH `Abhishek Sharma & Travis Head` (`40` matches, `77.8%` win when both survive PP vs `20.0%` when both fall in PP, `0/6` when both fall in overs 1–3, `+7.0 pp` steeper than `2024–2026` IPL peers `27.0%`); (3) season-adjusted middle batting (`+0.459`) & death bowling (`+0.333`) lead IPL win drivers (`R²=0.610`, winning `2+` phases converts `83.5%`; `extras_conceded` null check `r=+0.057`, `q=0.055`); (4) IPL champions average `+1.174` league Death RR diff, `78.9%` finish Top-2, and `52.6%` rank Top-4 in both batting & bowling vs `21.1%` for `#1` batting or `#1` bowling alone; (5) IPL Impact Player shift (`2023–2026` vs `2018–2022`): `+1.15` RPO, `+1.57` PP RPO, `+2.03` sixes/100b, `+22.2` 1st-innings runs (change-point `2023`).
- **Blocked source dependencies**: Pace-vs-spin delivery classification, official franchise home/away venue designation, and official league points deductions remain unavailable in Cricsheet archives and are explicitly flagged rather than guessed.
- **Verification & benchmarks**: Full offline suite passed (`442` tests: `374 passed, 68 optional skips, 0 failures`, `61.96s`); targeted strategic + Explorer live-archive checks passed (`16/16`, `0` skips, reconciling `V Kohli` exact `9,336` runs / `275` innings against `analytics.sqlite`); end-to-end 3-competition build + 15 CSV/JSON exports + 5 reports/charts took `136.23s` (`0.21s` unchanged incremental mart refresh, `441.0 MB` peak RAM); headless Edge passed desktop (`1280px`) and mobile (`390px`) checks across all 13 dashboard sections (`0` console/JS errors). No approvals, scheduling, or publication actions.

**30 December 2026 | [Editorial follow-up](INDEPENDENT_VALIDATION.md#editorial-follow-up).**
Open `data/editorial-followup/review.html` for 18 fresh blind cards
across 12 story types. Fixture links and independent archive stories
have separate filters. The original deck and ratings remain unchanged.
See `data/editorial-followup/revisions.md` for revised chase examples.

Across the same 30 benchmark dates, within-day repeats under the broader
grouping fell from 16 to zero. All 150 core checks passed. Both scheduled
teams appeared in 31 stories, but nine dates lacked any such story,
up from eight. All 21 advanced picks still used one model approach.
Scoring weights and the holdout stayed unchanged. Verified 378 passing
tests, 59 optional skips and desktop and mobile Edge. The owner completed
the follow-up. Both private exports matched their original decks. Next
investigate fixture gaps and why obvious stories can outscore less
visible contributions. The two reviews used different sampling methods.
Keep milestones on hold pending newer data.

**30 December 2026 | [Independent validation and blind review](INDEPENDENT_VALIDATION.md).**
Thirty unfamiliar dates and ten later holdouts yielded 200 current
recommendations and 200 baseline comparisons. All selected core checks
and 1,537 historical ranks reconciled after corrections. Exact fixture
stories increased from 29 to 38 across the two periods. Twelve dates
still lacked an exact pairing. All 26 current advanced slots used the
same expected-runs approach. This is date-filtered replay of later data.

Open `data/blind-benchmark-final/benchmark/review.html` and
`data/blind-benchmark-final/holdout/review.html` for owner review.
The original report preceded owner review. Daily refresh passed and the
30-day probe found no new revisions. The last start remains 21 December.
Hold current milestones. Tests passed 367 with 59 optional skips.
Next collect blind ratings before further scoring work.

**30 December 2026 | Connected stories and [30-date editorial trial](RESEARCH_AUDIT.md#30-december-2026-editorial-trial).** The daily review now leads with combined achievements, matchups and cross-match evidence where the comparison supports them. The supplied example selected the requested five angles in order. The explorer shows scoring decisions, eight advanced analysis groups on this date, fixture filters, comparisons and local feedback.

The trial found 64 strong leads, 55 reserves and 31 holds in 150 slots. No date produced five strong leads. All 14 advanced picks involved expected runs. Next test which angle leads each match and control repetition across consecutive days. See the local `data/editorial-trials/REVIEW.md` and `data/social/review.html`.

Daily refresh and health passed at 01:17 IST. The seven-day feed matched 60 source revisions with no changes. The catalogue still ends on 21 December. Hold the Sams milestone at the last recorded 999 BBL runs and 129 wickets pending newer coverage. Delivery checks matched 336 innings and 4,839 player lines. Tests passed 358 with 59 optional skips. Edge passed desktop and mobile checks including four-card draft text. No approval, scheduling or publication actions.

**30 December | Phase 3 A2.2 exporters (matchup & drought), 3-series taxonomy & freshness check.** Completed Phase 3 editorial product upgrades and verified live feed status:
- **A2.2 exporters for matchups & droughts** ([critical_draft.py](cricsheet_lakehouse/critical_draft.py), [preflight.py](cricsheet_lakehouse/preflight.py), [approval.py](cricsheet_lakehouse/approval.py), [on_demand.py](cricsheet_lakehouse/on_demand.py)): Added `compose_matchup()` / `export_matchup()` (`on_demand matchup`) producing 2-card head-to-head A2.2 drafts with full multi-match `sha256` replay checks, plus 3-card `drought_comeback` archive export (`--topic drought_comeback`). Exported and visually verified **Shreyanka Patil vs Laura Wolvaardt** (2 slides: `4 outs · 24 balls` vs `222 off 123`, `1` dismissal against everyone else) and **Hasini Perera** (`1513739`, 3 slides: maiden women's T20I fifty `65` off `42` in innings `#70`, `3 of 294` earlier waits longer).
- **3-series editorial taxonomy** ([editorial_rank.py](cricsheet_lakehouse/editorial_rank.py), [daily.py](cricsheet_lakehouse/daily.py), [review.py](cricsheet_lakehouse/review.py)): Mapped every Idea to **`Did You Know?`**, **`Behind the Numbers`**, or **`Beyond the Scorecard`** (40% / 40% / 20% target), added per-card series badges, `Series: ...` filter views in `review.html`, and a live `Series mix (picks)` summary banner.
- **Catalog freshness check**: Verified `operations health` (`2026-12-29 09:33 IST`, `added-2`, `23` unchanged matches, `total_matches: 23,661`, latest match date `2026-12-21` in Cricsheet's Dec 29 feed). Live probe to `cricsheet.org` timed out over both IPv4 and IPv6 at `00:22 IST` Dec 30; scheduled `run-daily.ps1` will ingest any new batch once `cricsheet.org` responds.
- **Verification**: Full offline suite passed; `57/57` targeted private-archive + editorial + draft + approval + review + brand + player-name tests passed (`0` skips); `16/16` `approval.check` replays passed across all 8 A2.2 drafts (`0` blockers/warnings); rebuilt `data/social/review.html` verified in headless Edge. Next: owner review/manual posting of the 10 pending drafts (`8` A2.2 story drafts + `2` older A2.2 cards) and retry live Cricsheet refresh when `cricsheet.org` recovers.

**29 December | Phase 2 editorial intelligence, head-to-head matchups, droughts & 2.4× speedup.** Added upcoming fixture player matchups, standalone drought/comeback stories with archive-wide drought ranks, Sri Lankan multi-initial Wikidata matching, and a major pipeline optimization cutting daily research time by more than half:
- **Upcoming head-to-head player matchups** ([insight_rank.py](cricsheet_lakehouse/insight_rank.py), [editorial_rank.py](cricsheet_lakehouse/editorial_rank.py), [daily.py](cricsheet_lakehouse/daily.py)): Added `fixture_matchups()` over `duels` with a 540-day active-player gate, minimum `24` balls / `3` games sample guard, bowler & batter edge detection, and exact same-games opposition baselines (e.g. *Shreyanka Patil has dismissed Laura Wolvaardt 4 times in 24 balls* for 29 runs vs `222` off `123` with `1` dismissal against all other India bowlers in those exact 5 games), routed into both `Player matchups` and `Upcoming fixtures`.
- **Drought & comeback stories** ([record_research.py](cricsheet_lakehouse/record_research.py), [player_names.py](cricsheet_lakehouse/player_names.py), [daily.py](cricsheet_lakehouse/daily.py)): Precomputed `History.fifty_droughts` across each format pool and added standalone `drought_comeback` cards for `25+` innings waits with maiden-vs-comeback framing, archive-wide drought ranks, and `Longest comparable droughts` curiosity lists (e.g. `Hasini Perera` `65` off `42` on `1513739` ending a `69`-innings wait since `2014-04-01`, 4th longest of `295` recorded women's T20I `10+` droughts behind Maddy Green `80`, Nattaya Boochatham `77`, Wilka Mwatile `70`, scoring `89` vs `76` for India's `late_surge`). Extended `name_matches_cricsheet()` for 3–4 initial names so Wikidata CC0 synced `Hasini Perera` (`1,471` verified local entries including `Tanish Suri`).
- **Pipeline performance optimization** ([win_model.py](cricsheet_lakehouse/win_model.py), [record_research.py](cricsheet_lakehouse/record_research.py), [flagship_insights.py](cricsheet_lakehouse/flagship_insights.py), [eligibility.py](cricsheet_lakehouse/eligibility.py)): Specialized `fit_logistic` inner loops for 4/5 features, precomputed per-match venue par/chase rates inside `win_model.fit`, cached `canonical_venue`/`team_key`, switched `detect_descriptive_insights` active-player lookup from full-table scan to indexed 2-step lookup, and bulk-loaded + pre-bucketed `History` while preserving exact `membership` SHA-256 hashes and model outputs. Matched `daily()` runtime dropped from **`62.50s` to `26.32s`** (`2.37×` faster).
- **Verification**: Full offline suite passed (`408` tests: `342 passed, 66 optional skips, 0 failures`); `70/70` targeted private-archive + editorial + model + draft tests passed (`3.78s`, `0` skips); all 6 A2.2 thread drafts pass `12/12` `approval.check` replays; rebuilt `data/social/review.html` verified in headless Edge. Next: owner review/manual posting of the 6 polished A2.2 drafts, or Phase 3 (A2.2 card exporters for `player_matchup` & `drought_comeback`, plus live catalog refresh ahead of Jan 2–8 launch week).

**29 December | Phase 1 editorial intelligence, curiosity follow-ups & score calibration.** Upgraded the research engine from isolated statistics to connected multi-achievement stories, automatic follow-up curiosity checks, calibrated scoring, and prioritized lag-guarded milestones:
- **Combined achievements & curiosity follow-ups** ([record_research.py](cricsheet_lakehouse/record_research.py), [daily.py](cricsheet_lakehouse/daily.py)): Upgraded `multi_century` to detect **three centuries + five-wicket haul** together (`1563433`, first recorded women's ODI of `627` matches, with `1434288` 4-century game and 4 tied games listed); added **`opposing_spells`** cross-team bowling comparison (`1386123`: *8 overs, 20 runs: Ashton Agar and Tanveer Sangha on opposite sides*, only `1` of `502` earlier BBL matches); upgraded `bowling_pair` with delivery/wicket shares and reconciled rest-of-attack runs/dismissals; upgraded `late_surge` with first-15 vs last-5 scoring-rate jump and top finishers; attached automatic **`higher_ranked` ("Who ranked higher?")** curiosity lists (e.g. Wolvaardt's `115` vs Matthews `132` and Wyatt `124`, noting Wolvaardt's higher `217.0` SR), `chase_bundle`, `century_without_six`, and plain-English rank phrasing (`describe_rank`).
- **Editorial score calibration** ([editorial_rank.py](cricsheet_lakehouse/editorial_rank.py)): Recalibrated `surprise`, `significance`, `simplicity`, `reliability`, and `visual` across public archive denominators so genuinely rare (`< 1%`) and combined stories cleanly outscore routine 4-fers (all 8 dimensions now show healthy spread across the live pool).
- **Milestones, grammar & names** ([daily.py](cricsheet_lakehouse/daily.py), [review.py](cricsheet_lakehouse/review.py), [insight_rank.py](cricsheet_lakehouse/insight_rank.py)): Added High / Medium / Low milestone tiering, competition double-club context (flagging Daniel Sams as 1 run from becoming the first recorded BBL player with `1,000` runs and `100` wickets), explicit **catalog lag warnings** whenever research day exceeds catalog end by > 1 day, grammar/dedup fixes (`Central Districts’`, `none conceded`, no duplicate Wolvaardt rank/percentile), and synced `59` more Wikidata CC0 player names (`1,465` total in ignored `data/player-names.json`, including `Lance Morris`, `Ashton Agar`, `Tanveer Sangha`).
- **Verification**: **77/77** private-archive + editorial tests passed (`CRICKET_RESEARCH_ROOT=data`, `0` skips); **403** full offline tests passed (`337 passed, 66 optional skips, 0 failures`); wired archive combined stories (`multi_century`, `opposing_spells`, `archive_chase`, `dominant_share`) into [critical_draft.py](cricsheet_lakehouse/critical_draft.py) and [preflight.py](cricsheet_lakehouse/preflight.py) and applied editorial polish across all A2.2 cards/captions (accurate `successful-chase innings` denominator, non-repetitive rank headlines, overs in result scorelines, consistent match footers, same-year `Mon YYYY` kickers, and em-dash Tweet 1 transitions); re-exported all 6 A2.2 thread drafts (`1527255`, `1563433`, `1386123`, `1561123`, `1269693`, `1490694`), passing `12/12` `approval.check` replays, `33/33` focused unit tests (`1` optional Playwright skip), visual PNG inspection, and live headless Edge check on rebuilt `data/social/review.html` (`0` JS errors, `Ideas (5)`, `To review (8)`, `Blocked (0)`). Next: Phase 2 (P1 head-to-head upcoming fixture matchups, drought/comeback standalone cards, and `History` pool caching for speed).

**29 December | P0 combined story discovery & lead framing.** Merged `editorial-story-variety-20261229` (`5c50683`) into `main` and implemented the P0 editorial review priorities:
- Added match-level **`multi_century`** combined story discovery in [record_research.py](cricsheet_lakehouse/record_research.py) (with strictly prior `History.match_compare` pools, `editorial_rank.py` simple/narrative scoring, and `Centuries in this match` display in [daily.py](cricsheet_lakehouse/daily.py)): on `1563433` it surfaces *"Three centuries in one match as Australia beat Sri Lanka"* (Ellyse Perry `115*`, Phoebe Litchfield `110`, Harshitha Madavi `109`; only `5` of `626` earlier recorded women's ODIs had 3+ centuries).
- Elevated high-impact lead framing across [record_research.py](cricsheet_lakehouse/record_research.py), [insight_rank.py](cricsheet_lakehouse/insight_rank.py), and [daily.py](cricsheet_lakehouse/daily.py): percentage-of-team-total leads for `>= 60%` shares (`1561123` T Suri `74.3%` of UAE's `101`), competition record framing gated against bilateral tour noise (`1493258` David Warner `130*`, rank 1 of `5,796` recorded BBL losing innings), format-qualified situational chase ranks (`1527255` Laura Wolvaardt, 3rd-highest of `4,522` successful women's T20I chases + 86 boundary runs), verified full names in `big_stand`, and singular/plural boundary wording.
- Verified **76/76** editorial + private-archive tests (`CRICKET_RESEARCH_ROOT=data`, `0` skips, including independent delivery & SQL denominator checks for `1563433` and `1561123`), **402** offline tests (`337 passed, 65 optional skips`, `0` failures), matched two-day benchmark (`48.89 s`, 5/5 gender split, 4/3/2/1 level mix, `0` duplicate subjects), and live headless Edge check on rebuilt `data/social/review.html` (`0` JS errors, `Ideas (5)` including `Three centuries in one match`, `To review (5)`). Next: P1 research caching/performance, unusual statistical combinations (e.g. century without a six), and the 3-series taxonomy (`Did You Know?` / `Behind the Numbers` / `Beyond the Scorecard`).

**29 December | CricByNumbers research and ranking.** The [research audit](RESEARCH_AUDIT.md) covers the generators, evidence rules, scoring, five checked cases and next priorities. Schema 9 mixed selection now combines archive records and follow-up research with existing match, fixture, tactical and model findings. The 29–30 December benchmark produced four simple, three comparison, two tactical and one model lead with no repeated subjects. The same fixture input took 62.42 seconds against 44.95 previously. The local catalogue ends on 21 December, so all rankings are archive-scoped.

Verified 337 passing tests with 59 optional skips, including independent source checks for all five cases. Edge passed desktop and mobile review checks. Local reports are under `data/editorial-research/`, with the two-day comparison in `benchmark/`. No approvals or publication actions. Next decision is whether to prioritize latency and coverage checks before broader editorial trials.

**29 December verified full names, generator guardrails & editorial ranking.** Closed editorial review fixes and wired source-backed display names across Ideas and A2.2 drafts:
- Added [player_names.py](cricsheet_lakehouse/player_names.py) and [test_player_names.py](tests/test_player_names.py) to sync, validate, and look up verified full player names in ignored `data/player-names.json` from Wikidata CC0 via `people.csv` `key_cricinfo` (`P2697`) and `key_cricketarchive` (`P2698`) IDs with strict surname/initial checks (`1,406` local entries seeded, `90` mismatches rejected). Wired verified display names (falling back to Cricsheet labels) across [daily.py](cricsheet_lakehouse/daily.py), [critical_draft.py](cricsheet_lakehouse/critical_draft.py), [recap_draft.py](cricsheet_lakehouse/recap_draft.py), and [record_research.py](cricsheet_lakehouse/record_research.py), with exact `player_names` replay checks in [preflight.py](cricsheet_lakehouse/preflight.py).
- Added page-number and duplicate-image export guardrails in [series.py](cricsheet_lakehouse/series.py) and [preflight.py](cricsheet_lakehouse/preflight.py), plain-English card/caption wording (`"Result:"` vs `"Final:"`, `"matched or beat it"`, no internal methodology notes on public cards), and a one-click **Copy caption** button in [review.py](cricsheet_lakehouse/review.py) / [review.html](cricsheet_lakehouse/review.html) alongside [editorial_rank.py](cricsheet_lakehouse/editorial_rank.py) research views.
- Verified full offline suite (`383` tests: `324 passed, 59 skipped`, `0` failures), `10/10` per-platform `approval.check` replays across all 5 A2.2 drafts in `data/social/`, and live headless Edge check on rebuilt `data/social/review.html` (`0` JS errors, `Ideas (5)`, `To review (5)`). Next: owner draft review/manual posting and Jan 2–8 launch-week refresh.

**29 December end-to-end storytelling & workflow audit.** Audited the full pipeline (ingestion -> catalog -> insight store -> daily selection -> draft export -> preflight/approval -> review desk) and closed the workflow gaps between Ideas and Drafts:
- Added [critical_draft.py](cricsheet_lakehouse/critical_draft.py) so flagship Ideas (records, turning points, RAE, phase surges, chase-pressure risk, and unbeaten 10-wicket chase finals) export directly into CricByNumbers A2.2 cards/threads (`01..0N.png`, natural prose `x-01..x-0N.txt`, `instagram.txt`, `.a2-images`) with full replay verification wired into [preflight.py](cricsheet_lakehouse/preflight.py) and [approval.py](cricsheet_lakehouse/approval.py).
- Unified [on_demand.py](cricsheet_lakehouse/on_demand.py) CLI with `critical`, `spells`, `toss`, `knockout`, and `form` subcommands alongside `locations` and `career`, and added `Export: on_demand critical <match_id>` hints in [daily.py](cricsheet_lakehouse/daily.py) so "Request draft" never falls back to bare scorecard templates.
- Wired `v0.7.1` fixture-relevant descriptive insights (`toss_bias`, `knockout_split`, `form_cycle`) into [flagship_insights.py](cricsheet_lakehouse/flagship_insights.py), [critical_insights.py](cricsheet_lakehouse/critical_insights.py), and [insight_rank.py](cricsheet_lakehouse/insight_rank.py), and updated [review.py](cricsheet_lakehouse/review.py) with `--day` plus automatic advance to tomorrow when today's shortlist is already in `data/idea-history/`.
- Verified `50/50` tests across `test_critical_draft`, `test_flagship_insights`, `test_critical_insights`, `test_bowling_spells`, `test_descriptive_analytics`, `test_approval`, and `test_review`; rendered and visually inspected A2.2 storytelling drafts for Maxwell `154*` (3 slides), Kapp Over 19 (5 slides), Wolvaardt `115` (5 slides), and ILT20 Final (1 slide), all passing `approval.check` with 0 blockers/warnings and `Pending` status; rebuilt `data/social/review.html`.
- Refreshed public documentation ([README.md](README.md), [ANALYTICS_AUDIT.md](ANALYTICS_AUDIT.md), [OPERATIONS.md](OPERATIONS.md), [STORYTELLING.md](STORYTELLING.md), [LAUNCH.md](LAUNCH.md), [API.md](API.md), [COVERAGE.md](COVERAGE.md)) to match `v0.7.1` (Schema 9, Explorer views, Wilson intervals, `regression --check`) and the unified storytelling/review workflow. Next: launch-week A2.2 draft generation when the Jan 2/5/8 editorial window opens, or `0.8.0` work.

**[v0.7.1](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.7.1) published on GitHub on 29 December 2026.** Tagged at `59e9a4f` after both hosted GitHub Actions workflows (`Offline tests` run `52526307841` and `Container smoke test` run `52526307831`) passed cleanly. Full 373-test historical Spark/Delta regression passed with zero skips on `ed06ed6`; offline suite (`314 passed, 59 skips`), `regression --check`, and offline `uv build` sdist/wheel checks (all 79 tracked test/example files, 0 leaked private files, outside-checkout wheel smoke test) passed on `59e9a4f`. Verified packages and checksums are local in `data/dist071verified/release`. All three GitHub release asset SHA-256 hashes verified (`cricsheet_lakehouse-0.7.1-py3-none-any.whl`, `cricsheet_lakehouse-0.7.1.tar.gz`, `SHA256SUMS`).

**29 December historical regression automation.** Added `python -m cricsheet_lakehouse.regression` and `--check` in CONTRIBUTING.md. Verified the pinned archive and schema 9 catalog, rejected the daily catalog, and isolated version-zero Gold and Silver links without editing original snapshots. After correcting a runner test, all 373 tests passed in one run (286.445 s, zero skips), including Spark, Delta and historical inputs. Windows Delta checksum writes warned about unset HADOOP_HOME. Browser checks remain separate.

**29 December Explorer uncertainty and sample sizes.** Added 95% Wilson intervals for toss and team stage win rates, prior self innings counts for form and small-sample guidance across all four Explorer integrations. Passed 37 focused tests without skips and Edge at 1280 and 390 pixels. Intervals assume independent outcomes and apply to individual rates only.

**29 December Explorer bowling spells.** Added on-demand bowling spells to six-ball limited-overs scorecards and `/v1/bowling-spells`. Replay verifies source hashes and innings totals. Return spells, entry pressure and within-innings peer comparisons are available, with comparisons omitted for interrupted or reduced innings. Passed 36 focused tests without skips and Edge at 1280 and 390 pixels, including 24 and 11 spells in match 1384439. A matching local archive is required.

**29 December knockout comparisons.** Added `/v1/knockout` and stage comparisons in player profiles and Teams, including opponent filtering. Only editions with recorded knockouts in the selected competition, format, level, gender and over length qualify. Year filters restrict displayed matches within editions. Verified 30 tests without skips and Edge at 1280 and 390 pixels, including India ODI knockout counts (32 overall, 9 against Australia).

**29 December Explorer toss comparisons.** Added Insights → Toss advantage and `/v1/toss` for six-ball limited-overs matches. Venue search and 5, 10 or 20 match minimums preserve the overall baseline. Verified 1,185 qualifying IPL matches, decision splits, scope and pagination. All 29 focused tests passed plus Edge at 1280 and 390 pixels.

**29 December Explorer historical form.** Added historical form to Explorer player profiles and `/v1/form-cycles`. Choose batting or bowling, an exclusive completion cutoff and 5, 10 or 20 innings. The view uses all years within the selected competition, level, format, gender and over length. It shows the latest ten windows with prior self and peer rates and peer sample sizes. Requires twice the window in qualifying innings. Passed 28 Explorer, catalog and descriptive tests without skips plus Edge at 1280 and 390 pixels on the schema 9 baseline. The proposed v0.7.1 consolidation remains in progress.

**29 December historical regression.** Resolved the historical BBL count. Version zero has 668 matches and the first verified update adds 1545504 and 1545505. Created an isolated schema 9 catalog at `data/historical-schema9/analytics.sqlite` by excluding 15 additions from a copy. All 23,645 baseline match IDs and digests matched the pinned manifest after the void exclusion. Foreign keys passed and refresh processed zero. Corrected API.md setup. All 103 tests across ten suites passed without skips using this snapshot.

**29 December completion dates.** Schema 9 stores the final recorded match date from verified archives. Form cutoffs and prior self/peer comparisons exclude matches ending on or after the boundary. Backed up schema 8 and upgraded 23,660 matches (3,243 multi-day). Repeat refresh processed zero. JE Root had 245 eligible Test innings before July 31, 2023 and 247 before August 1. Across ten suites 102 checks passed including historical reconciliation. One historical snapshot assertion expects 668 BBL matches while both catalogs return 670.

**29 December historical form CLI.** Added an exclusive match-start cutoff to the form CLI with `--as-of YYYY-MM-DD`. Verified JE Root Test results before 2024-01-01 (247 innings, latest start 2023-07-27) and fixture parity with the corresponding full-series prefix. Passed 15 checks with one historical snapshot skip.

**29 December rolling peer comparisons.** Form windows now compare batting runs per innings or bowling economy with other players from the selected career span before each window starts. The full-span summary remains available. Passed 15 tests with one historical snapshot skip. Independent latest-window counts matched for JE Root (19,836 peer innings) and JM Anderson (14,909).

**29 December analytics correctness review.** Verified standard limited-overs quotas and targets by default in toss analysis (IPL 1,185 decisive matches, previously 1,195). Separated placement games from title knockouts and aligned case handling. Labelled the full-span peer benchmark including the player. Ten suites passed with 98 successes and 3 historical-data skips.

**29 December P2 descriptive analytics (rows 22, 24, 26, 27).** Added [descriptive_analytics.py](cricsheet_lakehouse/descriptive_analytics.py) and [test_descriptive_analytics.py](tests/test_descriptive_analytics.py) covering all four P2 roadmap gaps with explicit denominators and sample thresholds: (Row 22) `reconstruct_batting_order` / `batting_order_splits` preserving original entry positions across retired-hurt returns and separating opportunity (`entry_over`, `balls_available_at_entry`, `did_not_bat`) from performance; (Row 24) `toss_advantage` matched by canonical venue excluding uncontested tosses, non-results, and DLS/revised chases by default; (Row 26) `knockout_performance` with an explicit verified stage map restricting group-stage baselines strictly to editions with recorded knockouts; (Row 27) `form_cycles` rolling `W`-innings batting/bowling trajectories against strictly prior self-baselines and format peer baselines. Verified `4/4` unit tests and live catalog checks across IPL batting order (`V Kohli`), IPL toss advantage (`1,195` decisive matches), knockout vs group (`V Kohli` IPL, `Australia Women` IT20), and Test form cycles (`JE Root`, `311` innings). Committed in `3706b31`.

**29 December P1.3 on-demand opponent filters & verified country labels.** Extended [locations.py](cricsheet_lakehouse/locations.py) (`on_demand locations`) with `--opponent` filtering, optional verified `country` labels (`by_country` splits keeping unsourced countries strictly `"unknown"`), and scoped domestic/club eligibility (`--level club --competition ... --gender ...` across `T20`/`ODI`/`ODM`/`MDM` without mixing competitions or formats). Added unit tests in [test_locations.py](tests/test_locations.py) (`25 passed, 1 skipped` across `test_locations`, `test_context`, `test_eligibility`, `test_career`) and validated live against `data/analytics.sqlite` across four samples: men's international Test (`JE Root` 2024 all vs `--opponent India`), women's international T20I (`M Kapp` vs `India`, separating `away/India` from `neutral/England`), men's domestic BBL (`GJ Maxwell` vs `Hobart Hurricanes`), and women's domestic WBBL (`EA Perry` vs `Melbourne Stars`, confirming unclassified `Drummoyne Oval, Sydney` stays `"unknown"`).

**29 December P1.2 tactical bowling pressure & spell effectiveness (rows 19–20).** Added [bowling_spells.py](cricsheet_lakehouse/bowling_spells.py) for delivery-exact spell replay (`legal_balls`, bowler-`charged_runs` excluding byes/legbyes, bowler-credited wickets only, discrete spell breaks/returns including mid-over injury replacements, entry/exit required run rate and wickets in hand, and `compare_state_matched_spells` isolating shortened/DLS chases by default). Upgraded `detect_return_spells` in [critical_insights.py](cricsheet_lakehouse/critical_insights.py) to use bowler-charged runs and entry wickets in hand. Verified with 5 new unit tests in [test_bowling_spells.py](tests/test_bowling_spells.py) (charged runs, mid-over injury returns, fractional DLS `12.3`-over targets, rain-truncated overs, state-bucket isolation), 57/57 affected tests passing, and 15/15 live archive checks (5 DLS, 5 no-result/interrupted, 5 standard 2026 T20s; 287 spells reconciling 100% with `analytics.sqlite`).

**29 December P1.1 held-out shortlist comparison & selection fixes.** Compared Baseline (pre-flagship legacy mix) vs Upgraded (`dd94751`) across four held-out fixture days (`2026-12-26` to `2026-12-29`, 20 picks each). Upgraded cut weak/low-consequence picks from `7/20` (35%) to `0/20`, cut editorial lint warnings from `5` to `0`, kept `0` same-day angle duplicates, and balanced story mix from `10 batting / 4 bowling / 2 team / 4 raw-RRR` to `7 batting / 5 bowling / 8 team-match`. Fixed three selection/copy edge cases caught on Dec 27–28: (1) scoped the `+14 final / title` boost in [insight_rank.py](cricsheet_lakehouse/insight_rank.py) to recent (`<= 30d`) or fixture/matchup-linked finals and penalized `> 1y` unrelated outside-fixture matches (`-20`), replacing 2023/2024 unrelated filler with fresh Dec 2026 picks; (2) required a batter to score at least half an over's runs before attributing a shared chase over to one player in [flagship_insights.py](cricsheet_lakehouse/flagship_insights.py); (3) added defending-bowler chase headlines (`"9 needed off 6, then GS Sandhu held Melbourne Renegades to 7/3 in over 20"`). Re-verified 58 targeted unit tests + Dec 27–28 held-out shortlists.

**29 December P0.4 launch-slot recheck.** Audited all 7 slots and 5 reserves in `data/social/launch-plan.json` (read-only; no advance copy generated ahead of the Jan 2/5/8 editorial window). Confirmed Jan 3, 6, and 9 (`launch-week/2027-01-{03,06,09}-1`) remain blocked because they are multi-match international men's ODI totals (`22 fixtures`, `aggregate_restriction`). All 4 surviving days (`Jan 4, 5, 7, 8`) and all 5 reserves pass `approval.check` with 0 blockers (`Jan 8` and 3 reserves carry `"Review team wording"` warnings), but **0 of 12** folders have A2.2 `.a2-images` markers—so all current launch-plan exports sit in `Older artwork` until regenerated with A2.2. Verified single-match & flagship fallbacks for the Jan 3/6/9 India vs Zimbabwe ODI slots: `1325551` (2022-08-22 Gill `130` / Raza `115` / Evans `+45.2` impact), `1325549` (2022-08-18 Chahar `+67.0` impact + `192*` 10-wicket chase), and live 2026 top-tier ODI Repeat Pattern `Zimbabwe keep losing wickets in overs 1-10` (plus `1443100` MJ Owen `+50.6` for Jan 5 BBL and `1493248` SB Harper `110` for Jan 7 BBL).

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
