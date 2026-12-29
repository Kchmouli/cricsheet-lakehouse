# Finding cricket stories in the delivery record

## Assessment and priorities

The local catalog has figures, partnerships, duels, over progression,
acceleration bands and phase splits for 23,660 matches in the December
snapshot. The existing topic queue compares responses to pressure, strike
changes, dots and boundaries. The daily ranker already mixes schedule,
recaps, milestones and bowling angles. These are valuable independent
checks. Its main gaps were losing sequence detail between those pipelines,
treating a high individual share as a story on its own, and only remembering
that a story had been seen. The older review log and approval ledger have
different purposes and are unchanged.

| Priority | Work | State |
| --- | --- | --- |
| 1 | Reuse the catalog and original deliveries to put a number in its match context | Integrated in daily ranking and explicit research |
| 2 | Make the comparison reproducible, reject weak leads, differentiate the copy and collect editorial reasons | Implemented for research, with shared copy checks on daily picks |
| 3 | Calibrate thresholds on separate seasons and collect editor ratings across quiet days and active series | Pending. No measured audience response yet |
| 4 | Extend the existing matched pressure analysis to additional chase states, repeated venue patterns, tactical changes across seasons and comparable early competition appearances | Partially covered by fixed phases, earlier peers and equal starts. True career comparisons need coverage certification |
| 5 | Compare bowling style and variation with independent, dated labels | Blocked by data. The identity register does not establish arm, style, delivery type or tactical intent |

## Run it locally

No network, AI service, new dependencies, schema migration or draft export
is needed. Use the repository root and a prepared local catalog, insight
store and landing archives. Dates are India calendar dates. A cutoff is
exclusive. A new Markdown or JSON output path must not exist.

```sh
python -m cricsheet_lakehouse.daily --schedule data/fixture-week.json
python -m cricsheet_lakehouse.story_lab --match 1434291 --player Vastrakar --topic duel
python -m cricsheet_lakehouse.story_lab --match 1304079 1417716 --topic last_ball
```

Use `--player` for a case-insensitive substring of the relevant names or
available IDs, and `--venue` for a venue substring. Venue search omits
multi-match samples and leaves the competition benchmark unchanged.
`--as-of` fixes the cutoff for research. Supply the full list of IDs you
want in pooled comparisons. A manually selected sample can be biased.

To reproduce the local teaching set, run the following command with fresh
output paths. The 54 inputs intentionally include different formats and
repeat club meetings. This is a coverage exercise, not a random evaluation.
The before lines are plain summaries calculated from the same events, not
quotes from old drafts. The example selector seeks topic, format and gender
breadth before score, with distinct headline matches. Supporting games can
recur. Daily picks use a separate schedule-aware ranking.

```sh
python -m cricsheet_lakehouse.story_lab --match 1269693 1304079 1304105 1324627 1324658 1344511 1344517 1358935 1358946 1358950 1359486 1359523 1386110 1386131 1417716 1417727 1426267 1434162 1434291 1434293 1443096 1469299 1469310 1469319 1473440 1473475 1490694 1493242 1493279 1513684 1513694 1525671 1527253 1527254 1527255 1527256 1527257 1528712 1529237 1529276 1529287 1539523 1539525 1543894 1544856 1545500 1552542 1557473 1559451 1559452 1561126 1561127 1563433 1564613 --as-of 2026-12-29 --limit 24 --markdown data/story-examples.md --json data/story-evidence.json
```

The local run produced 419 potential findings. Editorial gates removed 141
unremarkable boundary gaps and 13 chase anecdotes, leaving 265 eligible
findings. The 24 examples span 11 topics, 14 men's and 10 women's matches,
and T20, IT20, ODI, ODM, Test and MDM labels. An independent delivery
recount checked the key figures across 126 hash-matched files, including
historical peers. Generated reports stay under ignored `data/`. Later data
revisions, custom rules, editorial holds or changed selection rules may
change the examples. Keep the evidence JSON with the report.

## Critical insights and storytelling export

On top of delivery-level `story_lab` leads, `flagship_insights.py` and
`critical_insights.py` evaluate every candidate against **surprise, baseline
and consequence**:

- **Turning point (`WPA`)** and **Impact above expectation (`RAE`)** use the
  pure-stdlib, time-safe expected-runs and win-probability models in
  `win_model.py` (with top-tier international baselines and leave-one-out
  venue shrinkage, calibrated on 2025–2026 held-out matches).
- **Repeat patterns** scan `team_phases` across recent seasons, and
  fixture-linked descriptive splits (`toss_bias`, `knockout_split`,
  `form_cycle` from `descriptive_analytics.py`) compete alongside match leads
  in daily `Ideas`.
- **A2.2 storytelling export**: `critical_draft.py` (via
  `python -m cricsheet_lakehouse.on_demand critical <match_id> --out <dir>`)
  renders multi-slide threads or single cards with `01..0N.png`, concise
  prose captions (`x-01..x-0N.txt`, `instagram.txt`) and replayable
  `evidence.json` verified by `preflight.py` and `approval.py`.

Each flagship Idea card in `daily.py` and `review.html` includes its exact
`Export: python -m cricsheet_lakehouse.on_demand critical <match_id> ...` hint
so revision and new-post requests route through the storytelling exporter
rather than bare scorecard summaries.

## On-demand career milestones

<a id="international-venue-splits"></a>

### Venue and host splits (international and domestic)

Run `python -m cricsheet_lakehouse.on_demand locations PLAYER_ID Test 2024-01-01 2025-01-01`
for an inventory of catalog matches with player figures. Select `Test`, `ODI` or
`T20I` for international fixtures, or pass `--level club --competition "<exact name>"`
(with `--gender male|female` and format `T20`, `ODI`, `ODM` or `MDM`) for scoped
domestic competitions. Use `--opponent "<team>"` to filter to one opposition side.
Match start dates include the first date and exclude the second.
Verify each fixture against a schedule or scorecard, including relocations.
Repeat with `--evidence data/hosts.json` using a list like this (optional
verified `country` enables `by_country` aggregation; omitted countries stay `"unknown"`).

```json
[{"match_id":"123","sha256":"copy from inventory","home_team":"England","country":"England","source":"https://example.org/fixture"}]
```

Use the exact participating home team or the literal `neutral`. An omitted
match stays unknown and blocks home-minus-away differences. Invalid hosts,
duplicate IDs and changed match hashes require review. Sources are checked
manually. Check sample sizes and archive coverage before interpreting the
results. Batting average uses dismissals, bowling average uses wickets.
Zero denominators return null. Differences use unrounded averages.

To reuse a reviewed tour schedule across players, pass
`--venues data/venues.json` with a list of rules. Synthetic example

```json
[{"teams":["A","B"],"gender":"female","format":"Test","venues":["Ground"],
  "start":"2020-01-01","before":"2020-02-01","home_team":"A",
  "source":"https://example.org/tour"}]
```

Use exact catalog venue names and both teams in either order. Scope each
rule to the reviewed fixtures using inclusive start and exclusive end dates.
A rule applies to every matching fixture, including later catalog additions.
Recheck schedules after revisions. Use `neutral` for neutral fixtures.
Match evidence overrides a schedule. A stale match hash or overlapping
applicable schedules stop the report. Inspect the method and source for each
fixture. Without a match record or applicable rule the fixture stays unknown.

### Career milestone comparisons

The segments array reports the difference in batting or bowling innings between each pair of consecutive milestones in request order. With three or more milestones, the thread highlights a stretch accounting for more than half the gain only if the same player trails at every checkpoint and the gap shrinks each time.

Run `python -m cricsheet_lakehouse.on_demand career "X thread on A vs B Test milestones" --evidence data/landmarks.json`.
Replace thread with post for one comparison. Use full player names in the
file and request. Test, ODI and T20I are supported. Use --out with a new
JSON path to save research. The file below is a synthetic schema example.

```json
{"format":"Test","players":["A","B"],"landmarks":[
 {"runs":1000,"innings":[25,23],"source":"https://example.org/one"},
 {"runs":2000,"innings":[45,44],"source":"https://example.org/two"}]}
```

Use batting innings at each crossing in ascending run order. Differences
measure distance between milestone innings. Check each reference manually.
The command validates structure and arithmetic, never live totals or
source authority. It produces text research without graphics or approval.

For a change of pace, request `post A vs B Test run milestone pace` or
`thread A vs B ODI wicket milestone pace`. Supply at least three milestones
crossed in separate innings. A post compares the last two intervals supplied.
A thread compares each successive pair. The engine scales the distance
between crossing innings to 1,000 runs or 50 wickets, rounding to two
decimals before comparison. Lower values indicate faster progress. These
estimates ignore how far each player went past the mark in that innings.

For bowling, request `X thread on A vs B Test wicket milestones`. Replace
`runs` with `wickets` and `innings` with `bowling_innings` in every landmark.
Use cumulative innings bowled at each crossing. If a source only gives
matches, hold the comparison. Output arrays follow the requested player
order and `innings_type` identifies the discipline.

For runs only, an optional snapshot object supplies players in the original order,
format, player_id for the first player, before (exclusive ISO match start
date), totals (challenger then benchmark), source and record_source on
distinct HTTPS hosts. Use a cutoff between completed fixtures. Confirm
the ID, coverage, match end dates and both references manually. The tool
checks arithmetic against catalog figures and does not fetch pages.
It counts international Test, ODI or T20 rows respectively. An incomplete
catalog can block a valid comparison. Omit snapshot for milestone-only copy.

## How evidence flows

1. `insight_rank.matchup_links` matches both sides, level, gender, format
   and balls per over. Club competitions must match. International meetings
   can span events. For delivery discovery the latest 20 eligible meetings
   per pair within 1,825 days are considered. With no matched pair the
   fallback is eight completed matches within 14 days. Explicit research
   instead uses the supplied IDs. Neither path claims current lineups.
2. `situations.research` uses the same read transaction as daily ranking.
   `discover.sources` checks source ZIP bytes against catalog SHA-256 values.
   Missing or changed inputs withhold this research batch from daily review.
   A missing archive cannot silently become a zero performance. Inspect
   `discovery.status`, `excluded` and `rejected`. Existing stored research
   remains available. Explicit research fails on missing named sources.
3. Super overs, lineup conflicts and matches ending on or after the cutoff
   are excluded from delivery research. T20/IT20 and ODI/ODM require two
   regulation innings, six-ball overs, 20 or 50 overs respectively, an
   unadjusted target one above the first total and a consistent winning
   side. Penalty-run and forfeited innings are excluded. Test and MDM
   stories use innings observations without a limited-overs asking rate.
   Replayed totals, wickets and legal balls must reconcile with the catalog.
4. `storycraft` writes only from structured findings. Each discovery keeps
   source IDs, digests, dates, innings, venue, calculation inputs, method,
   text variant, scoring components and editorial feedback key. For a pooled
   finding the heading date is the latest sample start. Player profiles
   include their prior source rows inside `calculation.sample`. The catalog
   version, analysis day and rules belong to the enclosing report.
5. `daily` mixes these research candidates with existing picks. Existing
   categories retain their own evidence paths. Stored match leads can be
   traced through subject, revision and rank. Publication penalties use
   available ledger fingerprints and match overlap as hints. Manual prior
   post checks remain necessary for legacy and unindexed exports.

## Calculations and guardrails

| Finding | Definition and qualification |
| --- | --- |
| Duel | Verify runs off the bat, non-wide balls faced and credited striker dismissals against catalog duels. Compare with all other bowlers to the batter in the same innings. Require the configured exposures and a gap of at least 0.60 runs per ball. For lower scoring also require at least half dots or a dismissal. A dot is a legal delivery with zero team runs. No general weakness is inferred. |
| Rivalry | Club only, same competition, format, gender, teams and player IDs. Pool only innings with both matchup and other-bowler exposure. Require 30 balls on each side over three meetings by default. Removing each meeting must leave the same direction and at least 0.35 runs per ball difference. Phase and venue may differ. |
| Bowling profiles | Club limited-overs only. Use at least three earlier batting innings and 120 balls in the previous three years of this competition and format. Share is boundary runs off the bat divided by batter runs. Compare high (at least 60%) to low (at most 40%) within the same bowling side, bowler and phase. Require at least three batters and three games per band, 24 balls per band and the rivalry stability rule. Classify anew before each match. These are observed scoring profiles, not style or ability labels. |
| Squeeze and counterattack | Required runs per over = 6 times runs needed divided by legal balls left. Compare immediately before and after a full single-bowler over in overs 16-19 or 41-49. Include all team extras. Require an initial rate of 8-18 for T20 or 6-18 for one-day and at least 2 runs per over of movement. A squeeze also needs at most six team runs and a starting rate no higher than 15. No win probability or personal blame is implied. |
| Last ball | Exactly one legal ball left before the last legal delivery and one to six needed. Include extras. Credit a shot only when boundary flags and totals support it. |
| Recovery and equal starts | Compare first and next 15 balls faced after at least two wickets before first facing. First block at most one run per ball, second at least 15 additional runs. Equal-start contrast uses the first two strikers before a wicket, totals within three and boundary runs differing by eight or more. First facing can differ from entry. |
| Boundary release | Consecutive non-wide balls faced without a genuine boundary before a four or six. Require at least 12 balls, five dots and fewer runs than balls. Long-form stories need at least 36 balls. All-run fours are excluded from boundaries. |
| Partnerships | A contiguous batting pair adds at least 50. Recovery begins at three or more wickets down with at most 50 on the board. A breaker requires a bowler-credited striker wicket within the first three deliveries of an over and a different sole bowler from two overs earlier. No inference about the captain's plan. |
| Rotation | In complete overs 7-15 or 11-40, reuse scoring.over_counts. At least half of eligible deliveries switch ends and at most a third of bat runs come in boundaries. Exclude the last delivery of each over, extras, wickets, boundary hits and unclear pairs. |
| Dot association | Club games, same innings number and opponent. Compare bowler-credited striker outs on the next legal attempt following exactly one or three clean consecutive dots in the same over to the same striker by the same bowler. An illegal attempt breaks the sequence. Require both exposures per game, 30 trials per group by default and at least three games. The difference must stay at least three percentage points in one direction after dropping each game in turn. Trials overlap. This is descriptive and cannot establish that dots cause wickets. |
| Era comparison | Compare completed windows 1-6, 7-15, 16-20 or 1-10, 11-40, 41-50 with up to 50 strictly earlier standard innings in three years, same event, level, gender, format and innings number, within one starting wicket. For chases also match starting asking rate within one run per over. Require 20 peers by default, an absolute gap of at least two runs per over from the arithmetic mean, and at most 10% as extreme in that direction, ties included. This is a descriptive reference, not a forecast or record. IT20 supports fixed windows but the existing peer eligibility explicitly covers T20, ODI and ODM only. |

Optional `data/insight-rules.json` overrides any subset of these defaults.

```json
{"duel_balls":12,"other_balls":12,"one_day_duel":18,"long_duel":24,
 "rivalry_balls":30,"rivalry_games":3,"peer_innings":20,"drought":12,
 "rebuild":15,"dot_trials":30,"meetings":20,"profile_balls":120,"profile_group":24}
```

Tests use synthetic examples for rare conditions. Absence of a qualifying
finding is an acceptable result. Multiple comparisons, correlated samples,
survivorship and missing matches preclude claims of statistical significance.
These filters test exposure and stability, not formal hypotheses.

## Ranking and editorial feedback

For new findings the base score is capped at 75. Ten points reflect a
source replay, up to 14 reflect exposure and up to 12 reflect historical
context. Topic weights for tactics, likely interest and narrative are
explicit in `storycraft.WEIGHTS`. They represent editorial judgment.
Duel contrasts add up to 12 for the scoring-rate gap and five for a
dismissal with at least half dots. Chase swings add up to 14 for rate
movement. No score measures audience engagement or probability.

The existing [daily adjustments](OPERATIONS.md) then apply. Specific
matchup, chase, recovery and bowling-change stories tied to the scheduled
pair get another ten points. Additional discoveries in the same category
cost five points. With delivery alternatives available, unrelated stored
matches lose 12 and single-side matches over 365 days old lose 18.
At most one unrelated batting total or stand older than seven days survives.
A match, its milestone and a single-match discovery compete for one slot.
Discovery topics do not repeat and opposing required-rate swings count as
one topic. Multi-game comparisons can share supporting matches.

The copy checks guard against unsupported records, intent, causality,
duplicate copy, inconsistent calculations and changed evidence text.
They flag long sentences, repeated openings, missing context and fragile
comparisons. Review means a person still has to read the story. Revise
includes an action. Hold removes the item. The checks cannot validate
unrestricted human copy or measure entertainment value. Never treat
an editorial reaction as permission to publish.

To give feedback, save the daily JSON to a new private file. On Windows
PowerShell use UTF-8 explicitly. Inspect the pick number in that same
file before recording an opinion. The following is an example only.

```powershell
.\.venv\Scripts\python.exe -B -m cricsheet_lakehouse.daily --schedule data/fixture-week.json | Out-File -FilePath data/ideas-local.json -Encoding utf8 -NoClobber
.\.venv\Scripts\python.exe -B -m cricsheet_lakehouse.storycraft --report data/ideas-local.json --pick 2 --mark unclear --note "Explain the two samples"
.\.venv\Scripts\python.exe -B -m cricsheet_lakehouse.storycraft
```

After reviewing the whole list, optionally run
`python -m cricsheet_lakehouse.storycraft --remember data/ideas-local.json`.
This saves only subject IDs, kinds and topic names under `data/idea-history/YYYY-MM-DD.json`.
Daily ranking skips those subjects for the next seven India calendar days,
across platforms. Same-day reruns and manual research stay unchanged.
A previously reviewed topic costs 12 points the next day, six on day two
and three on day three. Costs accumulate once per day up to 21. Rising
and falling required rates count as one angle. Older files without topics
still exclude subjects. The daily score shows this adjustment separately.
A single match shares an identity across its milestone, bowling, delivery
and recap angles. Different multi-game samples can share supporting games.
The command accepts one same-day report per date and refuses to overwrite it.
It neither approves a draft nor records publication. Skip this step if you
want to keep other angles from a reviewed match in tomorrow's selection.

Only an explicit mark appends to private `data/editorial-feedback.jsonl`.
The latest mark per evidence key applies. Incorrect, misleading, irrelevant,
obvious and repetitive hold the idea. Unclear requests revision and costs
six points. Interesting adds three and explore adds six. Clear resets a
mark. Two or more distinct unclear, obvious, repetitive or irrelevant
findings in a topic cost three points each up to 12 on the next daily
ranking. Direct score marks override the topic adjustment. A different
wording of the same new finding retains its key. Notes are for editors.
Feedback is local to the data root and does not change approval records.

Run `python -m unittest discover -s tests -p test_situations.py` for focused
checks. Re-run the catalog, daily review, recap and approval suites after
changing the evidence or selection contract.
