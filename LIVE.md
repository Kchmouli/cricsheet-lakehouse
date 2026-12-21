# Incremental Gold and IPL Explorer

## Build and refresh

Use Python 3.13, a JDK 21 and the [Spark setup](README.md#local-bronze-with-spark-and-delta).
Complete [Silver initialization](INCREMENTAL.md) first. From the project root
run the following commands. On Linux use the virtual environment's Python
and omit the PowerShell setup script.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.live
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.dashboard
```

Open the printed HTML path in a modern browser. The dashboard works offline.
It contains derived data, including player identifiers. Keep exports local
unless you have reviewed the applicable terms for redistribution.
The template and code ship in the wheel. Generated HTML and Delta data stay
under the ignored data directory.

After the next [Silver update](INCREMENTAL.md), repeat both commands.
The first command catches up from the last Gold commit. Replaying the same
Silver version is a no-op. The second produces a new, self-contained export.
A previous export always represents its original version.

For custom locations use `live --source SILVER_ROOT --root GOLD_ROOT`
then `dashboard --root GOLD_ROOT --output EXPORT_FOLDER`.

## Explore the dashboard

- Choose Batting, Bowling, Fielding, Matchups or Standings.
- Filter by season, ground, player, opposition and batting order. Matchups
  also offer a bowler selector and phase breakdown. Select All players and
  group by player to compare across the league.
- Change the chart metric, sort a table by its headers or export all filtered
  rows to CSV. Charts show up to ten groups ordered by the selected value.
  Check the sample size before comparing rates.
- First and chase refer to the batting side in innings one and two. For
  bowlers and fielders the role describes the opposition. A second innings
  can end without a result. A chase here does not imply a successful chase.
- Franchises follow the [team aliases](cricsheet_lakehouse/teams.py). Grounds
  use register IDs. Fielding includes credited contributions only. Unnamed
  fielders are retained in Gold and omitted in player views.
- Standings include the [supplemental washouts](README.md#gold-ipl-team-records).
  They contribute no player statistics. Super overs and void match 1473495
  are excluded throughout.

## Query the same snapshot in Python

```python
from pathlib import Path
from cricsheet_lakehouse import live
from cricsheet_lakehouse.spark import session

spark = session()
try:
    snap = live.current(Path("data/gold/live"))
    batting = live.players(spark, snap, "batting", ["venue_id", "opponent", "innings_role"])
    batting.where("person_id='ba607b88'").orderBy("runs", ascending=False).show()
    live.players(spark, snap, "bowling", ["opponent", "year"]).show()
    live.players(spark, snap, "fielding", ["venue_id"]).show()
    live.pairs(spark, snap, ["over_phase", "innings_role"]).show()
    live.standings(spark, snap).orderBy("year", "standing").show()
finally:
    spark.stop()
```

## Snapshot contract

Each immutable layer stores eight match-level Delta tables. Read them with
`live.read(spark, snap, name)`. A layer on its own contains only its batch.

| Name | Grain |
| --- | --- |
| results | Match and team |
| batting, bowling | Match, innings and person |
| fielding | Wicket and contribution or unattributed placeholder |
| matchups | Match, innings, batter, bowler and phase |
| phase_batting, phase_bowling | Match, innings, phase and player |
| credits | League match and team eligible for NRR |

Gold captures one Silver commit and unions all changed match IDs since
the last processed version. It recalculates those matches using the newest
snapshot. The reader suppresses all prior rows for a replaced ID, including
rows that no longer exist. A register-only update advances the snapshot
without rewriting facts. Names are resolved from the matching Silver commit.

Only a completed layer becomes visible via an atomic commit file. Failures
can leave unreferenced directories. Preserve the absolute paths, original
Silver snapshots and Gold layers. Use a single local writer and a filesystem
supporting hard links. Start with a fresh output root after a Silver rebase
or a change in scoring logic. The input filters can still scan older files.
Summaries are calculated on read, and dashboard exports are full snapshots.
The separate historical build commands remain available for reconciliation.

## Validation

For the historical version-zero regression set LIVE_RUN to data/gold/live,
IPL_RUN to the full landing directory and GOLD_RUN, BOWLING_RUN, FIELDING_RUN,
MATCHUP_RUN and NRR_RUN to the matching historical builds. Run the following
from the configured Spark shell.

```powershell
$env:TEST_SPARK = '1'
.\.venv\Scripts\python.exe -m unittest tests.test_live -v
```

The tests compare player careers, matchups and standings against full builds.
An isolated archive inserts a copy of a match and shortens the original.
The suite checks removed events, replay, failed commits and register refreshes.
The 2008-2026 snapshot has 19,109 batting rows and 14,694 bowling rows.
Kohli scored 4,961 runs batting first and 4,375 chasing. These figures are
archive-specific regression examples.

For the dashboard checks set DASHBOARD_FILE to the exported HTML path.
The browser smoke test uses a separate Playwright installation and the
installed Edge browser. Pass --channel chrome to use Chrome instead.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_dashboard -v
uv run --no-project --with playwright python tests/browser_smoke.py $env:DASHBOARD_FILE
```

The optional browser test covers all five views, mobile and desktop widths,
filtering, sorting, reset and CSV downloads. The archive test reconciles
Kohli's batting runs by match, opposition, venue and batting order.
