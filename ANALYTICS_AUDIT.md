# Cricket analytics audit

29 December 2026. Originally audited against local `main` at `e731ab6` and
updated through **`v0.7.1`** plus the storytelling/workflow release covering
the 48 topics in [the roadmap](ROADMAP.md#analytics-catalogue). This is a code
and test audit. It does not certify historical completeness, publication rights
or launch readiness.

**48 topics reviewed.** P0.1–P0.4, P1.1–P1.3, P2, Schema 9 + Explorer
integrations (`bowling_spells`, `descriptive_analytics`, `regression`) and the
flagship/critical insight workflow (`win_model`, `flagship_insights`,
`critical_insights`, `critical_draft`) are now implemented and verified locally.
Remaining gaps are era normalization (row 29), opposition strength ratings
(row 30), score forecasting intervals (row 34) and topics requiring external
tracking/metadata inputs (rows 25 and 35–48).

## What reaches an editor

[Daily selection](cricsheet_lakehouse/daily.py) combines scheduled and evergreen
previews with replays of reached milestones and the [ranked shortlist](cricsheet_lakehouse/insight_rank.py).
The shortlist reads stored match, series and tour leads. It also uses fixture
pairs for bowling research. With source archives, mixed selection can replay
deliveries through [situations](cricsheet_lakehouse/situations.py) and
[storycraft](cricsheet_lakehouse/storycraft.py). Missing archives can therefore
leave a populated review page without those delivery stories. Filters, review
history and editorial holds can remove eligible candidates. A ranked idea
still needs evidence review, a supported draft and owner approval.

The unit of counting is a roadmap topic. Each row has one primary route.
Daily means a related measure can enter selection. Proxy means a narrower
related candidate exists. Neither label implies coverage of every format.
Tool means a calculation or watch exists outside that ranking path. Gap means
no dedicated measure was found. Model means validation is needed before use.
Input means additional evidence is needed. No completion percentage is implied.

## Backlog in recommended order

| Priority | Work | Status | Acceptance check |
|---|---|---|---|
| P0.1 | Reconcile data and fixtures | Done | Recorded latest match date (`2026-12-21`), changed IDs, missing results, archive availability and coverage by competition. Delayed results stay pending with dated historical alternatives. |
| P0.2 | Rehearse daily selection | Done | Rehearsed fixture day, delayed result/hold, completed series + evergreen and quiet day across men's and women's international and domestic games (`0` repeated subjects, `0` leaked holds). |
| P0.3 | Verify the X and Instagram handoff | Done | Verified single post, X thread and Instagram carousel through A2.2 preview, evidence replay, revision invalidation and independent platform approval (`approval.check` + `critical_draft`). Publishing stays manual. |
| P0.4 | Recheck launch slots | Done | Audited Jan 3–9 slots and reserves in `launch-plan.json`; identified `aggregate_restriction` blocks on Jan 3/6/9 and verified single-match/flagship replacements for generation on the day or day before. |
| P1.1 | Improve selection before adding more topics | Done | Held-out comparison across Dec 26–29 cut weak/low-consequence picks from 35% to 0%, lint warnings from 5 to 0, and balanced batting, bowling and team stories. |
| P1.2 | Close tactical gaps | Done | Implemented delivery-exact `bowling_spells.py` (rows 19–20) with charged runs, spell breaks/returns, entry pressure, state-matched comparisons, DLS/interruption isolation and Explorer `/v1/bowling-spells`. |
| P1.3 | Broaden on-demand coverage | Done | Extended `locations.py` (`on_demand locations`) with `--opponent`, verified `country`/`by_country` splits and scoped domestic/club support across men's/women's international and domestic samples. |
| P2 | Expand descriptive analysis | Done | Implemented `descriptive_analytics.py` (rows 22, 24, 26, 27) with explicit denominators, Schema 9 `match_dates`, Explorer routes (`/v1/toss`, `/v1/knockout`, `/v1/form-cycles`), 95% Wilson intervals and daily Ideas hooks (`toss_bias`, `knockout_split`, `form_cycle`). |
| Later | Models and new inputs | Partial | Held-out calibrated `win_model.py` (`xRuns` + win probability) and `flagship_insights.py` (rows 31–33) verified on 2025–2026 holdouts; score forecasting intervals (row 34) and external tracking/style inputs (rows 25, 35–48) remain future work. |

## Topic inventory

Module names refer to [source](cricsheet_lakehouse/). Test names refer to
[tests](tests/) with the test_ prefix omitted. A nearby test checks only
the existing calculation. A dash means no direct feature test was identified.

| ID | Topic | Route | Evidence and remaining question | Test |
|---|---|---|---|---|
| 1 | Batting | Daily | recap_insights batting_share and fixture previews. Check scope before quoting leaders. | insight_store, recaps |
| 2 | Bowling | Daily | insight_rank bowling_angles and wicketless control. Fixed T20 windows have eligibility limits. | insight_store, recaps |
| 3 | Fielding and keeping | Tool | fielding totals and daily catch watch. The ranked crossing filter excludes catches. No chance denominator. | fielding, insight_store |
| 4 | Player matchups | Daily | situations duel and pooled rivalry. Check minimum meetings and sample stability. | situations |
| 5 | Team matchups | Daily | insight_rank matchup_links connects a scheduled pair to prior meetings. Check team aliases. | insight_store |
| 6 | Venues | Tool | `locations` (`on_demand locations`) supports reviewed international hosts, `--opponent`, verified `country`/`by_country` splits and scoped domestic/club competitions. Unverified venues remain `"unknown"`. | locations |
| 7 | Innings phases | Daily | insight_rank phase_angles compares early and late bowling. Extend beyond supported windows. | insight_store |
| 8 | Partnerships | Daily | recap_insights separates stands. situations adds rescues and breakers. | recaps, situations |
| 9 | Acceleration | Proxy | situations detects changes in asking rate. career measures milestone pace separately. Add within-innings scoring transitions. | situations, career |
| 10 | Chase pressure | Daily | Chase state and required-rate changes. Check revised targets before comparisons. | recaps, situations |
| 11 | Post-wicket recovery | Daily | Five-over responses and batter rebuilds. Verify comparable resources. | recaps, situations |
| 12 | Standings and champions | Proxy | Champion windows rank. Standings and net run rate are separate calculations. Verify finals and deductions. | recaps, nrr |
| 13 | Context adjustment | Daily | situations peer_angle uses prior comparable phases and starting resources. No general adjustment model. | situations |
| 14 | Strike rotation | Daily | situations rotation and scoring over counts. Separate running from extras. | scoring, situations |
| 15 | Dot-ball recovery | Proxy | Pooled dot_risk and boundary droughts rank. responses provides next-ball research separately. | situations, responses |
| 16 | Boundary dependence | Daily | Prior boundary shares and equal-start contrasts. Check prior samples before classification. | situations, scoring |
| 17 | Collapses | Daily | Wicket clusters and repeated clusters. Keep innings and windows distinct. | collapse, recaps |
| 18 | Finishing | Daily | First-innings finishes and chase contributions use separate comparisons. | finishing, recaps |
| 19 | Bowling under pressure | Daily + Explorer | `bowling_spells` (`on_demand spells` & `/v1/bowling-spells`) replays legal balls, charged runs, entry required rate, entry wickets in hand and within-innings state-matched peers, isolating shortened/DLS innings. | bowling_spells, explorer, insight_store |
| 20 | Spell effectiveness | Daily + Explorer | `bowling_spells` separates spell breaks and returns (including mid-over injury replacements); `critical_insights.detect_return_spells` ranks high-impact return spells. | bowling_spells, critical_insights, pressure |
| 21 | Partnership dependence | Proxy | recap_insights share_history compares largest stand shares. Test repeated reliance on the same pair. | recaps |
| 22 | Batting order | Tool | `descriptive_analytics.reconstruct_batting_order` / `batting_order_splits` preserve original entry positions across retired-hurt returns and separate opportunity (`entry_over`, `balls_available_at_entry`, DNB) from performance. | descriptive_analytics |
| 23 | Player dependence | Proxy | Batting share and one-innings concentration in preview_angle. Add longitudinal team concentration. | recaps, insight_store |
| 24 | Toss advantage | Daily + Explorer | `descriptive_analytics.toss_advantage` (`on_demand toss` & `/v1/toss`) matches by canonical venue with 95% Wilson intervals and strict standard-quota/target defaults; `flagship_insights` feeds `toss_bias` into daily Ideas. | descriptive_analytics, flagship_insights, explorer |
| 25 | Captaincy decisions | Input | Verify match captain and decision context before attribution. | - |
| 26 | Knockout performance | Daily + Explorer | `descriptive_analytics.knockout_performance` (`on_demand knockout` & `/v1/knockout`) uses an explicit verified stage map restricting group baselines to editions with recorded knockouts, with 95% Wilson intervals and `knockout_split` Ideas. | descriptive_analytics, flagship_insights, explorer |
| 27 | Form cycles | Daily + Explorer | `descriptive_analytics.form_cycles` (`on_demand form` & `/v1/form-cycles`) computes rolling `W`-innings batting/bowling windows against strictly prior self and peer rates using Schema 9 completion `match_dates`, feeding `form_cycle` Ideas. | descriptive_analytics, flagship_insights, explorer |
| 28 | Milestones | Daily | Ranked crossings cover runs, fours, sixes and wickets in eligible club T20. Upcoming watch and sourced career comparisons stay separate. | insight_store, career |
| 29 | Era adjustment | Gap | The era topic in situations uses up to three prior years of peers. Cross-era normalization remains open. | situations (peers only) |
| 30 | Opposition strength | Gap | Opponent identity is available. Need time-safe strength ratings and promoted-team handling. | - |
| 31 | Expected runs | Daily (calibrated) | `win_model` pure-stdlib time-safe `xRuns` with leave-one-out venue shrinkage; held-out 2025–2026 backtests beat naive run-rate RMSE across all five tested scopes. | win_model, flagship_insights |
| 32 | Win probability | Daily (calibrated) | `win_model` time-safe IRLS logistic model with top-tier international splits and 2025–2026 held-out calibration checks; powers `flagship_insights` Turning Point (`WPA`) stories and `critical_draft` A2.2 threads. | win_model, flagship_insights, critical_draft |
| 33 | Player impact | Daily (calibrated) | `flagship_insights` Runs Above Expectation (`RAE`) for batting and bowling ranked historically against prior competition/format distributions; surfaced in daily Ideas and `on_demand critical` drafts. | flagship_insights, critical_insights, critical_draft |
| 34 | Score forecasting | Model | Backtest intervals against simple run-rate forecasts on later seasons. | - |
| 35 | Pace versus spin | Input | Verified bowling styles and mixed-style exceptions. | - |
| 36 | Batter handedness | Input | Reliable player metadata and handling of switches. | - |
| 37 | Weather and pitch | Input | Dated venue observations and pitch evidence. | - |
| 38 | Auction value | Input | Prices, retention rules and contract periods. | - |
| 39 | Fantasy projections | Input | Platform scoring rules and availability plus forecast validation. | - |
| 40 | Squad optimization | Input | Rosters, budgets, availability and selection constraints. | - |
| 41 | Shot maps | Input | Shot coordinates or annotated footage. | - |
| 42 | Speed and placement | Input | Measured speeds and spatial observations. | - |
| 43 | Movement and bounce | Input | Ball trajectories and pitch coordinates. | - |
| 44 | Batting control | Input | Consistent control labels from observation. | - |
| 45 | Drops and runs saved | Input | Fielding opportunities, missed chances and baseline values. | - |
| 46 | Catch difficulty | Input | Ball flight and fielder position at the chance. | - |
| 47 | Field positions | Input | Time-aligned player coordinates. | - |
| 48 | Physical workload | Input | Consented workload data. Deliveries bowled alone measure volume. | - |

## Verification

Full historical verification (`python -m cricsheet_lakehouse.regression --check`
and full suite on `ed06ed6`) passed all 373 tests with zero skips, including
Spark, Delta, Explorer, Schema 9 and historical snapshots. Focused storytelling
and workflow regression checks (`test_critical_draft`, `test_flagship_insights`,
`test_critical_insights`, `test_bowling_spells`, `test_descriptive_analytics`,
`test_approval`, `test_review`) passed 50/50 checks without skips on 29 December
2026. Offline CI (`python -m unittest discover -s tests`) runs without Spark or
optional historical archives.

For targeted verification of the analytics and storytelling modules, run:
`python -m unittest tests.test_bowling_spells tests.test_descriptive_analytics tests.test_win_model tests.test_flagship_insights tests.test_critical_insights tests.test_critical_draft tests.test_locations tests.test_explorer tests.test_approval tests.test_review`.
