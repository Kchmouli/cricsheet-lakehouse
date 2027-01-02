# Operating the local lakehouse

This is a single-writer deployment. Use one trusted checkout and keep the
working directory stable. Scheduled code runs from that checkout. Review
changes before updating it. Archives, local paths, logs and dashboard
exports belong under the ignored data directory.

For the [current WPL review](CAMPAIGN_LIBRARY.md), preserve the original
archive revisions and registry used for replay. A data refresh can change
subsequent checks. Recheck affected versions before use. Scheduled lakehouse
jobs have no authority to post content or record editorial decisions.

## Prerequisites

Complete the [Silver baseline](SILVER.md) and [initialize incremental Silver](INCREMENTAL.md).
Use a current full archive. The first run uses the landing manifest's start
time, so replaying an old ZIP today does not establish current coverage.
Run with --full if the archive age is uncertain. Gold can start empty.
Use the same checkout and data root on every run. A custom --root expects
incremental and gold/live beneath it. Do not mix Windows and Linux snapshots.

## Refresh and check

From the repository root on Windows with the configured Spark environment:

```powershell
.\run-daily.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.operations health
$report = Get-Content data/operations/success.json -Raw | ConvertFrom-Json
Invoke-Item -LiteralPath $report.dashboard
```

The runner lands an archive and verifies its digest, match index and revisions.
Only inserted or newer matches trigger Silver changes. An unregistered
identity triggers one retry with a freshly validated register snapshot.
Gold catches up to the committed Silver version even after an interrupted
run. The [dashboard](LIVE.md) is regenerated on version changes and when
the previous file is absent or truncated. An unchanged replay still records
a new landing archive and run report.

| Time since last successful start | Automatic feed |
| --- | --- |
| Under 42 hours | added-2 |
| 42 hours to under 162 hours | added-7 |
| 162 hours to under 714 hours | added-30 |
| 714 hours or longer | full |

Each window includes a six-hour overlap. Recent feeds may omit historical
corrections. For periodic reconciliation, run the following outside the
scheduled window after dot-sourcing setup-spark.ps1.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.operations run --full
```

A full run checks all available revisions. Missing IDs are not deletions.
A schema transition or same-revision conflict requires manual review.

## Editorial freshness

After a refresh and before a time-sensitive claim, run from the project root.

    python -m cricsheet_lakehouse.freshness --probe added-2
    python -m cricsheet_lakehouse.freshness --fixtures data/expected-completed.json

The optional probe downloads a temporary ZIP and compares revisions and
hashes with Silver. It never applies changes. Use the normal refresh for
new or revised matches. Investigate older revisions or digest conflicts.
If the refresh missed the feed window, reconcile with a wider feed or full run.

Provide a JSON list of completed fixtures in preview request format with
team and opponent. Compare starting dates and exact source names. Schedule-only rows are checked for dates before today in IST. Review unmatched entries for delays,
rescheduling or cancellations. International comparisons span events.
Without this list, only general freshness is tested. A match date alone
cannot establish complete coverage or a live score.

PASS exits 0. HOLD exits 1 if the refresh started at least 24 hours ago,
the newest match date falls outside today or yesterday, a probe differs,
or the supplied fixture list has gaps or no prior dates. Errors exit 2.
These conservative editorial thresholds can flag quiet days. Hold current
claims until investigated. Historical analysis can retain an explicit cutoff.
This command is a manual check independent of approvals and publishing.

### Compare reported winners

For a completed fixture with a winner, add both `expected_winner`
(exact team name) and `result_url` (public HTTPS match report) to a local
fixture row after reading the official result. Use a separate file under
data and pass it to freshness with --fixtures. These rows also work for
matches completed today in IST. Leave both fields out for ordinary schedule
checks. Do not infer a winner from a fixture listing.

The command reads the supplied facts offline. It does not fetch or
authenticate the links. A missing match, multiple catalog matches or a
different winner triggers HOLD. Recheck after the next incremental update.
Matching winners do not validate score totals or individual deliveries.
Keep supporting reports local and out of public exports.

### Compare scorecards

Add an optional "scorecard" array to a winner row. Supply both ODI or
T20 regulation innings in batting order. This synthetic example shows
one selected batter and one opposing bowler from the first innings.

```json
[
  {"team":"A","runs":152,"wickets":5,"legal_balls":120,
   "batting":{"P":{"runs":70,"balls":44}},
   "bowling":{"Q":{"legal_balls":24,"conceded":28,"wickets":2}}},
  {"team":"B","runs":149,"wickets":7,"legal_balls":120}
]
```

Use exact catalog player names and integer counts. For six-ball overs
33.5 means 203 legal balls. Use the recorded team total even for an
adjusted chase. Conceded runs are charged to the bowler. Do not include
super overs. Use only completed two-innings games with a declared winner.

Run the same freshness command after each refresh. Inspect result_checks,
scorecard_checked and differences. Any discrepancy or unresolved player
holds the report. An absent or ambiguous match cannot verify figures.
Only supplied fields are compared. The tool relies on manually checked
references and does not establish that a source is licensed for publication.

## Windows schedule

After a successful manual run, register once under the intended account.
The default is 06:00 local time. The task runs with limited privileges while
the user is signed in, starts when available after a missed trigger and
ignores overlapping task launches. It has a three-hour time limit.

```powershell
.\install-daily.ps1 -At '06:00'
Get-ScheduledTaskInfo -TaskName 'Cricsheet Lakehouse Daily'
```

Use Windows Task Scheduler to change the time or disable the task. Avoid
running other writers against these snapshots while it runs. The operations
lock covers concurrent operations commands. Standalone build commands do
not take this lock.

## Monitoring and recovery

- **latest.json** records the current stage and most recent outcome in
  data/operations. The health command returns a nonzero status for failed,
  running or missing runs, age of at least 36 hours, version drift, missing
  Gold table logs or missing and truncated exports.
- **success.json** points to the latest successful export. Keep this file
  and the referenced snapshots. Publication is atomic per stage. Retry a
  failed run to catch up without advancing the successful checkpoint early.
- **alert-*.json** records local failures and warnings. Empty recent feeds
  and stale revisions are warnings. No email or chat service is configured.
  Check task-*.log and Task Scheduler history for failures before Python
  starts. A machine that is off cannot report its own downtime.
- **cricsheet.prom** exposes text metrics for a textfile collector. Configure
  your collector separately. Useful alert conditions include
  `cricsheet_last_attempt_success == 0`,
  `time() - cricsheet_last_success_timestamp_seconds >= 129600` and
  `cricsheet_last_attempt_warnings > 0`. Monitor missing metrics too.
- The job does not delete archives or old exports. Monitor free space.
  Inspect failed run reports before retrying. Preserve all files referenced
  by commits. Health checks supplement the full regression suites.

## Docker

Build from the repository root. The image includes Python, Java, Spark,
checksum-verified Delta jars and the package. It runs as UID 10001. The
build context excludes local data and virtual environments.

```sh
docker build -t cricsheet-local .
docker volume create cricsheet-data
docker run --rm --network none --hostname localhost cricsheet-local python -m unittest discover -s tests
docker run --rm -v cricsheet-data:/work/data cricsheet-local python -m cricsheet_lakehouse --feed full
```

Build a Linux-native baseline in this volume following the same Bronze,
Silver and incremental steps. Prefix each Python command with
`docker run --rm -v cricsheet-data:/work/data cricsheet-local`. Preserve
/work/data as the mount point. Use a volume supporting hard links and
provide sufficient memory for the 2 GiB Spark driver and Python process.

```sh
docker run --rm -v cricsheet-data:/work/data cricsheet-local python -m cricsheet_lakehouse.operations run
docker run --rm --network none --hostname localhost -v cricsheet-data:/work/data cricsheet-local python -m cricsheet_lakehouse.operations health
```

The container runs one command and exits. Use a host scheduler for repeated
runs. CI builds the image and verifies a Delta write and read across separate
network-isolated containers sharing one disposable volume.

## Optional competition catalog

Initialize the [competition catalog](API.md) once. The refresh command
then updates the database before exporting the dashboard. The health
command checks its version. The daily task does not run an HTTP server.

## Publishing a static dashboard

Keep the HTML local by default. If you decide to share an export, check
source attribution, rights to distribute embedded data and the intended
audience first. Serve only the reviewed HTML file from a dedicated static
site. Keep the landing archives, database, private manifests and logs off
the site. A hosted export remains a snapshot until explicitly replaced.

## Completed match review queue

Opt in by creating `data/recap-series.json` with an empty JSON array or
a list of editions as below. Run `python -m cricsheet_lakehouse.recaps`
once before the next refresh to establish a baseline. Use the same data
root as operations. Run standalone checks only while the writer is idle.
The first run includes listed fixtures and records hashes for other games.
Subsequent successful local catalog refreshes check new and revised matches
across all competitions, including games absent from the list.

Example with fictional teams and a pending final:

```json
[{"id":"Cup-W-2025-T20","complete":false,"fixtures":[
  {"date":"2025-01-01","competition":"Cup","gender":"female","level":"club","format":"T20","team":"A","opponent":"B","status":"played"},
  {"date":"2025-01-03","competition":"Cup","gender":"female","level":"club","format":"T20","team":"B","opponent":"A","status":"scheduled"}
]}]
```

Keep the full fixture list across refreshes. Use the match start date and
catalog team names. Update scheduled or postponed entries when played.
Played is the default. Optional sourced winner and scorecard fields follow
the freshness checks. Mark cancellations explicitly as `cancelled`. Confirm
the full schedule and conclusion independently before setting complete to
true. Keep editions and formats separate. Never infer the champion here.

Inspect `data/recap-queue.json`. The matches and series sections persist,
while changed_matches and changed_series describe only the latest run.
Missing played fixtures stay pending indefinitely while listed. Conflicts,
missing deliveries, ambiguous matches and postponed games hold the recap.
Ready means eligible for editorial investigation. Recheck corrected records
and obtain fresh owner approval before using any revised draft. No captions
or approvals are generated. If operations warns of a stale queue, fix the
input and rerun before using it.

### Reading recap insights

Each ready match exposes ranked `insights` linked to its ID, source hash
and innings number. These are descriptive editorial leads. Regulation
innings only. An empty list means no threshold was met.

1. Wicket clusters come first. For each innings, take the most wickets
   lost over two consecutive complete six-ball overs, breaking ties by
   fewer runs then earliest start. Require three wickets. Inspect match
   context before describing a turning point, especially in the last overs.
2. Wicketless control compares runs charged per legal ball with all other
   bowlers in the same innings. Require at least 18 balls, 36 from others
   and a rate at most half the others' positive rate. This comparison
   does not adjust for bowling phase or opposition batters.
3. Batting share requires at least 40% of a team total of at least 100,
   including extras in the denominator.

Ready series list repeated wicket clusters in at least two of at least
three eligible matches per team. Count each match once per team, even
across multiple innings. Inspect both match ID lists. Eligibility requires
a complete two-over window. The supplied fixture list defines coverage.
Never certify an edition from catalog records alone.

### Local recap drafts

Choose a ready ID and one-based insight ranks from the current queue.
Use a new output directory. Examples assume the IDs and ranks exist locally.

```sh
python -m cricsheet_lakehouse.recap_draft --match 1417722 --ranks 1 2 --out data/social/recap-example
python -m cricsheet_lakehouse.recap_draft --series Cup-W-2025-T20 --out data/social/cup-example
```

One rank (default 1) produces a single X post and Instagram image. Two to
five distinct ranks produce a numbered thread and carousel in selected order.
The series ID appears in the copy, so use a public, unambiguous edition name.
Use the existing Playwright environment and optional private `--brand-dir`.
Review index.html, captions and story.json for context, including the
denominator for series patterns. Inspect every PNG before approval.

Generation and preflight rebuild the selected queue entry from the catalog
and check matching local archives. Only matches whose last recorded date
precedes today in India are eligible. Captions cover the evidence range.
The evidence file includes all source dates and hashes. Refresh the queue
and generate a new draft if a source changes. Approval remains separate.

### Standard targets in recap comparisons

For batting share, partnerships and wicketless bowling, apply the same
rules to the featured match and earlier matches before taking the latest
50 qualifying observations. Require six-ball overs, a win or regulation
tie, and a recorded target of first-innings runs plus one. Scheduled
and target lengths must both be 20 overs for T20 or 50 for ODI and ODM.
Exclude results with a special method, reduced quotas, no results and
missing targets. Early chases and all-outs can qualify. Super Over
deliveries never contribute to regulation figures. A match can still
supply a standalone observation without qualifying for a comparison.

Run `python -m cricsheet_lakehouse.recaps` after upgrading a configured
recap queue. Rules version 2 recomputes the comparison samples and
preserves existing revision history. Recheck old comparison drafts.

### Historical batting share

After refreshing the recap queue, select one batting_share rank with a
comparison and append `--compare` to the recap_draft command. This creates
a second post and slide with the frequency and period. Default exports
keep their usual length.

For T20, ODI and ODM, use up to 50 earlier recorded innings with the same
competition name, level, gender, format, balls per over and innings number.
Require 100 team runs and at least one legal ball. Exclude forfeits and
same-day fixtures. Sort by date then match ID descending. Withhold the
comparison below 20 innings or if a top score is missing. Compare exact
fractions including team extras and count ties. Each innings counts once.
Match conditions such as pitch, target and weather can differ. Avoid
all-time claims. Preflight verifies the sample hashes as well as the
featured match. Rebuild the queue after a correction.

### Historical bowling control

Refresh the local queue and use `--compare` with a single wicketless_control
rank. The second card counts how many earlier wicketless performances
conceded as few runs or fewer. A bowler contributes one observation per
innings across all spells. Multiple bowlers from a match can qualify.

Use the same competition, format, level, gender, innings number, balls per
over and strictly earlier dates as the batting comparison. Require the exact
same legal ball count and at least 36 legal balls by teammates. There is
no minimum team score or economy filter on the comparison group. Take up
to 50 performances, ordered by descending date and match ID then ascending
player ID. Withhold below 20. Runs charged include wides and no-balls.
Interpret descriptively. Phase, opponent strength and pitch can differ.

### Recovery after a wicket cluster

Refresh the queue to enrich the strongest qualifying two-over cluster
per innings. The next five overs must be consecutive and contain six
legal balls apiece. Flag a recovery if the team scores at least 30 runs
without losing a wicket and scores faster than in the selected two overs.
The cutoff is an editorial choice across formats. An incomplete follow-up
is excluded from the comparison. The card describes the scoring sequence
without implying a win or a causal effect.

Select the enriched wicket_cluster rank with recap_draft. Recoveries rank
ahead of other clusters and retain one entry per innings for series counts.

### Partnership rarity

Refresh the local queue and select a partnership rank. In each regulation
innings of at least 100 runs with a legal delivery, take the highest stand
(earliest on ties). Require 100 runs or at least 50 runs and 40% of the
team total. A stand is a continuous batting pair in delivery records.
Strike changes preserve it. A returning pair starts a new stand. Totals
include delivery extras. Wides and no-balls do not count as legal balls.

For limited overs, use --compare to add a second card. Use the historical
batting share sample rules, but compare absolute runs with the largest
stand per earlier innings. Count each innings once including ties. Withhold
the comparison if any sampled innings has no stand data. A zero count
describes the sample only. Check both names and date coverage before review.

## Persistent insight repository

Run these from the checkout with the project Python environment. The first
command initializes or updates the local repository. The second only reads it.

```powershell
python -m cricsheet_lakehouse.insight_store
python -m cricsheet_lakehouse.insight_store --find "V Kohli and WG Jacks" --limit 5
```

Use --root for a separate data directory. Keep data/insights.sqlite outside
Git. The first run processes all catalog matches. With the file present,
operations refreshes it after successful catalog processing. A configured
recap-series.json also enables series storage and queue reuse. Without that
file, match indexing works independently. No new scheduled task is created.
Run standalone updates only while the writer is idle. Check operation
warnings and rerun after fixing any stale repository or queue.

The SQLite insights view exposes current summaries, rank, topic, subject,
evidence and comparison samples. The latest view includes full payloads,
even for matches with no leads. Query revisions by kind and subject ordered
by id for previous results. The checkpoint records the last successful
sync. Preserve the file in local backups to retain revision history.
Source hashes, eligibility and earlier matches in the same comparison
group determine reuse. Corrections and late arrivals conservatively recheck
later matches in that group. Bump RULES when calculation logic changes.
Unchanged payloads retain their revision. Removed subjects leave the
current views but remain in history. Failed updates roll back atomically.

Search matches catalog names, IDs, topics and summaries. Use initials where
Cricsheet does. Results are historical leads, not approved drafts.
past_exports reports the latest owner action per verifiable local recap
export version and platform, when the facts match. Missing or changed
folders cannot be verified. An empty list does not prove no prior use.
The owner ledger remains authoritative. Draft checks still replay source
evidence. No new captions, graphics or approvals are produced by indexing.

## Editorial shortlist from saved insights

Run `python -m cricsheet_lakehouse.insight_rank --days 14 --limit 5`.
Omit --days for the historical pool. Add --find with a team, catalog
player name, topic or competition. Use --platform x or --platform instagram
to exclude verified prior actions only for that platform. By default any
linked owner action excludes the lead. If an export is missing or changed,
the shortlist still checks indexed publications. Matching evidence logged
today or in the previous 13 India calendar days reduces the selection
score by 12 points once, equal to the base fixture bonus. The editorial score
stays unchanged. The daily page flags these picks for manual review.
Without a platform filter either platform counts. Older publications
without fingerprints still need their original exports for matching.

For scheduled fixtures, the daily planner adds 6 selection points above
the 12-point team bonus for match leads from the preceding 30 days in
the same competition, gender, format, level and balls per over. The lead
must concern a scheduled side. Evergreen requests do not trigger this bonus.
The window ends yesterday in India, even when preparing ahead. Confirm
the edition and fixture separately. These historical games cannot establish
current standings, tournament completion or whether play is underway.

Dates use IST and exclude today. Age uses match start or the last played
fixture start for a series. Inspect catalog_lag_days and confirm coverage
before using a lead. A matching catalog version cannot guarantee freshness.
A conflicting queue record is excluded. Picks outside the queue are
research leads only. The rank field identifies the original lead within
the subject, while list order reflects editorial selection.

The score is a heuristic out of 100. Rarity awards up to 30 points using
30 times the eighth power of the fraction that fell short. Context awards
up to 15 points for sample size, recovery evidence or series coverage.
Magnitude awards up to 30 for team share, relative bowling economy,
wicket loss and recovery, or repeated clusters. Recency awards 25 minus
age in days, floored at zero. No comparison means zero rarity points.
Weights are editorial defaults with no statistical significance implied.

Select one lead per match or series. Each earlier pick with a matching
topic, team, competition or gender reduces the selection score by 12, 10,
6 or 3 points respectively. A comparison with 15 or more rarity points
suggests a two-part story. These suggestions never create or approve posts.

## Unified daily review

The player milestone watch appears separately from ranked picks in daily
JSON and HTML. It uses scheduled sides in named competitions, excluding
evergreen and generic international head-to-head requests. A player must
have a lineup entry or figures for a scheduled side in their latest record in
that scope within the previous 180 days. Figures are grouped by Cricsheet
player ID across teams and seasons in the same competition, gender, level,
format and balls per over. The cutoff is yesterday in India.

Completed crossings can also compete for a daily research slot. The
provisional filter requires a named six-ball domestic T20 competition,
a match in the last 30 completed IST days and a replayed crossing for runs,
fours, sixes or bowling wickets. At least ten players must have reached
the threshold in the recorded sample by the match date. Require a top-three
rank by innings or balls with at least half the sample strictly slower.
When both qualify, prefer the better rank, then more slower qualifiers,
then innings. A milestone and recap from one match share a single slot.

The base score awards 30, 25 or 20 points for rank, one point per two
qualifiers up to 15, and up to 25 for recency. The usual schedule and
diversity adjustments apply. `milestone_candidates` counts candidates before
selection. These recommendations are research only. Check historical
coverage and publication history separately. No draft key is issued.

The read-only `achieved_milestones` section works without scheduled fixtures.
It checks matches starting in the previous seven India calendar days plus
older IDs in the latest catalog batch or changed recap list. An older match
may appear again until those lists change. This is a rolling review, not
a permanent history of alerts. A late correction can move a crossing to a
different match outside this window. Recheck historical claims separately.

The calculation uses all earlier recorded games in the same competition,
gender, level, format and balls-per-over scope across teams and seasons.
It compares totals before and after each match. It includes the first
recorded century and five-wicket haul, recurring thresholds and doubles.
Same-day appearances with ambiguous order are excluded from attribution.
Today's games, unplayed games, held recaps and conflicting source hashes
are excluded as candidates. Dates are match starts. Confirm completeness
before treating a recorded crossing as an official record. Schema 5 lacks
boundaries and schemas before 7 lack lineup and award coverage.

The optional `speed` field compares the number of listed appearances
needed to reach runs, wickets, fours, sixes or an all-rounder double.
Appearances include games without individual figures. Each comparison uses
first crossings through the match start date, across teams in the same
competition, gender, level, format and balls-per-over scope. Rank is one
plus the number of faster players. Equal counts share a rank. At least
two recorded qualifiers are required.

An unresolved appearance count (missing player lineup despite batting or bowling activity,
conflicting team IDs or two appearances on the crossing date) prevents
ranking. Fielding alone by an unlisted substitute adds no appearance. Gaps in the source archives can still affect the sample. These
comparisons describe recorded matches, and require independent verification
before claiming an official fastest performance.

The daily `record_watch` compares scheduled sides with the highest recorded
competition totals across all teams and seasons, including former players.
Only challengers with figures in the previous 180 days are shown. The
window for tying the lead is 50 runs, three wickets, five fours or three
sixes. Joint leaders need one more to lead outright. Sole leaders are
omitted. Gaps assume the existing high stays unchanged. The same scope
and evidence cutoff apply as for the milestone watch. Verify archive
coverage, current squads and official records before publishing. Missing
boundary coverage disables those two measures. This section consumes
no recommendation slots.

For runs, fours and sixes, the daily review adds `batting_pace` rankings
by batting innings and balls faced. It combines earlier catalog figures
with a delivery replay through the crossing ball for each qualifier.
Non-strikers count as having batted. Wides add no balls faced, no-balls
count as faced, and super overs are excluded. A non-boundary four or six
adds batter runs only. Supply repeated `--archive` paths for revisions or
let daily review use local landing ZIPs. If any qualifier lacks a matching
source digest or a replayable crossing, the review retains the appearance
ranking and displays a warning instead of ranking a smaller group.

For wicket milestones, `bowling_pace` compares bowling innings and
legal deliveries through the exact wicket. Bowling an illegal delivery
still starts a bowling innings. Wides and no-balls add no legal deliveries.
A stumping off a wide counts as a bowler wicket. Run-outs and super overs
do not count. The same complete replay and match-date rules apply.

The daily report also groups all-rounder targets by player under
`all_rounder_milestones`. It checks 1,000 runs with 50 or 100 wickets,
2,000 with 100 and 3,000 with 200. Both totals must be within reach
(at most 50 runs and three wickets short). A completed component needs
no further progress. Completed doubles disappear. These are recorded
competition totals across teams and seasons, scoped to the same player
ID, gender, level, format and balls per over. Verify coverage before use.

The watch tracks the next multiple of each interval. A player on 2,000
runs has already reached that mark and next appears at 2,950.

| Competition statistic | Interval | Alert when short by |
| --- | ---: | ---: |
| Listed appearances | 50 | 1 |
| Player of the Match awards | 5 | 1 |
| Runs | 1,000 | 1 to 50 |
| Sixes | 50 | 1 to 3 |
| Fours | 100 | 1 to 5 |
| Bowler wickets | 50 | 1 to 3 |
| Fifties (50 to 99 per innings) | 10 | 1 |
| Centuries (100 or more per innings) | 5 | 1 |
| Five-wicket hauls (at least five in one innings) | 5 | 1 |
| Catches | 50 | 1 to 2 |
| Stumpings | 25 | 1 |

The next catalog refresh (`python -m cricsheet_lakehouse.catalog`) upgrades
older catalog schemas (5–8) in place to schema 9. Keep the original source ZIPs available for a one-time replay
of pinned matches. Existing catalogs without boundary data still support the
other alerts. Only batter fours and sixes count. Extras, all-run boundaries
marked non_boundary and super overs are excluded. A six off a no-ball counts.

Listed appearances use [Cricsheet team lists](https://cricsheet.org/format/json/)
even when a player has no batting, bowling or fielding figures. Count each
registry ID once per match. Each listed joint award winner receives one
award. Missing lineups and unresolved players cannot contribute. Missing or
unmatched award lists are marked unknown for that game's listed players.
If one registry ID appears for both teams, lineup_conflicts records the
match and ID. Milestone queries omit that player's figures, boundaries and
lineup for that match only. Daily review lists affected match IDs across
the catalog. Raw input and the underlying figures remain intact.
Verify official appearance rules and awards before using these totals.
Other alerts use matches with individual figures. Catches include caught
and bowled. Dates are match start dates. These are
catalog totals. Check delayed files, official totals and current squads
before making claims. The watch never creates drafts or consumes pick slots.

Run `python -m cricsheet_lakehouse.daily --schedule data/week.json --html data/social/daily-ideas.html`
with a checked calendar schedule and a new HTML path. JSON goes to standard
output. Omit the schedule for a quiet day. Supply matching --archive paths
for advanced profiles. The default is today in IST. Use --day YYYY-MM-DD
for tomorrow or pair it with --away-date for an explicit absence. Use
--platform x or --platform instagram for platform-specific recap filtering.

See [cricket stories and editorial feedback](STORYTELLING.md) for the
delivery replay, on-demand match research, sample rules and examples.
The default limit is five ideas. Daily review scores calendar candidates
before choosing a representative per matchup, then compares them directly
with stored leads. No category gets first place automatically. The separate
calendar export keeps its schedule-first layout.

Preview and evergreen ideas earn up to 15 points for contributing matches
and up to 25 for recency. A checked edition lead adds 30 points. Otherwise
a specialist priority contributes up to 30 points (30% of priority), or a
performance headline or ODI profile adds 10. Daily ranking skips plain
totals unless one innings accounts for at least half the runs or wickets
across at least five contributing matches. That concentration adds 15
points. Manual research and standalone calendar requests remain available.
These weights and thresholds are provisional editorial choices.

Daily bowling research uses recorded six-ball T20 meetings of scheduled
opponents over five years. Fixed windows cover complete overs 1-6 and
16-20 in scheduled 20-over matches with unadjusted targets. Fielding
restrictions can differ. Require 12 to 18 legal balls by the bowler in
that window. Early spells need two or more wickets, at least half of
credited wickets and an economy no worse than teammates. Late spells
must concede at most six per over and at most half the teammates' rate.
Wickets are optional for late spells. Both are single-match research.

For whole innings require 12 legal balls by the bowler and 36
by teammates, reconciled innings totals and no lineup conflicts. A single
spell needs three wickets, at least half the credited wickets and an
economy no worse than teammates. Club samples need 54 balls, five wickets,
wickets in three games and a wicket rate at least 1.5 times that of
teammates. International samples stay single-match. These are research
suggestions only. Check source coverage and prior publications manually.
The JSON spells list retains the figures for each match.

Daily review awards 25 points for both opponents from one scheduled fixture
or 12 for one side. Matchups require matching gender, level, format and balls
per over. Club meetings also require the same competition. Each earlier pick
from the same matchup costs 12 points. Daily match ranking discounts rarity
by one third and adds 8 to 12 points for result context, a wicketless
economy comparison or a recovery in a losing chase. Once one of these
stories is picked, other match leads on that topic sit out this shortlist.
Review summaries use the recorded innings and leave source leads unchanged.
On fixture days, stored match, series, tour and milestone ideas older than
seven days need 60 adjusted points unless the match links both opponents.
Explicit evergreen requests stay eligible under their own rules. Evergreen
requests receive no schedule bonus. A recent same-competition link adds
6 for stored matches. Recent publication costs 12 points. Alongside the
topic, team, competition and gender adjustments above, each earlier daily
pick in the same category costs 12 points for existing categories and
five for delivery discoveries. Recalculate after each pick.
Daily selection stops if the best remaining score is zero or lower.
Scores can exceed 100. Read Why this pick in HTML or why_selected in
JSON alongside the points and adjustments fields. Verify historical
research outside the recap queue separately before use.

The page shows the catalog cutoff and holds. It does not fetch fixtures,
refresh data, approve drafts or publish. Confirm schedules independently.
Regenerate in a new file if the data or schedule changes.

The series tracker shows each fixture's status at page generation time.
Matched means the local catalog passed the supplied checks. Awaiting local
match data refers to this checkout only. Verify scheduled results with
the organizer, update the local fixture status and scorecard, then refresh
the queue. A completed series can have no qualifying editorial pattern.

## Bilateral tour reviews

Link at least two series entries in data/recap-series.json with the same
public tour name in `tour` and boolean `tour_complete` set to false.
Use distinct international Test, ODI or T20 formats for the same pair of
teams and gender. Confirm the full itinerary independently. Include all
formats and only set tour_complete true on every linked series after the
tour ends. Each series still has its own complete flag and evidence checks.
Refresh with `python -m cricsheet_lakehouse.recaps` and inspect the daily
review. Held tours leave individual series available independently.

The tour includes one result per format. Match winners include tiebreakers.
Unplayed fixtures do not count as wins. Verify special competition rules
before use. Players with the same team and Cricsheet ID must rank in the
top three across both teams for the same metric in every series. Equal
totals share rank. Only positive regulation runs or wickets qualify.
No minimum appearance count applies. Each format retains its own totals.

Use `python -m cricsheet_lakehouse.recap_draft --tour "Tour name" --out data/social/tour-example`
for a ready tour. The default selects up to five cards in configuration
order with results first. Use --ranks to specify the selection. Verify
the complete evidence and obtain separate platform approvals as usual.

## Competition discovery and drawn Tests

Daily review finds named events active in the previous 30 days and includes
earlier unlinked matches for the same event, season, level and gender.
Formats remain separate. Unknown seasons stay within the 30-day window. Expand the section
to check for coverage gaps. Counts reflect the catalog only. Confirm the
itinerary independently before adding or closing a series.

A tour stays on hold if a linked match has another catalog fixture for
the same team pair, named competition, season, gender and level that is
absent from its linked series. This check can miss different event names
or unpublished matches. Review matching umbrella competitions manually.

For a confirmed drawn Test, set expected_result to draw and supply
result_url without expected_winner. A scorecard requires all recorded
regulation innings in order, two to four, including follow-ons. Check runs,
wickets and legal balls. The checker does not certify declarations or
forfeitures. A tie is distinct from a draw.

## Domestic and franchise tournament tracking

In the ignored recap-series.json, add a standalone entry with id, complete
and watch instead of fixtures. Start with complete false. Supply competition,
season, gender, format, scheduled (positive fixture count) and schedule_url
in watch. Use exact catalog names. Optionally provide include (both teams
must belong) or exclude (neither may belong) to separate divisions.
Refresh recaps after changes. Automatic selection uses club fixtures in
that edition through the current IST date. Overlapping selections fail.

For a verified championship match add watch.final with date, team, opponent,
expected_winner, HTTPS result_url and a regulation scorecard in batting order.
Confirm the final independently. Never infer a champion from points or the
last date. An absent, disputed or ambiguous final withholds the champion.
Check any schedule differences for postponements, cancellations or delayed
coverage. Only after reconciling the official fixture list, set verified_ids
inside watch to the exact match ID list and mark the edition complete.
Full review requires a confirmed champion, exact membership, the scheduled
count and ready records. Editions with unplayed games remain on hold under
this conservative rule. Individual match leads remain available.

For schedule gaps, add an optional fixture_checks list under watch. Each
entry needs an ISO date, team, opponent, HTTPS result_url and status
(played or abandoned_without_play). Use catalog team names. Daily review
checks date and unordered teams on refresh. A played fixture moves from
missing to recorded when data arrives. A record for an abandoned game
flags a conflict. Recheck the source before correcting the evidence.
These checks never supply deliveries or replace scorecard verification.

## Champion scoring windows

After fixture verification, pin watch.verified_hashes to a JSON object
mapping every verified match ID to its catalog SHA-256. Any membership or
hash change holds the recap until reviewed. Earlier configurations without
hashes still use the verified ID list.

Refresh the recap queue before daily review. For ready T20 tournaments
the first lead compares runs scored and conceded in overs 1–6 and 7–12.
Both teams must complete 12 six-ball overs. Require an outright win,
a scheduled 20 overs and a 20-over chase with no result method.
Exclude ties, Super Overs, adjusted targets and incomplete windows.
At least three eligible games are required. Review the sample and match
IDs in the daily chart before selecting a draft. The chart compares
cumulative scores after 12 overs, while each table row covers six overs.

## Five-over responses

Ready T20 tournaments use one pair of consecutive full overs per regulation
innings. Select the pair with most wickets, then fewest runs, then earliest
start. Require at least three wickets. Only count the response when the
next five overs were all completed with six legal balls each. Do not
substitute an earlier pair if the strongest pair was too late. Include
shortened matches and ties when those seven overs are complete. No Super
Overs. The comparison describes observed innings, including the selection
effect of requiring five more overs of play.

The daily review lists every eligible response. With at least three
eligible innings and one wicket-free response, the recap includes the
count and a highest-scoring wicket-free example. This measures wicket
preservation alone. The separate match recovery rule also requires 30
runs and a faster scoring rate.

Raw replay of the 2026/27 archives matched all 50 selected pairs.
WBBL had 26 pairs, 10 eligible responses and three without further loss.
ILT20 had 24 pairs, 11 eligible responses and two without further loss.

## First innings finishes

For ready T20 tournaments, compare runs added in overs 16–20 with the
median of other first innings in the same edition with exactly the same
wickets remaining after 15 overs. Require four or more other innings.
Exclude the featured innings from its median. The largest positive
difference supplies a review idea. Equal differences sort by match ID.

Require 20 complete six-ball overs, a standard 20-over target and no
result method adjustment. Exclude chases, early dismissals ending an
innings and shortened matches. Conditioning on surviving all 30 balls
means these figures describe full finishes only. They cannot establish
overall finishing ability. Team, venue and opposition may differ.

Archive checks for 2026/27 found 23 comparable WBBL innings out of 35
full innings and 25 out of 30 in ILT20. Expand the finishing section
in daily review for match IDs, peer counts, medians and differences.

## Chase pressure

For ready T20 tournaments, select standard 20-over chases still live
after 15 complete six-ball overs. Require the original target (first
innings plus one), an unadjusted result and a consistent regulation
score. Keep early finishes after the checkpoint. Exclude no-results,
revised targets and chases already settled by the checkpoint.

The daily review splits requirements at 50 runs off 30 balls (10 per
over) and wickets in hand at six. Ties remain in the denominator and
are shown separately, regardless of a Super Over. The draft uses the
entire 50+ group with at least four observations and one win. It features
the largest requirement successfully chased, breaking ties by match ID.
These are historical counts, not predictions.

Delivery replay across 77 games confirmed 34 eligible WBBL and 32 ILT20
chases in 2026/27. At 50+ required, WBBL had two wins, ten losses and
one tie. ILT20 had one win, fourteen losses and one tie.

## Chase contributions

Expand each chase group in the daily review for batting and bowling from
over 16 until the end of the regulation chase. Figures use registry IDs
and match-day names. Batting shows runs and balls faced excluding wides.
Bowling shows credited wickets, runs charged and legal deliveries.
Byes and leg byes are excluded from bowling runs. Run-outs do not
credit the bowler. Missing identities or inconsistent legal ball totals
suppress the player breakdown without removing the team result.

For games requiring 50 or more off 30, select two independent examples
when available. In successful chases, feature the most runs after 15 overs
among batters facing at least one ball, preferring fewer balls on ties.
In successful defences, feature the most credited wickets among bowlers
taking a wicket in at least six legal balls, then fewer runs conceded and
more legal balls. Match and player IDs break remaining ties. Regulation
ties are visible in review but excluded from both selections. The examples
describe the finishing phase only and do not estimate causal impact.

Archive replay for 2026/27 verified 263 WBBL and 231 ILT20 player lines
across 66 chases. Use the team equation and player numbers together.

## Repeated first innings finishes

The daily review lists batting and bowling in overs 16–20 for every full
first innings in the finishing sample, including those without enough
wicket-matched peers. Chases stay separate. Group by edition, registry
ID, team and role. Compare runs per ball faced with all other batters
combined, or runs charged per legal ball with all other bowlers combined.
Exclude the featured player from the teammate rate. Equal rates count
toward the denominator only.

These editorial thresholds require six balls each for player and teammates
combined per comparison, at least three qualifying matches and 24 player
balls in total. Draft candidates need a better rate in three or more games
and a strict majority. Select by count, then proportion, then player balls
and ID. Show one per role. Small samples and differing opponents or
over assignments limit interpretation. These are descriptive examples.

Archive checks for 2026/27 verified 283 WBBL and 250 ILT20 player lines.
The 192 comparisons cover 13 batting and 35 bowling samples. The same
player may qualify in both roles.

## On-demand insights

Run from the repository root with a populated local analytics catalog.
The research commands below return JSON to the terminal. They do not download data,
use the saved insight shortlist, change review history or render media.

```sh
python -m cricsheet_lakehouse.on_demand --competition IPL --player Kohli --metric runs --last-seasons 5
python -m cricsheet_lakehouse.on_demand --matchup India Australia --gender female --level international --format T20 --balls-per-over 6 --since 2024-01-01 --highlights
python -m cricsheet_lakehouse.on_demand --match-id 1543970
python -m cricsheet_lakehouse.on_demand --edition ILT20 --limit 3
```

Each call reads one consistent snapshot. New and corrected records appear
on the next call after local ingestion. Check latest_catalog_date and
catalog_lag_days as well as the selected scope's last match date. The
catalog date alone cannot establish fixture completeness. The default
cutoff excludes today in India. Use --as-of for an earlier scorecard cutoff.

Use one compatible format, gender, level and balls-per-over combination.
Player searches accept a unique name fragment or a registry ID. Use
--metric for aggregate figures or --highlights for individual performances.
Scorecard results describe recorded matches only, including partial seasons.
source_matches counts contributing matches for that candidate.

Use --matchup with two names for both teams' players in head-to-head
fixtures. Use --team with --opponent to report just the first team's
players. Competition shortcuts include IPL, WPL, WBBL, BBL, ILT20,
SMAT, the-hundred and the-hundred-women. Full names still work.

Use --edition alone with an ID in data/recap-series.json for a
verified series or tournament review. Exact IDs take priority. A short
name like ILT20 works when it uniquely identifies an edition before a
space. Ambiguous names return choices. This reruns membership and result
checks and returns no candidates on hold. Results sort by editorial score.
recap_rank is the underlying selection number for this snapshot. Refresh
and compare candidates before using the separate draft workflow, since
corrections can change ranks. Research does not check prior publication or
grant posting approval. The existing scheduled refresh and saved shortlist
remain separate from this command.


### Qualified T20 rate research

Use a named six-ball domestic or club T20 competition. For example, compare
the pooled IPL sample with one WPL season.

```powershell
python -m cricsheet_lakehouse.on_demand --competition IPL --metric strike_rate --limit 5
python -m cricsheet_lakehouse.on_demand --competition WPL --season 2025/26 --metric economy
```

These are editorial minimums for research. They do not establish official
award eligibility or completeness of the underlying matches.

| Metric | Denominator | Single season | Pooled | Better |
| --- | --- | ---: | ---: | --- |
| strike_rate | Balls faced | 100 | 500 | Higher |
| batting_average | Dismissals | 5 | 20 | Higher |
| economy | Legal deliveries | 60 | 300 | Lower |
| bowling_average | Wickets | 5 | 25 | Lower |
| bowling_strike_rate | Wickets | 5 | 25 | Lower |

Select a single season with `--season` or `--last-seasons 1`. All other
windows use pooled limits, including calendar years that may span editions.
Ranks compare exact ratios across qualified players before display rounding
and truncation. Player-specific queries keep minimums and omit rankings.
Read `scope.qualification` for the sample requirement and counts. An empty
result can indicate that nobody qualified. These results have no selection
key and cannot be exported. Existing specialist analyses retain their own
sample rules.

### Export one selected insight

Run a research query first. Choose the selection key printed alongside
one result. Repeat the same query with both --select and --out. For
example, in PowerShell, paste the chosen key at the prompt.

```powershell
python -m cricsheet_lakehouse.on_demand --competition IPL --player Kohli --last-seasons 5
$key = Read-Host "Selection key"
python -m cricsheet_lakehouse.on_demand --competition IPL --player Kohli --last-seasons 5 --select $key --out data/social/selected-01
```

Keep the original filters and limit. A result number or recap rank cannot
substitute for the key. The exporter repeats the query and checks the
selection and local source archives before rendering. A changed result,
a different cutoff or a missing candidate may require a new selection.
Use a new directory for each revision. Rendering needs Playwright and
a browser. Pass --brand-dir for an optional private theme.

Scorecard selections produce a single story in square and portrait
layouts with a shared caption and evidence. An edition selection uses
the recap exporter for a single slide, X text and Instagram caption.
Edition export requires a current local recap queue. Research works
without it. Preflight replays the selected evidence. Check text length,
wording and graphics separately for each platform before owner review.
Selection never records approval, schedules a post or publishes anything.

### Next-delivery responses

Run either query against a named six-ball T20 or IT20 competition.
The command reads matching local Cricsheet ZIP records on demand, checks
their catalog hashes and prints research only. Add --player with an ID or
unique name fragment to read just that player's matching appearances.
Team and matchup filters, dates and season windows work as for scorecards.

```sh
python -m cricsheet_lakehouse.on_demand --competition IPL --response dots
python -m cricsheet_lakehouse.on_demand --competition IPL --response boundaries
```

- Dots measures the same batter's next-delivery boundary rate after
  exactly three consecutive dots versus one. A dot requires zero total
  runs, no extras and no wicket. The bowler and batter must remain the same.
- Boundaries measures a bowler's next-delivery boundary concession rate
  after a batter boundary versus a non-boundary. The bowler must remain
  the same. The batter may change.

Both use consecutive recorded attempts within an over, including illegal
next attempts. Neither crosses overs or includes Super Overs. All-run
fours and sixes are excluded as boundaries. Counts are baseline attempts,
baseline boundaries, response attempts and response boundaries, in order.

Require at least 50 attempts and 10 distinct matches in each group.
Removing any single match must preserve the direction of the difference.
An empty list can mean insufficient observations or an unstable difference.
These comparisons describe associations. They do not adjust for field
settings, match phase or opponent quality. Use the same --select and --out
workflow only when a draft is wanted.

### Specialist research and storytelling export

`cricsheet_lakehouse.on_demand` also routes specialist analytics and A2.2
storytelling exports through dedicated subcommands:

```sh
python -m cricsheet_lakehouse.on_demand critical 1269693 --out data/social/a2-story-maxwell-1269693
python -m cricsheet_lakehouse.on_demand spells 1384439
python -m cricsheet_lakehouse.on_demand toss --level club --format T20 --gender male --competition "Indian Premier League"
python -m cricsheet_lakehouse.on_demand knockout --level international --format ODI --gender male --team India
python -m cricsheet_lakehouse.on_demand form --player-id <id> --level international --format Test --gender male
python -m cricsheet_lakehouse.on_demand locations <player_id> Test 2024-01-01 2025-01-01
python -m cricsheet_lakehouse.on_demand career "X thread on A vs B Test milestones" --evidence data/landmarks.json
```

- `critical` inspects or exports flagship/critical match stories (records,
  win-probability turning points, runs above expectation, phase surges and
  unbeaten 10-wicket chase finals) as A2.2 cards or threads with natural prose
  captions and full `preflight`/`approval` replay verification. Omit `--out`
  for read-only JSON research.
- `spells`, `toss`, `knockout`, `form`, `locations` and `career` return
  read-only JSON research and never record approval or publish.
- On Windows, **Open Review.cmd** runs `cricsheet_lakehouse.review --check --ideas data/fixture-week.json`.
  Pass `--day YYYY-MM-DD` to override the Ideas date; when today's shortlist is
  already saved under `data/idea-history/` and tomorrow has scheduled fixtures,
  review automatically advances Ideas to tomorrow.
