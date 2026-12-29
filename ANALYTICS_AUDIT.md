# Cricket analytics audit

29 December 2026. Reviewed local main at `e731ab6` against the 48 topics in
[the roadmap](ROADMAP.md#analytics-catalogue). This is a code and test audit.
It does not certify historical completeness, publication rights or launch readiness.

**48 topics reviewed.** 14 direct daily routes, 7 narrower proxies, 2
separate tools, 6 missing measures, 4 models to validate and 15 topics
requiring additional inputs. The first operational check is P0.1 below.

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

| Priority | Work | Acceptance check |
|---|---|---|
| P0.1 | Reconcile data and fixtures | Record the latest match date, changed IDs, missing results, archive availability and coverage by competition. Keep delayed results pending and offer dated historical alternatives. |
| P0.2 | Rehearse daily selection | Replay a fixture day, a delayed result, a completed series and a quiet day. Include men's and women's international and domestic games. Record candidate counts by source, exclusions, repeated subjects and the reason each pick won. |
| P0.3 | Verify the X and Instagram handoff | Exercise one post, one thread and one carousel through branded preview, evidence check, revision and owner review. Check old exports stay out. Keep publishing manual. |
| P0.4 | Recheck launch slots | January 3, 6 and 9 had exclusions in the last status. Verify slots and fallback topics now. Generate actual copy on the day or one day before unless the owner is away. |
| P1.1 | Improve selection before adding more topics | Compare two shortlists on the same held-out dates. Count repeated angles and unsupported claims. Review batting, bowling and team stories for novelty without forcing weak picks. |
| P1.2 | Close tactical gaps | Start with rows 19 and 20. Compare bowlers at similar match states, separate spells and replay legal deliveries, wickets and charged runs. Test interruptions and shortened innings. |
| P1.3 | Broaden on-demand coverage | Add opponent filters and verified country labels. Validate beyond one men's Test schedule across women's, domestic and international samples. Keep separate eligibility for each competition, format and period. |
| P2 | Expand descriptive analysis | Prioritise rows 22, 24, 26 and 27 with defined denominators and sample thresholds. Revisit multilingual copy and engagement after launch. |
| Later | Models and new inputs | Require historical holdouts or a usable data source first. Public dashboards, video and paid feeds are outside the launch path. |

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
| 6 | Venues | Tool | locations uses reviewed international hosts. Country and ground effects remain open. | locations |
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
| 19 | Bowling under pressure | Proxy | Death bowling versus teammates. Add required rate and wickets in hand at spell entry. | insight_store |
| 20 | Spell effectiveness | Proxy | Innings figures and over bands exist. Define spell breaks and returns before attributing spell effects. | insight_store, pressure |
| 21 | Partnership dependence | Proxy | recap_insights share_history compares largest stand shares. Test repeated reliance on the same pair. | recaps |
| 22 | Batting order | Gap | Reconstruct entry positions including retirements. Separate opportunity from performance. | - |
| 23 | Player dependence | Proxy | Batting share and one-innings concentration in preview_angle. Add longitudinal team concentration. | recaps, insight_store |
| 24 | Toss advantage | Gap | silver records toss winner and decision. Need matched outcomes by venue and conditions. | - |
| 25 | Captaincy decisions | Input | Verify match captain and decision context before attribution. | - |
| 26 | Knockout performance | Gap | Finals checks exist in recaps. Need a verified stage map and comparison with group games. | recaps (finals only) |
| 27 | Form cycles | Gap | Prior profiles do not measure changes in form. Define rolling windows and baselines. | - |
| 28 | Milestones | Daily | Ranked crossings cover runs, fours, sixes and wickets in eligible club T20. Upcoming watch and sourced career comparisons stay separate. | insight_store, career |
| 29 | Era adjustment | Gap | The era topic in situations uses up to three prior years of peers. Cross-era normalization remains open. | situations (peers only) |
| 30 | Opposition strength | Gap | Opponent identity is available. Need time-safe strength ratings and promoted-team handling. | - |
| 31 | Expected runs | Model | Define a state baseline and measure held-out error. | - |
| 32 | Win probability | Model | Evaluate calibration by format, match stage and target revisions. | - |
| 33 | Player impact | Model | Define replacement baseline and allocate shared contributions. Editorial ranking points cannot measure impact. | - |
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

Focused local run on 29 December 2026 with IPL_RUN and CATALOG_DB set.
Of 168 checks, 163 passed and five Spark checks were skipped (fielding,
matchups, teams, net run rate and phase matchups). Spark results remain
unverified in this run. The suites include related coverage beyond the
individual rows. This was not a live refresh, a cross-competition benchmark
or a publishing rehearsal.

From the tests directory with the package importable, run
`python -m unittest test_situations test_insight_store test_recaps test_eligibility test_review test_calendar test_locations test_career test_responses test_scoring test_fielding test_matchups test_teams test_nrr test_team_share test_collapse test_finishing test_moments test_phase_matchups test_pressure test_editorial test_context test_tournament test_scout`.
