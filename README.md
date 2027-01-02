# Cricsheet Lakehouse

[![Offline tests](https://github.com/Kchmouli/cricsheet-lakehouse/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Kchmouli/cricsheet-lakehouse/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/Kchmouli/cricsheet-lakehouse)](https://github.com/Kchmouli/cricsheet-lakehouse/releases/latest)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

Independent community project for reproducible cricket analytics.
The pipeline builds [16 Silver tables](SILVER.md) from a validated
local snapshot. Landing uses only the Python 3.11+ standard library.

**Start here** · [Current scope and holds](PROJECT_STATUS.md) ·
[Development and CI](CONTRIBUTING.md) · [Local operations](OPERATIONS.md) ·
[WPL editorial review](CAMPAIGN_LIBRARY.md) · [Owner checklist](LAUNCH.md)

The WPL 2027 campaign uses historical evidence through 2026. Reproducible
code lives here. Populated calendars, media, archives and owner decisions
remain in the private workspace.

[On-demand insights](OPERATIONS.md#on-demand-insights) queries the latest
local catalog (schema 9) for player, match, competition and specialist research
(`critical`, `spells`, `toss`, `knockout`, `form`, `locations`, `career`)
without saving drafts unless explicitly exported.

**[Cricket coverage and contextual drafts](COVERAGE.md)** lists available formats,
source gaps and local player, team and tournament filters.

**[T20 story discovery](COVERAGE.md#advanced-t20-discovery)** ranks local story
ideas across eight topics. The default is IPL. Use `--competition` to select a named six-ball T20 event. With a refreshed local catalog (schema 9) and the original
Cricsheet ZIPs, run the command below. Repeat `--archive` for revised
matches. Add `--json` to inspect samples and match evidence.

```sh
python -m cricsheet_lakehouse.editorial --archive path/to/source.zip
```

**[Critical insights and review desk](STORYTELLING.md#critical-insights-and-storytelling-export)**
pairs expected-runs (`xRuns`) impact, held-out calibrated win-probability turning
points, repeat phase patterns and toss/knockout/form splits with local A2.2
storytelling exports (`python -m cricsheet_lakehouse.on_demand critical <match_id> --out <dir>`).
Double-click **Open Review.cmd** on Windows to refresh the local review page
with ranked `Ideas` and `To review` drafts.

**[Cricket Explorer](API.md#open-cricket-explorer)** covers international and domestic matches,
including [bowling spells](API.md#bowling-spells), toss advantage, knockout splits,
rolling form cycles and 95% Wilson intervals.
Build or refresh the catalog (`python -m cricsheet_lakehouse.catalog`), then double-click
**Open Explorer.cmd** on Windows or run `python -m cricsheet_lakehouse.api --open`.

[Open the IPL Explorer guide](LIVE.md) for incremental Gold, venue and
opposition splits, batting order, phase matchups and offline dashboards.

[International and domestic API](API.md) | [Operations guide](OPERATIONS.md) | [Storytelling](STORYTELLING.md) | [Analytics audit](ANALYTICS_AUDIT.md) | [Research and ranking audit](RESEARCH_AUDIT.md) | [Launch checklist](LAUNCH.md)

[Daily jobs](OPERATIONS.md#windows-schedule) | [Docker](OPERATIONS.md#docker) | [Reproduce the December 2026 baseline](REPLAY.md) | [Batting acceleration](API.md#batting-acceleration) | [Historical regression](CONTRIBUTING.md)

[Release notes and upgrade instructions](CHANGELOG.md)

## Architecture

```mermaid
flowchart TD
    Feed["Cricsheet ZIP or local replay"] --> Landing["Landing: ZIP and manifest"]
    Landing --> Bronze["Bronze: raw_matches in Delta"]
    Registers["Cricsheet register CSVs"] --> Silver
    Bronze --> Silver["Silver: 16 linked tables"]
    Silver --> Accepted["Validated baseline"]
    Accepted --> Snapshot["Committed snapshot"]
    Landing -->|Recent archive| Batch["Validate revisions and replace changed matches"]
    Batch --> Snapshot
    Snapshot --> Live["Incremental Gold match facts"]
    Live --> Explorer["IPL Explorer: local HTML and CSV"]
    Snapshot --> Player["Gold: IPL batting, bowling and fielding"]
    Snapshot --> Team["Gold: team results and league points"]
    Reports["Sourced washouts"] --> Team
    Team --> Rates["Net run rate and standings"]
    Snapshot -->|Pinned innings and deliveries| Rates
```

Start with a full archive and the [Silver build](SILVER.md). The
[incremental loader](INCREMENTAL.md) pins the baseline, then publishes
validated batches under a local commit version. Gold readers combine the
baseline and the batches for one version. Refresh [incremental Gold](LIVE.md) after Silver changes.
The standings calculation uses the version recorded in the team manifest.

The standard library handles landing. The local transformation pipeline
uses PySpark and Delta Lake. Downloaded archives and generated tables live
under `data/` and stay outside Git.

[Contributing](CONTRIBUTING.md) | [Historical checks](BRONZE_VALIDATION.md) | [IPL validation](IPL_VALIDATION.md)

## Run from the repository root

```powershell
uv run --no-project python -m unittest discover -s tests -v
uv run --no-project python -m cricsheet_lakehouse --feed added-7
uv run --no-project python -m cricsheet_lakehouse --help
```

With a working Python installation, use python directly in place of
`uv run --no-project python`. To replay a ZIP offline, pass
`--archive path/to/source.zip`. Choose a separate output directory with
`--root path/to/landing`.

Use `full` for the initial historical snapshot and periodic reconciliation.
The default `added-7` captures recently published matches. Both added and
played windows support 2, 7 and 30 days. Played windows can miss late
publications. A recent feed does not guarantee all historical corrections.

## Run contract

Each successful run creates a new directory under data/landing with
source.zip and manifest.json. Ignore temporary .stage- directories.
The ZIP preserves source notices. The manifest records the origin, run time,
archive checksum and each match's ID, revision, format version and SHA-256.
Local replay records the absolute input URI. Keep manifests private if
they contain sensitive paths. The data directory is excluded from Git.

The reader checks numeric and wi_-prefixed JSON filenames, basic metadata and match info.
It rejects unexpected entries, duplicate IDs and match files above 32 MiB.
An empty recent ZIP is allowed. An empty full download fails.
Replays produce separate snapshots, so monitor local disk usage.
The landing command alone has no retention policy or schedule.
See [daily refresh, monitoring and Docker](OPERATIONS.md) for automation.

## Local Bronze with Spark and Delta

Use Python 3.13, uv and a full JDK 21. Set JAVA_HOME or place a JDK
under .venv/java after setting up Python. Run from the repository root.
On Windows, dot-source the setup script in each new PowerShell session.
It verifies the Maven jars and compiles LocalContext.java for local file IO
using [GlobalMentor's adapter](https://github.com/globalmentor/hadoop-bare-naked-local-fs).

```powershell
uv sync --extra spark
. .\setup-spark.ps1
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.bronze data/landing/<run-id>
```

Replace <run-id> with the directory printed by the landing command.
On Linux use the same uv sync, then run the Python modules with
.venv/bin/python. Spark resolves Delta via Maven on first startup.
Set TEST_SPARK=1 to include the integration test.

The loader verifies the source and manifest and writes data/bronze/raw_matches.
Use one writer at a time. The table retains current records by match ID.
Same-version newer revisions replace old records. Older and identical inputs
are skipped. Conflicts, unsupported formats and transitions between 1.2.0 and
1.3.0 halt the entire run for review. Keep landing archives for replay.
The loader collects match metadata on the driver and stages changed payloads
in a temporary JSON Lines file. Allow space for an uncompressed feed.

Windows may log a missing winutils warning and a failed Delta checksum
sidecar write. The local test verified the transaction log, restart, merge
and payload hashes. This profile is for local development only.

## Data source

Match data provided by [Cricsheet](https://cricsheet.org/downloads/).
See [Cricsheet licensing](https://cricsheet.org/licensing/) for the Open Data
Commons Attribution License applicable to JSON and register data.
Preserve archive notices. The validation reports cite additional sources.

## Software license

The original software in this repository is licensed under the
[Apache License, Version 2.0](LICENSE). Cricsheet data, third-party
reference materials and dependencies retain their respective licenses.



## Reproduce the full snapshot checks

From the configured Spark shell, set $run to a full landing run directory.
Use a separate target for each historical snapshot. The audit compares the
entire table with that archive, so a seven-day run is unsuitable as input.

```powershell
. .\setup-spark.ps1
$run = 'data/landing/20261220T120724Z-af0cd78a29e24167baa37e3137b37f38'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.bronze $run --target data/bronze/historical
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.audit $run data/bronze/historical --report data/reconciliation.json
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.profile $run
```

The audit exits nonzero for an empty snapshot or any discrepancy.
The source profiler prints a JSON inventory with example IDs for Silver tests.

## IPL batting regression checks

The [official IPL batting table](https://www.iplt20.com/players/3c2267a5-45fa-4fac-8a29-9b78947f5f6c/virat-kohli/stats)
provided the numeric reference in tests/kohli_ipl.csv through 2026, retrieved
20 December 2026. Cricsheet provides the source deliveries. Run from the
repository root after Windows Spark setup.

```powershell
$env:IPL_RUN = 'data/landing/20261220T120724Z-af0cd78a29e24167baa37e3137b37f38'
$env:IPL_DELTA = 'data/bronze/historical'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.stats $env:IPL_RUN
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_stats.py -v
```

The CLI lists raw differences. Tests compare the archive and Delta independently
with 19 calendar years and the career row. The six batting measures are batter
runs, balls faced, hundreds, fifties, fours and sixes. The checks use registry
ID ba607b88, exclude super overs, count no-balls faced, exclude wides and
respect non-boundary flags. Match 1473495 is the voided 2025 fixture.

The seventh measure is appearances. Cricsheet gives 15 in 2012 and 282
overall, while the IPL lists 16 and 283. The [IPL report for match 34](https://www.iplt20.com/news/article/report-match-34-rcb-v-csk)
confirms Kohli attended the toss on 25 April 2012 before rain prevented play.
The archive lacks that fixture. The tests allow only these exact differences
or agreement. An official participation layer would require separate fixtures
for games with no deliveries. The raw data is left unchanged.

See [the seven-player IPL validation report](IPL_VALIDATION.md) for additional batting and bowling checks and unresolved differences.

See [scorecard validation](SCORECARD_VALIDATION.md) for external fixture checks and the historical innings reconciliation.

See [format and exception checks](FORMAT_TESTS.md) for international, domestic and tie-break fixtures.




See [incremental Silver](INCREMENTAL.md) for applying recent archives and reading a consistent snapshot.

## Gold IPL batting

After [incremental initialization](INCREMENTAL.md), run from the project root.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.gold --validate
```

Each run rebuilds three Delta tables in a fresh data/gold directory using one
committed Silver version. Read only directories with a manifest.json.
ipl_innings has one row per match, innings and person. ipl_season groups by
person and calendar year of match start. ipl_career groups by person.
Appearances without batting are outside these tables. Both batters on a
delivery are included, as are players dismissed without facing a ball.
Wides do not count as balls faced. Super overs and void match 1473495 are
excluded. Average and strike rate are null for zero denominators.

The optional validation prints differences against the 2008-2026 fixtures.
For the historical regression test set GOLD_RUN to the printed directory,
set TEST_SPARK to 1 and run the following command in the same shell.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_gold.py
```

The historical build has 19,109 batting innings. Of 883 comparisons, 879
match. The test pins the [known differences](IPL_VALIDATION.md) in Rohit
Sharma's fours and Jasprit Bumrah's not outs at season and career level.
Refresh the references before comparing career figures beyond 2026.

## Gold IPL bowling

Run after [incremental initialization](INCREMENTAL.md) from the project root.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.bowling --validate
```

Each run rebuilds ipl_bowling_innings, ipl_bowling_season and
ipl_bowling_career in a separate data/gold/bowling-* directory. Use a
completed directory with manifest.json. Check that its root and version
match the batting manifest before combining the two datasets.

The innings key is match, innings number and person. Season groups by
person and start year. Career groups by person. The batting exclusions
for super overs and void match 1473495 apply. Bowler charges include bat
runs, wides and no-ball extras. Silver supplies legal-ball and wicket
credit flags. A maiden requires one bowler, exactly six legal balls and
zero charged runs. Split and miscounted overs do not qualify.

Economy measures runs per six legal balls. Average and strike rate measure
runs and legal balls per wicket. Zero denominators produce null. Best
figures rank wickets first, then fewer runs conceded. Four-wicket hauls
require exactly four and five-wicket hauls include higher counts.

The 2008-2026 baseline has 14,694 bowler innings. The seven-player panel
checks legal balls, runs conceded and wickets. Missing bowling records
count as zero for these checks. Of 327 values, 325 agree. The known
[Bumrah difference](IPL_VALIDATION.md) affects 2017 (440 versus 441)
and career (4,441 versus 4,442). Other metrics have synthetic test coverage.
Validation reports differences. The historical regression test asserts
the expected list when BOWLING_RUN points to the printed output directory.

```powershell
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_bowling.py
```

## Gold IPL fielding

Run from the project root after incremental initialization.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.fielding --validate
```

Each build writes a new data/gold/fielding-* directory. Use completed
directories with manifest.json and match the root and version to other
Gold outputs. Super overs and void match 1473495 are excluded.

ipl_fielding_events retains one row per listed fielder, a bowler row
(sequence zero) for caught and bowled, or an unattributed placeholder
when a fielding dismissal has no fielder. Count distinct Silver wicket
keys for dismissal totals. The historical build has 11,836 rows including
177 run-outs without a listed fielder. These remain outside player totals.

ipl_fielding_innings, ipl_fielding_season and ipl_fielding_career cover
players with recorded contributions. Seasons use match start year.
Catches include caught and bowled and substitute catches. Both subsets
are also reported separately. Stumpings are explicit. Catch records lack
a reliable wicketkeeper flag. Each named participant gets one run-out
contribution. Shared run-outs are a subset with multiple fielders listed.
A single listed participant does not establish a direct hit.

The validation command reports 38 Dhoni catch and stumping comparisons
through 2025 using the [saved IPL reference](SILVER.md). To test all
credited player aggregates against the original archive, set IPL_RUN
to the matching full landing directory and FIELDING_RUN to the printed
output directory. This archive check expects the baseline version.

```powershell
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_fielding.py
```

## Gold IPL team records

After incremental initialization, run from the project root.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.teams
```

Use the printed data/gold/teams-* directory with a completed manifest.
The baseline includes 1,242 Cricsheet matches after excluding void match
1473495. Stage and league match number come from the same snapshot's raw
JSON. Each ipl_team_results match has two perspectives. source_team
preserves the original name. Franchise totals combine the former names
of Delhi Capitals, Punjab Kings, Royal Challengers Bengaluru and Rising
Pune Supergiant. Distinct franchises in the same city remain separate.

ipl_team_career, ipl_team_season, ipl_head_to_head and ipl_team_venue
include playoffs. Head-to-head rows are directional. Venue uses venue_id.
A regulation tie with an eliminator winner counts as a win and a loss.
regulation_ties overlaps those results. Win percentage excludes no-results.
ipl_champions uses explicit finals.

ipl_league_points covers matches without a playoff stage. Wins earn two
points, unresolved ties and no-results one each. Equal points share rank.
Net run rate and administrative adjustments are outside this calculation.
The 2008-2026 baseline reconciles all 166 team-season points totals.

ipl_league_supplements records 12 washouts across eight seasons with source URLs.
They affect league standings only. A matching season and match number in
Cricsheet supersedes the supplement. See the IPL reports for
[63](https://www.iplt20.com/news/article/tata-ipl-2024-match-63-gt-vs-kkr-match-report),
[66](https://www.iplt20.com/news/article/tata-ipl-2024-match-66-srh-vs-gt-match-report)
and [70](https://www.iplt20.com/news/article/tata-ipl-2024-match-70-rr-vs-kkr-match-report).
The regression uses the points column of the
[2024 table](https://www.business-standard.com/cricket/ipl/ipl-2024-points-table-srh-rr-kkr-rankings-orange-and-purple-cap-holders-124051900327_1.html)
and the [IPL final report](https://www.iplt20.com/news/article/tata-ipl-2024-final-kkr-vs-srh-match-report).
Set TEAM_RUN to the printed baseline directory to include historical tests.

```powershell
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_teams.py
```

## IPL league net run rate

Set TEAM_RUN to the completed team snapshot above. The command reads the
same pinned Silver version and creates a separate data/gold/nrr-* snapshot.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.nrr $env:TEAM_RUN
```

ipl_nrr_credits records actual and credited runs and balls per team per
league match. Playoffs, no-results and super overs contribute no runs or
balls. The 2008-2026 baseline has 2,320 credited innings. ipl_standings
retains points_rank and adds standing ordered by points, wins and unrounded
NRR. NRR is six times the difference between runs scored per ball faced
and runs allowed per ball bowled, using season totals. Display precision
is three decimals. Remaining ties share a rank.

The model applies [2024 IPL playing conditions, clauses 16.10 and 16.12](https://documents.iplt20.com/bcci/documents/1740994305548_1710742982442_TATA%20IPL%202024%20Match%20Playing%20Conditions%20.pdf#page=33)
across seasons. A completed first innings and a completed losing chase use
the full allocation. A revised D/L or DLS target credits the first side
with target minus one over the revised quota. An early stoppage is inferred
from a rain-adjusted runs margin before the quota with wickets remaining.
In that case the margin reconstructs par over the balls faced. Review
unusual retirements, miscounted overs and other historical rule differences
before treating additional seasons as official standings.

Set NRR_RUN to the new output directory for all 60 published comparisons
of points, NRR and position against the [2023 table](https://www.rediff.com/cricket/report/points-table-ipl-2023-mumbai-csk-gujarat-rcb-kkr-srh-delhi-royals-punjab-lsg/20230331.htm)
and [2024 table](https://www.rediff.com/cricket/report/points-table-ipl-2024-csk-rcb-mi-titans-dc-lsg-kkr-royals-punjab-srh/20240323.htm).
The other 17 seasons use the references below.

```powershell
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_nrr.py
```


### Historical standings reconciliation

Run the team build first. Set TEAM_RUN to its output and use the following
commands to reproduce the checks. Set NRR_RUN to the new NRR output path
before running the tests.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.nrr $env:TEAM_RUN --validate
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest tests.test_teams tests.test_nrr
```

The validation flag reports differences for the 146 rows in
[the historical fixtures](tests/ipl_standings.csv). Each row cites its
source. Those seasons use the league tables from the individual Wikipedia
season articles, with one exception. The 2025 Delhi Capitals entry uses
[IPL.com](https://www.ipl.com/rankinfo/delhi-capitals-format-t20-date-2025-indian-premier-league)
for +0.011 because the season article showed the opposite sign.
The tests also check the separate 2023 and 2024 fixtures. All 166 rows
agree on points, displayed NRR and league position. These are regression
references from secondary sources. Future seasons require new references.

A completed chase lost by runs without a rain adjustment uses the full
allocation even with fewer than ten dismissals. For interrupted DLS
chases the par rule above takes precedence. The legal column counts
actual legal deliveries. The elapsed column uses six balls per previously
completed over plus the legal balls of the last over. Five miscounted
overs affected successful chases in 335994, 336015, 392198, 501255 and
1136564. The historical tests pin both counts. Supplementary washouts
award one point per side and add no NRR credits.

## IPL batter versus bowler matchups

From a checkout containing the matchup module, initialize [incremental Silver](INCREMENTAL.md)
and run the following command from the project root.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.matchups
```

The command prints the output folder under data/gold and a Kohli versus
Bumrah example. Read directories containing manifest.json. Join batter_id
and bowler_id separately to dim_person from the same snapshot.

| Delta table | Key | Historical rows |
| --- | --- | ---: |
| ipl_matchup_innings | Year, match, innings, batter and bowler | 61,399 |
| ipl_matchup_season | Year, batter and bowler | 52,009 |
| ipl_matchup_career | Batter and bowler | 31,367 |

Each pair appears if the bowler delivered to the striker, even if the only
delivery was a wide. Runs come off the bat. Wides do not count as balls
faced. No-balls count. Dots require zero team runs. Fours and sixes exclude
non-boundary runs. Only bowler-credited dismissals of the striker count.
Average is runs per such dismissal. Strike rate is runs per 100 balls.
A zero denominator yields null. Super overs and void match 1473495 are
excluded.

Set MATCHUP_RUN to the printed directory and IPL_RUN to the full historical
landing directory for the version-zero regression. The test checks six
counts at all three levels against source JSON and compares Kohli versus
Bumrah with [AdvanceCricket](https://advancecricket.com/player-battle/virat-kohli-vs-jasprit-bumrah/83755737-27633916).
The through-2026 fixture has 159 runs, 108 balls, five dismissals,
16 fours, six sixes and a strike rate of 147.22.

```powershell
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_matchups.py
```

## IPL phase analytics

Set MATCHUP_RUN to the completed matchup directory. The build reads
the same committed Silver version even after newer batches arrive.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.phase_matchups $env:MATCHUP_RUN
```

The [Silver phase rules](SILVER.md#powerplays-and-analytical-phases)
use recorded powerplays and the last quarter of the innings allocation
for death overs. The final five overs of a scheduled 20-over innings
start at over 16. A successful early chase does not move this boundary.
Death takes precedence. Unknown coverage remains a separate category.
Super overs and the voided fixture follow the matchup exclusions.

Read the new directory after manifest.json appears. Filter over_phase
by powerplay, middle, death or unknown.

| Table | Grain and measures |
| --- | --- |
| ipl_phase_matchup_innings | Matchup by innings and phase |
| ipl_phase_matchup_season | Matchup by year and phase |
| ipl_phase_matchup_career | Matchup by phase |
| ipl_phase_batting | Batter and phase, runs, balls faced and strike rate |
| ipl_phase_bowling | Bowler and phase, conceded runs, legal balls and economy |

The build checks one label per eligible delivery and reconciles runs,
balls, dismissals, dots, fours and sixes against the three parent tables.
A pair can appear in multiple phases of one innings. Recompute rates
from counts and use the parent tables for distinct innings.

For the 2008-2026 baseline, set PHASE_MATCHUP_RUN to the printed output,
GOLD_RUN to the batting snapshot and BOWLING_RUN to the bowling snapshot.
The test checks the Kohli and Bumrah split and both player aggregates.
Without PHASE_MATCHUP_RUN it runs only the synthetic phase checks.

```powershell
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_phase_matchups.py
```
