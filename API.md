# International and domestic analytics

Run from the project root after [incremental initialization](INCREMENTAL.md).
Only Python 3.11+ and the original archives are needed for this read model.

```sh
python -m cricsheet_lakehouse.catalog
python -m cricsheet_lakehouse.api
```

Open [competitions](http://127.0.0.1:8765/v1/competitions) locally.
Stop the foreground server with Ctrl+C. The CLI accepts --database and
--port. It binds only to 127.0.0.1. It is intended for local clients and
has no authentication, TLS or public hosting configuration.

The catalog reads the archive paths pinned by Silver and verifies each
payload against its expected SHA-256. A first build writes data/analytics.sqlite.
Subsequent runs replace only changed matches, including all their innings
and player contributions, in one SQLite transaction. A failed transaction
leaves the previous version intact. The daily job maintains this database
once initialized. Preserve all landing folders and do not reuse the database
with a different Silver baseline.

## Open Cricket Explorer

On Windows double-click **Open Explorer.cmd** in the project folder after
building the catalog. It opens a local browser tab on a free port. Keep the
console open and press Ctrl+C there to stop the server. On other platforms
use `python -m cricsheet_lakehouse.api --open` from the repository root.

- **Players** ranks contributors in the selected format. Choose a name to
  see the last 5, 10 or 20 matches with recorded contributions. A match
  with multiple innings counts once. Trends span all calendar years for
  the selected competition and format. Select Compare on two players to
  compare their filtered totals.
- **Find a player** looks across the catalog, ignoring the current filters.
  Search using a surname or the initials in Cricsheet records. Select a
  result to switch to its format, gender and level.
- **Teams** compares results between two teams. View matches opens their
  fixtures. Team names follow the source, so renamed teams remain distinct.
- **Matches** opens scorecards for individual games. Search by match ID
  across all filters or choose a fixture in the table. Batting and bowling
  figures are ordered by performance. Super overs are excluded.
- **Competitions** shows recorded match counts and links to fixtures.

The website reads the local database on demand. If the daily refresh changes
the snapshot during a session, reload the page. No web assets are downloaded.
The standalone IPL Explorer remains a separate snapshot with league tables
and a tournament winner card derived from each season's final.

### Additional endpoints

| Route | Behavior |
| --- | --- |
| /v1/scopes | Supported format, level, balls per over and gender combinations, counts and years |
| /v1/teams | Team records. Supply team and opponent together for head-to-head results. |
| /v1/figures | Recorded player contributions by innings. Requires match_id. |
| /v1/form | Most recent matches for player_id. Use limit for the form window. |
| /v1/knockout | Supply level, format, gender, balls_per_over and either player_id or team. Optional competition, year and team-only opponent. Returns one comparison with match counts, rates, thresholds and excluded stage counts. |
| /v1/toss | Supply level, gender, format (T20, IT20, ODI or ODM) and balls_per_over=6. Optional competition, year and minimum venue matches (5, 10 or 20, default 10). Fewer than 20 eligible matches returns no rows. The first row has a null venue and covers all qualifying matches. Venue rows follow in descending sample size. Rates and differences are fractions. |
| /v1/form-cycles | Rolling innings windows, newest first. Supply player_id, level, format, gender and balls_per_over. Optional competition, role (batting or bowling), window (5, 10 or 20, default 10) and as_of (exclusive completion date, YYYY-MM-DD, default today in India). Requires twice the window in qualifying innings or returns no rows. Prior comparisons exclude matches ending on or after the window start. Peer rates exclude the selected player. Bowling rates use six legal balls. |
| /v1/trends | Yearly totals for player_id, separated by format and category. |

Use q for a substring search of recorded player labels on /v1/players.
The matches endpoint accepts team and optional opponent. All endpoints
also accept balls_per_over. Comparisons are archive-based and may differ
from official records.

For a desktop and mobile browser regression with Edge installed, run
`uv run --no-project --with playwright python tests/explorer_smoke.py`
from the project root against the original catalog.

## Read-only HTTP interface

Each GET returns a JSON object with a Silver version and a rows array.
Use limit (1 to 500, default 50) and offset for pagination. Compare versions
between pages and restart pagination if the snapshot changes.

| Endpoint | Returned rows |
| --- | --- |
| [/v1/competitions](http://127.0.0.1:8765/v1/competitions?level=international) | Match counts by competition, level, match format, gender and balls per over |
| [/v1/matches](http://127.0.0.1:8765/v1/matches?competition=Big%20Bash%20League) | Match metadata and outcomes, newest first |
| [/v1/innings](http://127.0.0.1:8765/v1/innings?match_id=1152848) | Regulation scores, dismissals, legal balls and forfeitures |
| [/v1/bowling-spells](http://127.0.0.1:8765/v1/bowling-spells?match_id=1384439) | Supply match_id for a six-ball T20, IT20, ODI or ODM scorecard. Each row contains one regulation innings with spells and same-innings comparisons. |
| [/v1/players](http://127.0.0.1:8765/v1/players?level=international&format=ODI&player_id=ba607b88) | Batting, bowling and fielding totals by person, level, format, gender and balls per over |

Filters are exact matches for year (match start), season, competition, level,
format, gender, match_id and venue. Innings and players also accept team
and opponent. Players accept player_id and sort by runs, wickets, catches,
stumpings, legal_balls or run_outs. Values in queries must be URL encoded.
Unknown filters, repeated parameters or invalid pagination return HTTP 400.

## Interpretation

### Win rates and sample sizes

The toss report includes `toss_win_rate_ci95`, `chose_bat_win_rate_ci95`,
`chose_field_win_rate_ci95` and `chase_win_rate_ci95`. Team stage reports
include `win_rate_ci95` for each stage. Each field contains the lower and
upper 95% Wilson bounds as fractions, or null when there are no observations.
Decision splits use only matches with that decision. Team stage rates use
decisive matches. These intervals describe individual rates. They assume
independent results and may understate uncertainty when teams or venues
repeat. They do not establish a causal advantage or measure uncertainty
in a difference between rates.

Explorer flags samples below 20 matches for toss and stage results, below
10 innings for form windows or peer groups, and below 12 legal balls for
individual spells. These display rules leave the eligibility criteria
unchanged. Form rows include `prior_self_innings` even when there are too
few prior innings to show a rate. Adjacent windows share observations.

### Bowling spells

Open a limited-overs scorecard and select **View bowling spells**. The local
server looks for `*/source.zip` under the database's sibling `landing`
directory. For a separate historical catalog, pass `--landing data/landing`
to the API command. Missing or mismatched archives and innings totals that
fail reconciliation return HTTP 503 for this endpoint. Other scorecard
features still use the catalog.

Overs are numbered from one. Runs charged exclude byes and leg byes.
The required rate at exit reflects the entire match passage, including
overs from other bowlers. For shortened or interrupted innings, recorded
targets may differ from the targets known at the time. Comparisons are
omitted for those innings.

Within an innings, compare bowlers entering with similar wickets in hand
and either a similar required rate or the same phase. Each comparison
combines that bowler's spells in the group and requires at least 12 legal
balls from the bowler and 24 from others. Savings equal peer economy minus
bowler economy. These are descriptive differences.

### Scorecard conventions

The 2008-2026 IPL regression is one subset. The broader historical catalog
contains 11,008 international and 12,637 club matches after excluding void
match 1473495. Counts describe archive coverage. Do not present them as
official complete career figures. Names and competitions use source labels,
including spelling and sponsorship changes. Use player_id for identity.
A player may appear under several labels. The API returns one representative
label per group. Missing event names remain null.

The catalog excludes super overs. A tie can have an eliminator winner.
Forfeited innings have a null score. Extras count toward the team score.
Bowler charges include runs off the bat, wides and no-balls. Economy uses
the source balls per over, including five-ball sets. Strike rate excludes
wides. Shared run-outs count once for each named contributor. Figures cover
recorded participants and include substitutes where the source gives a name.
The IPL-specific [dashboard](LIVE.md) continues to use its own franchise
aliases and league adjustments.

For historical regression, use the [version-zero catalog](#historical-regression-after-daily-updates)
with `python -m unittest discover -s tests -p test_catalog.py`.
See the [scorecard references](FORMAT_TESTS.md).
The synthetic suite checks archive rollback, replay, corrections and HTTP errors.

## Batting matchups and scoring progression

Run `python -m cricsheet_lakehouse.catalog` once after upgrading from v0.3.0.
The first refresh backfills existing matches from the original local archives.
Restart the API and reload Explorer.

- Open a player profile and filter batting matchups by bowler name. The table shows
  the 15 most frequently faced matching bowlers under the active filters.
  `/v1/matchups?batter_id=ba607b88&competition=Indian%20Premier%20League`
  accepts an optional `bowler_id`. Runs exclude extras. Balls faced exclude wides
  and include no-balls. Dismissals exclude run-outs and other uncredited wickets.
- Open a scorecard and move the slider to inspect each recorded over, including
  a partial final over. `/v1/progression?match_id=1384439` returns cumulative runs,
  wickets and legal balls by innings and one-based over number. Post-innings
  penalties appear only in final totals. Both endpoints exclude Super Overs
  and support limit and offset.

## Player splits and partnerships

Refresh the catalog after upgrading and restart Explorer. The first refresh
rebuilds the new tables from local archives. Filters follow the player profile.

- `/v1/venues?player_id=ba607b88` groups by exact source venue name. Alternate
  spellings remain separate. Expand Venue records to search.
- `/v1/phases?player_id=ba607b88` uses phases 1, 2 and 3 for opening, middle
  and death overs. Six-ball T20 and IT20 use overs 1-6, 7-15 and 16 onward.
  ODI and ODM use 1-10, 11-40 and 41 onward. These fixed bands do not adjust
  to rain or competition-specific fielding restrictions. Other formats are omitted.
- `/v1/partnerships?match_id=1384439` lists consecutive batting pairs by innings.
  A change of partner starts a new stand. Strike rotation preserves the stand.
  Totals include delivery extras and exclude separate innings penalties and Super Overs.

## Records, milestones and chasing

- Records shows the top 20 individual innings under the active filters. Select
  a date for the scorecard. Use `/v1/records?kind=batting` or `kind=bowling`.
  Ties favor fewer balls for equal scores and fewer runs conceded for equal wickets.
- Player profiles use `/v1/opponents` and `/v1/consistency` with a required
  player_id. Thresholds overlap. A century also counts toward 30+ and 50+.
  Batting includes not-outs and excludes DNB. Bowling counts innings with
  a legal ball, a run charged or a credited wicket.
- Teams uses `/v1/chases` for T20, IT20, ODI and ODM. Each row groups by
  chasing team, venue and scope. The team and opponent filters select the
  fixture regardless of batting order. Both scores and a regulation winner
  are required. Revised targets count, ties and no-results do not. First
  innings averages use the same games and do not represent adjusted targets.

Set `CATALOG_DB` to the [version-zero catalog](#historical-regression-after-daily-updates) and run
`python -m unittest discover -s tests -p test_catalog.py` to check phase totals
by player, overall matchup totals and partnership legal balls per innings.

## Scoring pace vs teammates

Open a batter's profile in a supported six-ball limited-overs format. Below
the matchups, change the minimum teammate balls from 6 to 12 to test how
sensitive the result is to short samples. Reset filters restores the initial
scope, ranking and selections while keeping the current tab.

`/v1/tempo?player_id=ba607b88&competition=Indian%20Premier%20League&min_peer_balls=6`

For each innings and fixed phase where the batter faced a ball, pool all other
batters in that same innings and phase. Exclude the sample if they faced fewer
than the chosen minimum. For a batter scoring R off B, with teammates scoring
T off C, the gap is 100 times sum(R - B*T/C) divided by sum(B). Thus an
innings where the batter faced 20 balls has twice the weight of one with 10.
Rates are rounded independently. A null gap means no eligible sample.
The API exposes included and total innings and balls. It excludes Super Overs,
wides from balls faced and extras from runs. See [analytics review](REVIEW.md).

## Recovery after a wicket over

Select Insights and a team. Compare scoring and the frequency of losing
at least one more wicket. The scorecard dates open the underlying innings.

`/v1/recovery?level=club&format=T20&gender=male&balls_per_over=6&competition=Indian%20Premier%20League`

Required scope fields are level, format, gender and balls_per_over. Optional
filters include competition, year, team and minimum (3 or 5). Use
`view=evidence` for matched windows. Standard pagination applies.

* Only first innings in six-ball T20, IT20, ODI or ODM games qualify. The
  trigger is a complete over with one or more wickets, ending with 1-9 down,
  through over 18 or 48. The window starts at the next over boundary.
* Include two consecutive complete overs, or a ten-wicket finish inside
  them. Exclude incomplete windows for other reasons. Count delivery runs
  including extras. The wicket over itself contributes no runs to the result.
* Compare with complete wicketless trigger overs at exactly the same over
  number and wickets down in the same calendar year, competition and scope.
  Unnamed competitions share a pool. Team selection limits the events only.
* Average controls separately for each event, then weight matched events
  equally. The summary reports eligible windows, matched windows, distinct
  matches, average runs, baseline runs, gap, and frequencies another and risk
  (observed and baseline, from 0 to 1).
* Multiple windows can overlap and reuse controls. Shortened games, venue,
  team strength and batter identity can affect comparisons. Avoid causal or
  predictive interpretations. Counts are windows, not independent games.

## Batting acceleration

After upgrading, run `python -m cricsheet_lakehouse.catalog` once to populate
the new intervals from the pinned match archives. Allow the rebuild to
finish before reopening Explorer. Restart the local server and select a
batter under Players. The chart sits below batting matchups.

`/v1/acceleration?player_id=ba607b88&competition=Indian%20Premier%20League&minimum=31`

Each interval starts at ball 1, 6, 11, 21 or 31 of the individual batter's
innings. The final interval includes all remaining balls. Count no-balls,
exclude wides and Super Overs, and use runs off the bat. Each strike rate is
100 times total runs divided by total balls in the interval. Rates weight
balls equally, so longer stays carry more weight in the last interval.

With all innings, a batter who faced seven balls contributes five to the
first interval and two to the second. The chart also lets you restrict the
entire series to innings of at least 31 balls. The API accepts minimum lengths
of 1 (default), 10, 20, 30 and 31. The longer sample selects innings where the
batter stayed in long enough. It cannot predict how a short innings would
have unfolded.

| IPL snapshot, V Kohli | All innings reaching interval | SR | SR in the same 100 innings of 31+ balls |
| --- | ---: | ---: | ---: |
| 1-5 | 275 | 109.50 | 116.40 |
| 6-10 | 243 | 133.80 | 141.80 |
| 11-20 | 209 | 130.59 | 132.10 |
| 21-30 | 144 | 128.01 | 126.40 |
| 31+ | 100 | 169.78 | 169.78 |

These numbers were checked separately by slicing individual innings in
the source ZIP. The increase after ball 30 persists in the fixed cohort.
It may partly reflect when in the team innings those balls were faced.

<a id="historical-browser-regression-after-daily-updates"></a>

## Historical regression after daily updates

Set `CATALOG_DB` to a version-zero SQLite catalog built with the current
schema for both catalog and browser tests. The working catalog can move
past the historical assertions after a daily refresh. For example, version
zero contains 668 Big Bash League matches. The first update added matches
`1545504` and `1545505`, bringing the total to 670. Use the same isolated
[replay](REPLAY.md) for all tests. Build reference Gold tables using its
incremental directory so that their manifest roots remain at version zero.

```powershell
$env:CATALOG_DB = 'data/reproduction/analytics.sqlite'
python -m unittest discover -s tests -p test_catalog.py
uv run --no-project --with playwright python tests/explorer_smoke.py
```

This variable selects test inputs only. The application continues to use
its own database path. Keep the historical fixtures unchanged during tests.

## Chase pressure

After upgrading from v0.4.0, stop Explorer and run
`python -m cricsheet_lakehouse.catalog` once. Keep the original archives
available. Schema versions 3 and 4 backfill targets and batter pressure for unchanged matches
without rebuilding figures. New or revised matches still receive a full
refresh. Restart Explorer and choose **Insights > Chase pressure**.

`/v1/pressure?format=T20&competition=Indian%20Premier%20League&remaining=5`

The format is required (T20, IT20, ODI or ODM). Only six-ball overs qualify.
Choose 2, 5 (default) or 10 overs remaining. Use team for the chasing side,
opponent for the defending side and the usual match filters and pagination.
Each row contains either the match exclusion reason or the runs needed,
required rate and regulation win flag. For an unfiltered download page
through all rows before aggregating. The interface shows the qualifying
count for the global selection before team and wicket filters.

For a standard T20 with five overs left, use the score after over 15 and
verify 90 legal balls have been bowled. Divide target minus score by five.
For one-day cricket use the same approach after over 45. Group by the exact
rate before rounding. The last band includes exactly 12. A chase must still
be in progress. Each match contributes at most once per checkpoint.

Exclude ties, no-results, special methods including D/L, missing inputs,
nonstandard lengths, targets inconsistent with the first score plus one,
inconsistent winners, completed or missing checkpoints and irregular ball
counts. The final target alone cannot tell us when a revision took effect.
Earlier aggregate chase statistics have a different denominator.

### IPL regression, five overs remaining

Of 1,242 matches, 1,103 qualified. Exclusions were 24 ties or no-results,
23 special methods, 10 nonstandard lengths, 79 finished or missing
checkpoints and three irregular ball counts. At least 60 runs were needed
in 421 cases. Teams won 52. With 1-3, 4-6 and 7-10 wickets in hand the
respective counts were 1/84, 24/258 and 27/79. These historical frequencies
include different exact targets, team strengths and conditions. They do
not estimate the causal effect of preserving wickets or predict a live result.

## Batter pressure

Refresh the catalog (`python -m cricsheet_lakehouse.catalog`, schema 5+ / current schema 9) as described under Chase pressure. In
**Insights > Batter pressure**, choose a required rate and minimum balls
faced. Select a name to see all observed bands, including smaller samples.

`/v1/batter-pressure?format=T20&competition=Indian%20Premier%20League&player_id=ba607b88`

Use T20, IT20, ODI or ODM. Optional band lower bounds are 0, 6, 8, 10
and 12, inclusive up to the next bound, with no ceiling for 12. The
optional minimum applies to balls faced per player and band (default 0).
Results sort by band and then balls faced descending.

Only standard regulation wins with matching targets and results qualify.
Unlike team checkpoints this covers the entire chase. Exclude inconsistent
over starts and deliveries after the legal limit or target. Before each ball,
divide six times the runs still needed by legal balls remaining, without
rounding. Include pre-innings penalties in the starting score. All team
runs reduce the requirement. Neither wides nor no-balls consume legal balls.

Strike rate uses batter runs and balls faced, including no-balls and excluding
wides. Outs per 100 balls uses dismissals of the striker, including on wides,
excluding retired hurt and non-striker run outs. Both rates are null without
balls faced. Innings count appearances on strike in each band, including
wides. One innings can contribute to several bands. Comparing these rates
does not control for wickets, opposition or stage of the chase.

## Local IPL discovery

From a checkout with a refreshed local catalog (schema 5+ / current schema 9), run either command locally.

```sh
python -m cricsheet_lakehouse.discover
python -m cricsheet_lakehouse.discover --minimum 200 --limit 5 --json
```

Use `--db` for a different SQLite snapshot. The command opens a read-only
transaction and prints candidates for human review. No content is posted.

Compare the same IPL batter at 12+ required runs per over against 8 to
under 10 using [batter pressure](#batter-pressure). Each band requires
100 balls by default and ten innings with a ball faced. Recompute the
strike rate difference after removing each contributing match from both
bands. Drop comparisons that cross or touch zero at two decimals. Rank by
the smallest absolute difference across those removals, breaking ties by
stable candidate ID. Calculate differences before rounding rates.

JSON includes coverage, catalog version, dismissals, match IDs, source
hashes and band totals. Each player appears once. Duplicate match-band
records for a player stop the run. The stable ID identifies the comparison
across reruns. Review history is separate from publication or approval.

### Avoid repeating stories

Run `python -m cricsheet_lakehouse.discover --fresh --limit 5` to preview
unreviewed stories. Previewing does not create a history file. To record
one decision, replace KEY below with the displayed key, including the part
after @. Keep the same minimum and catalog options.

```sh
python -m cricsheet_lakehouse.discover --reviewed KEY --fresh --limit 5
```

The key includes a fingerprint of contributing match IDs and source hashes.
If those inputs change before review, refresh the preview. Once reviewed,
the player and comparison stay excluded from fresh results even when new
matches arrive. Omit `--fresh` to see them again. Filtering happens before
the limit. The optional archive check applies to the returned shortlist.

The local history defaults to `data/story-reviews.sqlite`. Use
`--history PATH` for a separate queue. Repeating a decision is harmless.
No post is approved or sent by this command.

The range measures sensitivity to a single match. It is not a confidence
interval. Innings stage, wickets remaining and opposition may differ.
Use these comparisons as leads for investigation, never as evidence that
pressure caused a player to improve.

### Match the over and wickets in hand

Run `python -m cricsheet_lakehouse.discover --archive path/to/source.zip --limit 100 --json`.
Repeat `--archive` for incremental ZIPs. The tool verifies each contributing
match against its catalog SHA-256 and reconciles band totals. Missing or
changed records stop the comparison. The original ranking and limit apply
before this optional check.

Within each batter, group deliveries by over number and wickets remaining
before the delivery. Use only groups with balls faced in both bands. Weight
both strike rates in each group by the smaller ball count and average them
using those weights. Overlap weight is their sum, not a count of paired
deliveries. Calculate the difference before rounding. No overlap gives null.

Recompute groups and weights after removing each match. Flag low overlap
below the selected minimum, a change of direction, a zero gap, or loss of
all overlap. The initial ten-innings rule applies before matching. These
checks leave differences in venue, opposition, season and ball within the
over unresolved. The output is descriptive.

### Next-delivery boundary rates

Run either topic with the source ZIPs covering the catalog's IPL fixtures.
Repeat `--archive` for revisions. A missing or mismatched match stops the run.

```sh
python -m cricsheet_lakehouse.discover --topic dots --archive path/to/source.zip --fresh
python -m cricsheet_lakehouse.discover --topic boundaries --archive path/to/source.zip --json
```

Both topics use all available regulation innings, including shortened
matches. A response is the immediately following recorded delivery by
the same bowler within the over. Wides and no-balls count as attempts.
Only fours and sixes off the bat count as boundaries. Exclude runs marked
non-boundary. Nothing carries across an over or into a Super Over.

- **dots** compares the same striker after exactly one versus exactly
  three consecutive scoreless deliveries without wickets or extras.
  A longer streak contributes at each checkpoint once.
- **boundaries** compares a bowler after a non-boundary versus after
  conceding a boundary. A change of striker is allowed.

Require 50 attempts per group by default (override with `--minimum`) and
at least ten matches per group. Subtract the baseline percentage from the
response percentage before rounding. Remove each match in turn, drop
comparisons that reach zero or reverse direction at two decimals, and
rank by smallest absolute remaining gap. JSON records the count order and
per-match totals. Review keys are separate for each topic.

The samples overlap. Three dots require a later delivery within the over.
Match stage, wickets, opposition and delivery position may differ between
groups. A boundary rate alone does not measure total scoring or recovery.
Treat these as descriptive leads for review.

### Boundary dependency and strike rotation

Use the IPL source archives as above. Both topics support review history,
`--fresh`, `--json` and `--limit`.

```sh
python -m cricsheet_lakehouse.discover --topic dependency --archive path/to/source.zip
python -m cricsheet_lakehouse.discover --topic rotation --archive path/to/source.zip
```

**Dependency** divides runs from genuine fours and sixes by all batter
runs. Runs marked non-boundary count only toward total runs. The minimum
is 500 balls faced, excluding wides and including no-balls. A high share
describes scoring style. It cannot establish reliance on boundaries to win.

**Rotation** divides observed swaps of striker and non-striker by eligible
deliveries. Require a non-boundary delivery without extras or wickets and
the same distinct pair on the next recorded delivery in that over. Count
a swap only when the pair reverses. Dots and twos usually stay in the
denominator. The minimum is 500 eligible deliveries. Over endings and
changes of partner are excluded. This measure does not count missed singles.

Both use regulation innings and at least ten matches with qualifying
observations. Change the sample threshold with `--minimum`. Rank by the
lowest rate after removing each match in turn, then by full rate and
stable ID. Exclude undefined rates. Percentages pool observations across
matches. JSON includes match counts and source hashes. The leave-one-out
range measures sensitivity to one match. Phase, role and era can differ.

### First-innings collapse and recovery

Run `python -m cricsheet_lakehouse.discover --topic collapse --archive path/to/source.zip`.
Repeat the archive option for revisions. Use `--json` for coverage, match
IDs, source hashes, wicket positions and recovery totals. Review history
works as for other discovery topics.

Use the first innings only to avoid truncation by a successful chase.
Require 20 scheduled overs, a second regulation innings with a 20-over
target and no special result method. This is a descriptive definition.

- Take the first cluster of three wickets in any 12 consecutive legal-ball
  positions. Position is one plus the legal deliveries already completed.
  Wides and no-balls can carry wickets without consuming a position.
  Exclude retired hurt and retired not out. Count one cluster per innings.
- After the triggering delivery, require at least 12 team runs from the
  next 12 legal balls without another wicket. Include intervening extras.
  An early all-out fails. Report triggers after 108 legal balls as late
  and other truncated windows as incomplete. Neither enters the rate.
- Combine franchise aliases as in team standings. Rank by the lowest
  recovery percentage after removing each assessed match in turn, then
  by assessed sample size. Require ten assessed innings per team by
  default (override with `--minimum`, floor two).

The measure captures short-term scoring and wicket preservation. It
does not adjust for era, opposition, innings stage or wickets remaining.
The sensitivity range is not a confidence interval.

### Finishing under pressure

Run `python -m cricsheet_lakehouse.discover --topic finishing --archive path/to/source.zip`.
Use a refreshed local catalog (schema 5+ / current schema 9) and repeat the archive option for revisions.
Review history and JSON match evidence are available as for other topics.

Use [standard chases](#batter-pressure) and only deliveries in overs 19
and 20 with at least 12 runs per over required immediately before the
delivery. A chase can enter and leave this group several times. Include
batter runs and striker dismissals on qualifying deliveries. Wides do not
count as balls faced. No-balls do. Team wins and match counts cover games
with at least one qualifying ball faced, even if the player was dismissed.
Multiple batters can share the same team win.

Require ten such matches and 50 qualifying balls by default. Use
`--minimum 100` to check a larger sample. Rank by the lowest pooled
strike rate after excluding each match in turn, breaking ties by more
balls faced and then stable ID. The range measures sensitivity to one
match. It does not establish who caused a win or account for differences
in wickets remaining, target difficulty, opposition or batting partners.

### Team scoring share

Run `python -m cricsheet_lakehouse.discover --topic team-share --fresh`.
This topic reads the local catalog directly. Use `--json` to see match
IDs, source hashes, innings totals and individual contributions.

For each IPL franchise and season, identify the highest run scorer by
player ID and retain ties. Divide that batter's runs by the team's full
regulation runs, including extras, penalties, playoffs and innings the
player missed. Exclude Super Overs, forfeits and empty innings. Combine
franchise aliases using the team standings mappings. Require ten team
innings by default (override with `--minimum`, floor two).

Remove one match at a time from both totals, keeping the original batter
fixed. Rank by lowest remaining share, then full share. Skip undefined
ratios. This describes scoring concentration. Batting order, appearances
and team totals affect the share. It cannot establish how the team would
perform without the player.

## Editorial shortlist

Run from a checkout with a refreshed catalog and the source ZIPs covering
the IPL matches. Repeat `--archive` for updates.

```sh
python -m cricsheet_lakehouse.editorial --archive path/to/source.zip
python -m cricsheet_lakehouse.editorial --archive path/to/source.zip --limit 12 --json
```

The default queue previews eight stories. JSON includes topic coverage,
score components, sample units, sensitivity checks, match evidence and
review keys. The command reads the catalog and local review history. It
does not record decisions or publish content.

1. Run the eight discovery topics at their default thresholds. For
   pressure, require stable matched direction and at least 100 overlap
   weight. Rank those stories by smallest absolute matched gap across
   single-match removals. Other topics use their discovery ranking.
2. Assign 80 points to first place within a topic, decreasing linearly to
   zero for last place. A sole candidate gets 80. Add 10 points at the
   sample minimum, rising proportionally to 20 at twice that minimum.
   For two-group response topics use the smaller group. These weights
   are editorial choices. They do not measure statistical significance
   or predict audience engagement.
3. Exclude reviewed IDs after scoring. Sort by total points, breaking ties
   by better topic rank then story ID. Take one per topic per pass. Skip
   repeated player IDs and featured teams across the entire list. A
   team-share pick occupies both slots. Player-only stories do not reserve
   franchises. The queue can be shorter than requested.

To record a decision, replace TOPIC and KEY with the displayed values.
Use the same `--db` and `--history` paths if customized. See
[review history](#avoid-repeating-stories) for details.

```sh
python -m cricsheet_lakehouse.discover --topic TOPIC --archive path/to/source.zip --reviewed KEY --fresh --limit 1
```
