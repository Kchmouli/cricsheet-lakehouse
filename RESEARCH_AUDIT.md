# CricByNumbers research review

The [independent benchmark](INDEPENDENT_VALIDATION.md) uses a separate
2021–2023 sample and a 2024 holdout. Its blind review and factual checks
are distinct from the editorial trial below.

**Every ball tells a story.** 29 December 2026. Read alongside the [48-topic analytics catalogue](ANALYTICS_AUDIT.md) and the [owner workflow](DOT_INSTRUCTIONS.md). This review covers story generation, not publication rights or certified records.

## 30 December 2026 editorial trial

The immediate question is how often five ideas deserve a reader's attention. Five occupied slots measure supply. In a separate qualitative review, a lead had a clear reason to care, a reserve needed stronger context or timing, and a hold repeated a familiar angle or lacked a convincing story. Audience appeal is an editorial estimate. No owner decisions or engagement data enter this assessment.

Run the local trial from the checkout with the populated schema 9 catalogue, matching insights and original landing ZIPs.

```powershell
python -m examples.editorial_trials --workers 2
```

The [sampler](examples/editorial_trials.py) chooses 30 distinct dates at fixed intervals within 11 fixture groups from January 2025 through 15 December 2026. It uses fixture metadata only. One fixture anchors each replay. A sparse day means one recorded start. The associate group uses a named subset of sides. The script shares fitted models within a worker by format, gender, tier and training cutoff. Results and timing stay in local JSON under `data/editorial-trials/history/`. Use `--resume` only with unchanged inputs and code.

The read-only connection exposes matches completed strictly before each date. The replay checks cited dates again and excludes the current queue, owner history, feedback and schedule-generated copy. Each date stands alone. This measures discovery without prior review penalties. Later source corrections remain visible in this snapshot. This does not reconstruct what the feed actually contained on each date.

### Findings across the 30 dates

All 30 dates supplied five recommendations. The review found **64 leads, 55 reserves and 31 holds**. Seven dates had at least three leads. None had five. Of 150 selections, 34 matched both sides of the fixture, 54 were throwbacks and 146 subjects were distinct. No day repeated a subject. Repeated templates remained noticeable with 23 partnership and 19 opposing-spell stories. The three series contributed 82, 54 and 14 picks respectively.

The model findings show why a higher quota alone would miss the problem. All 14 advanced picks concerned expected runs, with eight bowling and six batting comparisons. Of 144 qualifying win-probability findings, 115 lost to another angle on the same subject, 28 reached the explorer and one missed the capacity cutoff. Test different lead choices and consecutive-day exposure on unseen fixtures before changing thresholds.

The final run used `--out data/editorial-trials/final`. The median replay took 15.08 seconds per fixture with two workers and other verification running concurrently. Concurrent work limits timing comparisons. A separate delivery replay against 163 hash-matched source files reconciled all 336 innings totals and 4,839 batting and bowling lines. It checked batting runs, balls faced, legal deliveries, bowler charges and credited wickets. These checks cannot certify the coverage of historical pools or calibrate a probability model. The local `data/editorial-trials/REVIEW.md` records the individual assessments and points to each date's evidence.

### How stories are connected

- [Connected research](cricsheet_lakehouse/story_links.py) uses registered player IDs and actual match outcomes. The season comparison counts centuries in losses and totals all batting runs in defeats, including scores below 100. Tour comparisons use a shared event name containing “tour of”, season, two sides and the same format scope. Stand rankings use the whole recorded series, including shorter stands. Series lengths can differ.
- For multi-century games the recurrence scan uses every earlier qualifying match. It requires at least three appearances in at least half the games and counts each match once per player. The evidence includes the number of values examined, opponents, teams, shared century stands, venues, competitions, results and adjacent dates. This is exploratory evidence. It cannot establish statistical significance or an official record.
- For opposing spells the minimum is 24 legal balls per bowler in T20 and 60 in one-day cricket. Dots, bowler charges, credited wickets and team dismissals have separate definitions. For four-wicket returns the contrast requires one batter to score at least 30 off at least ten balls and account for half the charges. Any remaining charges include wides and no-balls. The opening six overs are a fixed interval. They may differ from competition fielding restrictions.
- A successful-chase rank can accompany a batting model only when the match, registered player, innings, runs and balls agree. The archive comparison is through that innings. The model estimate describes typical scoring in those situations. Neither establishes what would have happened to a different player.
- The advanced audit separates detected findings, evidence and score holds, copy checks, competing angles on the same subject and display limits. It retains the strongest finding by topic and role from each qualifying bundle. Supporting findings do not inherit the primary thread. Read the calculation and comparison size before drawing a conclusion.

### December example

The two supplied fixtures brought up the three-centuries and five-wicket combination, Patil against Wolvaardt, Agar and Sangha, Warner's unbeaten centuries in defeats and Wolvaardt's chase with a model estimate of 62.4. The series mix was 2/2/1. All facts below use the local archive through 21 December and the qualifying denominators in the evidence.

| Investigation | Finding |
| --- | --- |
| Earlier opposing pair | On 13 January 2015 Fawad Ahmed took 1/7 and James Hopes 1/8. They conceded 15 in eight overs. This was the only lower total in 502 earlier qualifying BBL matches. |
| Recurring centurion | Sidra Ameen made a hundred in three of the five earlier women's ODIs with at least three centuries. |
| Losing hundreds | Warner was the only batter with two in one recorded BBL season. Both were unbeaten, 13 days apart. His 426 runs in defeats led the season totals. |
| Full tour | Wolvaardt made 207 off 109 in the two qualifying innings and 330 of South Africa's 825 runs across all five games. With Luus she added 289 in the two century stands and 411 in all stands, second among 5,933 recorded pair totals in the defined tour pool. |
| Scoring against a wicket-taker | Turner scored 39 off 13 against Sams, who took 4/51. The other 12 runs include any charged extras. |

## Earlier investigation and baseline

The old mixed selector discarded 57 of 79 eligible delivery stories whenever a flagship finding existed. It removed six topics outright and short duels even when their own thresholds passed. The same pool could award 25 for the exact opponents, 12–18 for a scheduled side, 6 for competition, 14 for a record, 14 for a final, 5–8 for a compound thread and 6 for a flagship topic. Some are mutually exclusive. Match context also changed scores and discounted rarity. A 120-point winner was possible. A second preference operated upstream when choosing the leading critical finding.

The current schema 9 daily path retains each generator's validity rules, measures the strongest critical event without a family preference, admits the delivery stories, and scores them alongside archive research. The specialist's original points remain available. The previous 20–50 innings still answer a local context question. They cannot establish a competition record. On the test window all 79 delivery candidates cleared the new initial gate. Only one won a top-ten slot.

## Generator inventory

Names below refer to [Python modules](cricsheet_lakehouse/) and [test modules](tests/) without the test prefix. Each row lists the generators sharing that path. **Daily** means eligible to compete, **watch** means visible outside ranking and **tool** means a separate research route. Implemented entries can still have restricted coverage. Partial routes and missing work are identified explicitly. Both genders use the same gates unless the query narrows them. The competition list comes from the local catalogue and fixture file.

| Generator and route | Input, scope, calculation and minimum | Comparison, output and limitation | Tests |
|---|---|---|---|
| context, preview, calendar, discover.shortlist · daily | One compatible scope, completed scorecards. Runs, bowling wickets, catches, stumpings, run-out involvements. Competition, team, player, opponent, edition or international head-to-head. | Aggregate leaders and contribution detail, selected by metric and editorial priority after review history. Fixture availability and verified edition limit coverage. | context, preview, calendar, eligibility |
| eligibility.qualified_rates · scoped | Six-ball club T20. Strike rate requires 100/500 balls, batting average 5/20 dismissals, economy 60/300 legal balls, bowling average and strike rate 5/25 wickets. | Exact ratios, lower bowling rates preferred. Separate qualification tiers. No unqualified rate records. | eligibility, context |
| editorial, discover, pressure, responses, scoring, collapse, finishing, team_share · preview and tool | Six-ball T20. Pressure needs 100 overlap weight, next-ball response after dots or boundaries 50 attempts per group, finishing 50 balls, dependency and rotation 500 balls, collapse and team-share 10 observations. | Within-scope contrasts or matched samples. rank_topic balances topics. Delivery replay needed for responses. Observational associations. | discover, editorial, pressure, responses, scoring, collapse, finishing, team_share |
| odi · preview | ODI/ODM control, chase, acceleration and ODM finish. 10 matches. 300 control balls or 100 relevant balls, acceleration also 100 middle balls. | Compare phase rates within a scope. A late segment needs sufficient deliveries. | odi, formats |
| hundred · preview | Five-ball sets, replay of final 20 scheduled legal balls. At least five batting balls or ten bowling balls. | Most runs or fewest conceded in a single innings. No six-ball conversion. | hundred |
| fourth, recovery, benchmarks · preview and tool | Test/MDM fourth-innings runs and balls, workload, pressure and recovery. One valid innings or qualifying spell/window. Team totals account for follow-ons. | Scope leader or recovery after wickets. Incomplete targets, forfeits and partial windows constrain eligibility. | fourth, multi_day, formats |
| recap_insights.match_leads, insight_store · daily | Figures and stands. Team 100+, contribution at least 40%, partnership 100+ or 50+ and at least 40%. Wicketless control needs 18 legal balls, 36 by others, at most half their cost per ball. | Same-innings facts plus optional 20–50 earlier comparable innings or same-length wicketless spells. Counts of matches or better. Stored revisions, replay hashes and recap queue govern eligibility. | recaps, insight_store |
| recap_insights.wicket_window, recovery, series_leads · daily | Three wickets in two complete six-ball overs, then five-over response. Repeated clusters count qualifying matches per team. | Single match and series summaries. Recovery windows can be unavailable. | recaps, series |
| tournament_watch · daily and watch | champion_windows needs three comparable games through 12 overs. five_over_response needs a qualifying recovery. finishing uses first-innings last five with four peers. chase_pressure needs four cases and a win. chase_player needs 50+ required off 30. repeat_finish needs three games and 24 balls. | Champion block margins, best recovery, player and team closing comparisons, required runs, repeated contributions. Edition-specific, standard T20 only. | recaps, tournament, insight_store |
| tours, series, recaps · daily | Ready linked fixtures and confirmed results. tour_result and series outcomes depend on the configured series and tour. | Scoreline or review pair. Unresolved fixtures stay out. Standings and NRR use separate rules. | tours, series, recaps, nrr |
| insight_rank.phase_angles and bowling_angles · daily | Scheduled T20 opponents. Early wickets in 1–6 need two and comparable economy. Death bowling in 16–20 needs at most a run a ball and half teammates' rate. Strike bowling needs three wickets. Pooled club matchup needs three games, 54 balls, five wickets with wickets in three games. | Same-innings teammates and five-year meetings. Fixed overs, not field restrictions. Single-match and pooled stories have different subjects. | insight_store |
| situations, storycraft · daily | duel, rivalry, bowler_profiles. 12 T20, 18 one-day or 24 long-format balls for duels with other-bowler support. Rivalry 30 balls across three matches. Profile 120 balls and groups of 24. | Batter against bowler or attack, grouped by actual opponents. No style inference. Source replay and copy reconstruction. | situations |
| situations, storycraft · daily | contrast, breaker, rescue, squeeze, counterattack, last_ball, release, rotation, rebuild, era, dot_risk. One qualifying sequence or valid chase, drought 12 balls, rebuild two blocks of 15, prior peers 20, dot trials 30 per group by default. | Like starts, breaking a stand, asking-rate change, scoring progression, non-boundary rotation, peers and pooled dot response. insight-rules.json can change gates. No claim about intent. | situations, story_week |
| critical_insights · daily | checkpoint_reversal swings of 20/35 runs T20/one-day. state_par_phase rate difference 2/1.2, tail at most 15%. pitch_relative_knock minimum runs/balls 35/20, 50/40, 60/80 for T20, one-day, long games, plus 120 other balls. test_block_swing uses fixed blocks. | Contextual samples usually 20–50 peers, three years or ten for Tests. Scores on deviation, leverage, rarity and stability. One bundle with supporting findings. No inference about pitch cause. | critical_insights, critical_draft |
| bowling_spells, critical_insights.return_spell_impact, pressure context · daily and tool | Replay spell two onwards. Limited-overs burst, restriction or high entry asking rate. Long format three wickets or sustained restriction over 24 balls with a wicket. Pressure comparison needs 100 balls in each group. | Charged runs and teammates, optional supporting thread. No ball tracking. | bowling_spells, critical_insights, explorer |
| win_model, flagship_insights · daily | turning_point_wpa requires an 18-point move or 12 in a comeback from 15% or less. impact_above_expected requires 50 historical observations, 15/30 batting balls and +18/+25 runs or 12/30 bowling balls and +22/+30 impact for T20/one-day. | State estimates and historical tails. Competition label now needs 100 recorded matches through the game and reports ties. Estimated runs and probabilities are model outputs. | win_model, flagship_insights, critical_insights, editorial_research |
| flagship_insights.repeat_pattern · daily | Six to 15 completed windows over 240 days, 40+ other innings over 1,095 days. Two-wicket frequency at least 55% and 25 points above peers, or scoring gap 1.6/1 run per over and 72% consistency. | Same format, gender, competition or international tier. Excludes matches involving subject from peers. Overlap in time is intentional. Team, role and window are explicit. | flagship_insights, research_archive |
| descriptive_analytics, flagship_insights · daily and tool | Daily toss_bias 40 decisive matches and 20 at venue, gap 8 points. knockout_split 5 knockout and 15 group matches, gap 10 points. form_cycle latest 10 in 25+ batting innings, gap 8.5 or 13 runs per innings. Batting-order splits tool defaults to three innings. | Venue vs overall, group vs knockout, recent vs earlier and peer figures. Stage tagging and selection effects matter. | descriptive_analytics, flagship_insights, explorer |
| daily, career, milestone_pace, insight_rank.milestone_candidates · watch and daily | Lineups, awards, figures, fielding and boundaries. Approaching matches, runs, wickets, fours, sixes, fifties, centuries, hauls, catches, combined and record watches. Exact intervals and gaps in daily.MILESTONES. | Reached run, four, six and wicket speed stories need recent 1–30 day club six-ball T20 crossing, at least ten qualifiers, top three and half slower. Watches require squad and coverage checks. | career, insight_store, fielding |
| locations, matchups, phase_matchups, highlights, scout, moments, turning_point, tournament, story_lab · tools | Reviewed venue and country splits, batter/bowler and phase queries, match performances, event replays, competition summaries and selected story examples. A filtered qualifying result or the underlying detector minimum is required. | Filtered leaderboards, ranked examples or match detail. story_lab reuses situations. These do not each supply a separate daily score. Unverified geography stays unknown. | locations, matchups, phase_matchups, highlights, scout, moments, turning_point, tournament, situations |
| record_research · daily and tool | Individual and losing scores, stands, hauls, pairs, defences, chases, finishes, collapses, late bursts and team streaks. See rules below. | All eligible earlier recorded observations in scope, with evidence and alternative angles. Daily match search is bounded. | editorial_research, research_archive |

The editor sees one principal story per subject. Calendar ranking, story_lab, story_week, the Explorer, on_demand, draft rendering, replay, preflight and the approval ledger are separate consumers or controls. They do not all run during discovery.

## New investigation rules

The [archive researcher](cricsheet_lakehouse/record_research.py) uses the existing SQLite facts, source ZIPs, player registry and batting-order replay. For a normal daily run it takes the union of ten latest games, six recent meetings per relevant pair, six games involving fixture teams, two losing centuries per relevant scope and competition, and four anniversary matches, capped at 40 source games. Explicit match IDs bypass those limits. Selection is bounded, comparison history is not limited to those matches.

1. Require a catalog end date before the as-of day, matching revision hash and no lineup conflict. Reconcile each non-forfeited regulation innings against replayed total, wickets and legal balls. Invalid, unavailable and uninteresting source games appear in the diagnostic report. A missing ZIP cannot supply a card.
2. Match gender, club/international level, canonical format and balls per over. International T20 aliases share a pool. A historical peer must have finished **before the subject's start date**. Exclude same-day peers even when match numbers suggest an order. Catalogue membership is an observation boundary. It cannot prove official career coverage.
3. Make separate pools for format, competition, competition-season, team, opposition and normalized venue. For club team, opponent and venue pools also require the same competition. Use the fielding team for bowling scopes and the successful side for a chase. Batter scores add personal history, player against opponent, batting position, losing innings and successful chases where applicable. The position pool groups openers and uses new entrants inferred from successive stands. Ambiguous arrivals have no slot. Recorded club careers can span competitions within the format.
4. Order ranks by one plus the number strictly better. For a tie all equal values have the same rank. The denominator includes the performance. Dates describe the prior population. Empty pools have no rank. A rank based on one prior observation is descriptive only. Historical evidence contains qualification, order, value, earlier count, tie count, up to five equal IDs, three closest examples and a digest of the ordered source keys. Use `--members` for every match/innings/player or stand key. The digest detects changed membership. It does not attest to missing matches or replace the pinned archive.
5. Keep context separate from inference. A competition top three needs 20 earlier scores to trigger a lead on rank alone. Broad rarity in editorial scoring requires 20 prior observations and includes earlier equals in the top 3% calculation. The rank itself is never converted into a confidence level.

| Trigger | Executed questions and evidence |
|---|---|
| Leading 50+ or any century | How much of the innings came from this batter, the other batters and extras? Check actual boundaries, cumulative scores, each bowler, prior five scores, preceding drought of ten sub-50s, three successive 50s and crossings of 1,000 recorded runs. Promote a century, 45% share, significant rank or sequence. In a first-innings loss include the entire reply distribution for an unadjusted chase. |
| 100-run stand, four wickets or six in combination | Identify the largest stand and share, leading haul by wickets and two most productive bowlers. Compare stand runs and leading wickets with earlier innings. Pair totals are descriptive, with no credit for run-outs. |
| Three down after six in a standard first innings | Rank the score among other 3+ wicket starts. Count legal dots, longest sequence, wicket timing, two-over clusters and charged runs by bowler. Compare up to five earlier starts within five runs. Count only runs after six for the best recovery pair, even when they were already batting. |
| 60+ in overs 16–20 | Require 90 legal balls through 15 and six per remaining over. Rank the runs in those five overs. Replay batting and mandatory windows as reported in the source. The 30 legal balls may also include scoring on illegal deliveries. |
| Low defence, high chase or close result | Compare the first total among like outcomes, 20+ prior cases, rank within top three or top 5%. Report the target separately. Flag up to five runs defended or fewer than six legal balls left. Keep scheduled final-over detail. |
| Previous meetings, streak or anniversary | Count prior meetings and recorded wins, identify four consecutive wins or losses, and match the posting month and day. Other recorded results break sequences. Same-day ordering and unrecorded games limit claims. |

Runs off the bat exclude extras. Wides do not count as balls faced. No-balls count as faced but neither wides nor no-balls consume a legal delivery. Charge bat runs, wides and no-balls to the bowler. Exclude non-boundary fours and sixes from boundary counts. Preserve source wickets and exclude non-dismissals. For fixed T20 and one-day outcomes require an outright result, matching winner and totals, six-ball overs, ordinary 20/50 quota, no method, unchanged target and no regulation tie. Fixed six-over windows are explicitly **overs 1–6**. Individual performance pools can include shortened and adjusted matches. Test, MDM and five-ball innings are never treated as standard T20 chases. Regulation figures exclude Super Overs.

## Editorial policy and review

The [policy](cricsheet_lakehouse/editorial_rank.py) applies to mixed selection with schema 9. The stored-lead query and older schemas retain compatibility behavior. Refresh the catalogue before comparing daily rankings. Optional local `data/editorial-ranking.json` accepts these keys. Each supplied weight or share map must be complete, integral, nonnegative and sum to 100.

```json
{
  "weights": {
    "surprise": 20, "significance": 15, "storytelling": 15, "relevance": 15,
    "simplicity": 10, "reliability": 10, "timeliness": 10, "visual": 5
  },
  "shares": {"simple": 35, "comparison": 35, "tactical": 20, "advanced": 10},
  "floor": 52
}
```

- First require evidence. Check IDs against completed catalogue games, revision hashes for stored match, calendar, milestone and archive claims, archive rank consistency, peer membership where provided and the existing storycraft gates. An explicit rejection, invalid reconstruction or unsupported record claim is held. No scoring bonus overrides a hold.
- The eight factors multiply their weights by rule-based fractions and round once per dimension. Inspect points and adjustments separately. Rare values, centuries, decisive events, clarity, fixture relevance, sample support, age and visual material inform the base score out of 100. Model type and thread length earn no bonus. Fixture relevance and timing are bounded inside their dimensions.
- Apply deductions for weak or common comparisons, limited history, stale items, scope warnings, complex copy, recently published evidence and editorial feedback. The 52 floor is an editorial default. It is checked before balancing and again at selection. A small mix adjustment of at most five points in either direction encourages the target shares. Selection scores can differ from the base score.
- Repeated players, teams, topics, narratives, competitions, genders, formats, opponents and openings cost points. Equivalent batting and partnership topics share a capped deduction. Generator identity carries no repeat charge. A record, drought, combined century story or linked chase earns ten points only for choosing the lead within a subject. The three editorial series have soft targets of 40/40/20 with up to four points of adjustment. The resulting selection score can exceed 100. Reserves are rescored against the field just before the last pick and show the cutoff or competing angle. The explorer retains up to 30 general reserves plus qualifying model and contradiction examples.
- In **Ideas** start with Editor's picks or choose Upcoming fixtures, Player matchups, Records and milestones, Surprising statistics, Player form, Tactical analysis, Advanced analytics, On this day or Evergreen. Search within the selected view. Open a card for explanation, score, history, source details, alternative angles and a proposed visual. Milestone watches are separate. Player names use locally verified mappings where available.
- Save flags and draft feedback reasons use browser storage keyed by story fingerprint. Saved items are visible when present in that report. Skip is temporary. Prepare feedback opens a copyable request. It sends nothing. To apply a reviewed mark, use the existing storycraft command with the exact daily JSON report, displayed one-based pick number and mark. Library numbers follow the picks. Editorial feedback has no publication authority. Archive research needs editorial development and verification before a supported export. The owner alone decides.

## Matched comparison

The baseline was the pre-change mixed shortlist on 29 December, with the existing local display-name work in progress. The final run uses the same local schema 9 catalogue, checkpoint 1 through 21 December 2026, insight repository, archives, review context and ten slots. The four schedule rows cover Hobart Hurricanes–Melbourne Stars and South Africa–India women on the 29th, then Perth Scorchers–Sydney Thunder and South Africa–India women on the 30th. This is a two-day fixture input to the ranker. Calendar drafts and milestone inputs were not supplied to either run. Ordinary daily review selects a single posting day and can differ.

| Slot | Previous subject and lead | Revised subject and lead |
|---|---|---|
| 1 | 1269693 Maxwell 154* and +60.5 expected-run differential | 1527255 Laura Wolvaardt hit 115 off 53 as South Africa chased 193 |
| 2 | 1490694 Kapp took 14 of 16 in the 19th | 1493242 Kellaway and Stoinis added 101 in 51 legal balls |
| 3 | 1557476 Fletcher and Allen in a Gulf Giants chase | 1563433 Harshitha Madavi made 109 off 109 but Australia won |
| 4 | 1152551 Ferguson made 113 off 53 | 1386123 Tanveer Sangha took no wickets but conceded 14 off 24 legal balls |
| 5 | Shafali Verma's last ten T20I innings | 1516541 Faheem Ashraf took 5 for 17 |
| 6 | 1527254 Tryon took two early wickets | 1527253 Harmanpreet Kaur went from 14 off 15 to 30 off the next 15 |
| 7 | 1493253 Perth outpaced the recent average | 1561123 Suri made 75 off 48 as UAE beat Uganda |
| 8 | 1443096 Melbourne Stars surged past death par | 1539525 Amelia Kerr and Maddy Green put on 121 |
| 9 | 1344517 How did India keep scoring? | 1269693 Glenn Maxwell hit 154* off 64, the highest recorded BBL score by then |
| 10 | 1324658 Ellis conceded five in the final five | 1513594 Essex lost three wickets for seven runs in overs 36 and 37 |

**Readout.** The old top ten contained four critical, two stored match, two bowling and two delivery leads. The new ten contained four archive, four stored match, one delivery and one critical lead. Model leads fell from three to one. Simple/comparison/tactical/model counts were 4/3/2/1. The new set has five women's and five men's stories, seven competition labels, six raw T20, three ODI and one ODM. Nine subjects changed. Both lists had ten distinct topic keys and zero duplicate primary subjects, though two revised keys describe partnerships. Every revised headline names a side or player and gives an observable number. That is a readability check. The loss despite a century and wicketless four-over spell are strong discussion candidates by editorial judgment. No engagement data or fan panel was used. The old Kapp turning point remains a good example of a useful model-supported lead.

The final pool added 108 archive findings, withheld six candidates for incomplete or inconsistent evidence and screened 34,236 below the base floor. The evidence gate and sample checks do not validate every generated sentence independently. Measured elapsed time was **44.95 s before and 62.42 s after** (+17.47 s, about 39%). Timings include ranking and research, exclude rendering and come from single local runs. Cache state, concurrent work and archive size affect them. No speedup or season-wide quality gain is inferred.

### Five independently checked cases

The optional [archive tests](tests/test_research_archive.py) sum the source deliveries separately from the production replay, check SHA-256 and cross-check selected denominators in SQL. The same underlying archive is used for both paths. Coverage is limited to recorded observations.

| Case | Verified result and editorial reading |
|---|---|
| 1324652, 4 Jan 2023 | Perth were **10/2 after the mandatory four** and **20/3 after six**. They added 122 to finish 142/9. Sydney Thunder made 143/4 in 102 legal balls. Joint third-lowest of 78 comparable recorded BBL starts with 3+ wickets lost, two earlier equals, 17 Jan 2012 to 1 Jan 2023. The largest partnership contribution after six was Turner's and Hobson's 36. |
| 1527255, 22 Apr 2026 | Wolvaardt made **115 off 53**, 14 fours and five sixes. With Luus she put on 183. India 192/4, South Africa 193/1 after 99 legal balls. Her share was 59.6%, the others scored 66 and extras were 12. Equal to her recorded career high in 85 prior women's T20I innings from 20 Jun 2018 to 19 Apr 2026, including another 115 in match 1477591. |
| 1493258, 3 Jan 2026 | **David Warner made 130* and lost with 13 balls left.** He faced 65 balls, hit 11 fours and nine sixes and made 63.4% of 205/4. Other batters 64, extras 11. Ward hit 90 off 49 as Hobart made 207/4 in 107 legal balls. Rank 1 of 5,796 recorded BBL batting innings in defeat. No equal among 5,795 earlier examples from 16 Dec 2011 to 2 Jan 2026. |
| India women, 28 May–22 Sep 2026 | The first six brought 73, 49, 57, 38, 59, 43, 34, 57 and 67. **477 in nine innings, 53 per game**, versus 42.1 in 209 other top-tier innings from 27 Jan 2024 to 12 Dec 2026. India exceeded that average seven times and won three of those seven. All nine source powerplays ended in over six. Peer windows overlap the study period, so this is descriptive. IDs 1496548, 1496549, 1496550, 1490682, 1490694, 1490706, 1548899, 1548905, 1550481. |
| 1493253, 30 Dec 2025 | **Perth added 74 in the last five**, from 128/5 to 202/8. Overs 17–18 were a recorded batting powerplay. Thunder scored 131. Joint 16th of 546 qualifying first-innings BBL finishes, three earlier equals from 16 Dec 2011 to 29 Dec 2025. Find the finish under the other angles for Turner's innings. |

### Reproduce locally

Use the same private catalogue, connected insight repository, review state, fixture file and landing revisions. The benchmark pins the clock, not a changing database. The commands read local data and do not post or record decisions.

```powershell
python -m examples.benchmark_editorial --schedule data/fixture-week2.json --day 2026-12-29
python -m cricsheet_lakehouse.record_research 1324652 1527255 1493258 1493253 --before 2026-12-29
python -m cricsheet_lakehouse.record_research 1493258 --before 2026-12-29 --members
python -m unittest discover -s tests -p test_editorial_research.py
$env:CRICKET_RESEARCH_ROOT = "data"
python -m unittest discover -s tests -p test_research_archive.py
```

## Gap analysis and priorities

| Requested areas | Current status | Next bounded work |
|---|---|---|
| 1–3, 5, 7, 14, 17–18, 23, 30. Career, season, team, opponent, venue, losing cause, contribution, order, milestones and competition | Implemented for qualifying innings, partial beyond them. Verified identities, aliases, normalized venues, exact editions and complete source history determine coverage. No certification of all-time records. | P0. Audit completeness by edition and role. Replay ambiguous batting order and source revisions where possible. Verify speed and milestone pools against official ledgers before official claims. |
| 4, 8–10, 20–22, 26. Duels, meetings, partnerships, pairs, comebacks, sequences, anniversaries and opponent splits | Implemented for bounded source games. Pair totals, droughts, streaks and previous meetings are descriptive. Historical pair leaderboards, precise return-from-absence classification and exhaustive anniversary sweeps are missing. | P1. Index pair, career and date lookups by source revision. Test opponent and gender coverage across a season. |
| 11–13, 15–16, 19, 24–25, 27–29. Collapses, boundary or dot patterns, unusual results, chases, streaks, finishes, identity, acceleration, pressure and contradictions | Implemented across complementary generators, partial by format. Fixed windows are not interchangeable with official restrictions. No tracking data, counterfactual tactics, adjusted-target equivalence or cross-era normalization. | P0. Audit competition rule changes and missing powerplay annotations. P1. Add separately validated short-format and multi-day situation pools. Preserve refusal to pool unlike resources. |
| Editorial system | Transparent scoring, sample drill-down, review actions and local saves implemented. Older schemas, limited topic detectors and the fixture sampler still shape exposure. Arbitrary filters cannot always be inferred from copy. | P0. Profile the added latency and test caching against exact sample membership and source revisions. P1. Blind-review multiple fixture windows for clarity, rejection reasons, repeated narratives and audience relevance. P2. Tune shares only after reviewing that evidence. |

No new launch or release milestone is implied. Raw archives, verified snapshots, approval records and publication controls are unchanged.
