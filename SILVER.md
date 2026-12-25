# Silver snapshot contracts

The build uses a pinned historical Bronze version and a validated copy of the
[Cricsheet registers](https://cricsheet.org/register/). Register CSVs have
per-file SHA-256 digests, source URLs and row counts. The raw CSVs are retained
under data/registers. Provider keys remain strings. Alternate names are
trimmed and grouped by ID. Do not resolve a person using a name alone.

## Reproduce from the project root

After setting up Spark, run the commands below in PowerShell. Each build
writes a fresh directory. Enter the directory printed by the previous command.
Only read output folders containing manifest.json. They are marked complete
after the build checks. Regression tests run separately.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.registers
$registers = Read-Host 'Register snapshot path'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.silver $registers
$env:SILVER_RUN = Read-Host 'Completed Silver snapshot path'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.deliveries $env:SILVER_RUN
$env:BALLS_RUN = Read-Host 'Completed delivery snapshot path'
```

To run the complete suite against the 20 December 2026 baseline without
rebuilding, use the three completed snapshot directories below. Substitute
new paths together when rebuilding. The acceptance command follows the
manifests to locate deliveries, historical Bronze, source ZIP and match
tables. It refuses mismatched dependencies and fails if any test skips.
For the full suite, configure the [Gold and dashboard test
paths](LIVE.md#validation), including LIVE_RUN and DASHBOARD_FILE. For a
historical replay, point LIVE_RUN to the replay's `data/gold/live` directory.
Check that its latest commit contains `layers` and `source` and that both
the Gold commit and the linked Silver commit are version zero. Point
DASHBOARD_FILE at the version-zero IPL export and CATALOG_DB at the
upgraded historical [catalog](API.md) before running acceptance. For a Silver-only check, use the individual test
commands below.

```powershell
. .\setup-spark.ps1
$events = 'data/silver/events-7b528c206b2644cb95619b632afb9296'
$phases = 'data/silver/phases-06c96fb09d734a4f975fd3381fe5e63f'
$dimensions = 'data/silver/dimensions-92a9a6eae22146638dcd46dafde88f76'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.acceptance $events $phases $dimensions
```

Each completed run writes a local data/acceptance-*.json report containing
input directories, test counts, duration and pass status. This suite checks
the historical baseline including the [known IPL differences](IPL_VALIDATION.md).
Its expected counts are snapshot-specific. The separate strict IPL comparison
continues to flag published figures that differ from the archive.


The Silver builds are full rebuilds, not scheduled updates. The first
streams match metadata from Spark through Python and local staging files.
The second uses Spark to expand the delivery arrays directly in Bronze.
The historical Bronze version is 0. The register snapshot is
`data/registers/20261220T124020Z-121efb8958fd4dd2ab05db9ee12d5f72`.
The 7,578 person aliases and 299 venue aliases are preserved in the source
snapshot. Match facts reference 550 venue IDs.

## Tables

| Table | Grain | Baseline rows |
|---|---|---:|
| dim_calendar | One row per calendar day | 9,132 |
| dim_series | Event and season or individual unnamed match | 2,281 |
| wicket | Delivery and wicket sequence | 364,896 |
| wicket_fielder | Wicket and fielder sequence | 245,779 |
| innings_phase | Match and innings position | 52,294 |
| innings_powerplay | Innings and source interval sequence | 54,142 |
| ball_phase | Delivery | 11,894,730 |
| dim_match | String match ID, retaining wi_ prefixes | 23,646 |
| match_registry | Match ID and local name including officials | 615,782 |
| match_player | Match, source team and one-based squad position | 521,700 |
| dim_person | Official person ID | 19,066 |
| dim_player | Person ID in at least one resolved squad slot | 14,137 |
| dim_venue | Official venue ID | 598 |
| dim_team | Exact team label across the source | 406 |
| dim_innings | Match ID and one-based innings number | 52,294 |
| deliveries | Match, innings, over position and delivery sequence | 11,894,730 |

Team labels are a source inventory. A label can be shared by men's and
women's teams. Preserve match context for analysis. Franchise history remains
to be curated. Silver retains source fixtures including voided games.

## Identity review

Source person IDs that occur in multiple squad slots in one match remain
in source_person_id with status ambiguous_squad. Their resolved person_id
is null in that match. The manifest lists each slot. No global name-based
substitution is applied.

- [Vidarbha vs Railways](https://cricketdatabase.com/matches/2018-01-09-vidarbha-v-railways)
  lists KV Sharma for both sides. Match 1130677 uses ID 119678fd.
- [Isle of Man vs Guernsey](https://crickrida.com/matches/isle-of-man-guernsey-2020-08-21-1229824/)
  lists J Butler for both sides. Match 1229824 uses ID efcb778e.

The four affected slots require team-specific evidence. They account for
all 131 deliveries with an unresolved batter, non-striker or bowler. Keep all deliveries
for team totals. Skip unresolved IDs only for the affected player role.

## Innings and deliveries

Innings retain targets, pre/post penalty runs, powerplay ranges and
declaration, super-over and forfeiture flags. Fourteen forfeited slots have
zero deliveries. Cricket over notation is not a fractional over. Missing
powerplay ranges must remain unknown.

Delivery keys use one-based innings_number, over_position and ball_seq.
over_number retains the source number. Physical sequence counts extras.
There are 234 super-over innings containing 1,299 delivery entries.
All innings counts and delivery keys were checked against the reopened
Delta tables. The 9,628,057 delivery runs exclude separate innings penalties.
The 364,896 nested wicket entries include retirements. See the event tables below.

The delivery tests compare runs, balls faced, fifties, hundreds and sixes
for eight IPL players and legal balls and wickets for seven. The separate
[IPL validation report](IPL_VALIDATION.md) records outstanding comparison
differences for other metrics.

## Wickets and fielders

The third Silver build reads the validated delivery snapshot and its matching
registry. Run from the repository root with Spark configured. For the existing
snapshot, skip the build and use the EVENTS_RUN path below. A rebuild writes
a new events directory. Set EVENTS_RUN to the printed directory to test it.

```powershell
. .\setup-spark.ps1
$env:BALLS_RUN = 'data/silver/balls-cc7a08f92e9c48158d28037ab62a2ded'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.wickets $env:BALLS_RUN
```

```powershell
$env:EVENTS_RUN = 'data/silver/events-7b528c206b2644cb95619b632afb9296'
$env:IPL_RUN = 'data/landing/20261220T120724Z-af0cd78a29e24167baa37e3137b37f38'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_wickets.py -v
```

The manifest pins the upstream delivery directory. Only use snapshots with
manifest.json. The build checks unique keys, counts, recognized dismissal
types and parent-child relationships after reopening both Delta tables.

| Table | Key | Rows |
|---|---|---:|
| wicket | Delivery key plus wicket_seq | 364,896 |
| wicket_fielder | Wicket key plus fielder_seq | 245,779 |

Both sequence numbers start at one. Use match_id, innings_number,
over_position and ball_seq as the delivery key. Join on all five wicket
key fields for fielding analysis. A wicket may have zero or many fielders.
Count team dismissals on wicket with is_dismissal and bowler credits with
is_bowler_wicket. Never sum delivery runs after expanding the fielder rows.
For example, with the wicket table registered as a view:

```sql
SELECT match_id, innings_number,
       count_if(is_dismissal) AS team_wickets,
       count_if(is_bowler_wicket) AS bowler_wickets
FROM wicket
WHERE NOT is_super_over
GROUP BY match_id, innings_number
```

All-source totals include 179 super-over events. The 473 retired hurt and
46 retired not out records remain available for audit. The other 364,377
entries count as dismissals, of which 340,618 are credited to bowlers.
Caught and bowled counts as a bowling wicket. The fielder table only expands
explicit source entries and does not invent a fielder when none is recorded.

Of 3,981 substitutes, 499 lack names. They retain is_substitute=true and
fielder_status=unnamed. One additional fielder and two dismissed players
are ambiguous under the opposing-team rule. The archive comparison validates
event positions, names, identity resolution, dismissal types, super-over
flags and substitute flags for all matches.

The [official IPL Dhoni table](https://www.iplt20.com/players/312863bc-7672-4dc3-8d32-eacf60f0ee89/mahendra-singh-dhoni/stats)
provided the figures in tests/dhoni_fielding.csv on 20 December 2026.
All 18 published season rows and the career total of 158 catches and 47
stumpings matched. The seven-player panel also matched on wickets across
109 season and career rows. These IPL checks exclude super overs and voided
match 1473495. Other previously documented IPL differences remain open.

## Powerplays and analytical phases

The phase build takes the delivery directory and the matching full landing
directory. It checks every JSON payload against the pinned Bronze SHA-256
values. This extra read preserves numeric token spelling. For example,
delivery 5.10 in 1558571 comes after 5.9. The decimal values in dim_innings
cannot distinguish 5.10 from 5.1. Use innings_powerplay for boundaries.

```powershell
. .\setup-spark.ps1
$env:BALLS_RUN = 'data/silver/balls-cc7a08f92e9c48158d28037ab62a2ded'
$env:IPL_RUN = 'data/landing/20261220T120724Z-af0cd78a29e24167baa37e3137b37f38'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.phases $env:BALLS_RUN $env:IPL_RUN
```

Use the new printed folder after checking for manifest.json. For the original
snapshot, skip the build and run the following from the configured shell.

```powershell
$env:PHASE_RUN = 'data/silver/phases-06c96fb09d734a4f975fd3381fe5e63f'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_phases.py -v
```

- innings_phase has 52,294 rows keyed by match_id and innings_number.
  It records source coverage, missing types and derived thresholds.
- innings_powerplay has 54,142 ranges. Add seq to the innings key. Both
  endpoints are inclusive pairs of source over_number and one-based ball_seq.
  The sequence includes extras. Reversed and overlapping ranges fail the build.
- ball_phase has 11,894,730 rows. Join deliveries by match_id, innings_number,
  over_position and ball_seq. Use non-null powerplay_seq for all recorded
  powerplays. Join powerplay_seq to seq on the same innings for source details.

The analytical over_phase labels are a project convention. Test and multi-day
matches, forfeits and super overs are outside the model. For T20 and IT20,
including five-ball sets in The Hundred, death starts in the last quarter.
For ODI and ODM it starts in the last fifth. Use a valid innings target length,
then scheduled overs, then 20 or 50. Round partial overs up to a complete
over and round the death window up. A revised target is a retrospective
approximation when rain changes the limit during play. A successful early
chase alone does not shorten the scheduled length.

Death takes priority over a recorded powerplay for over_phase only.
For example, a source ODI interval can span overs 41-50. Known intervals
remain identifiable when others are missing. For 719 matches the archive
explicitly flags missing powerplays. Non-death deliveries outside known
ranges are unknown when coverage is absent or partial.

| Analytical label | Delivery entries |
|---|---:|
| powerplay | 2,692,291 |
| middle | 2,109,165 |
| death | 1,137,434 |
| unknown | 309,937 |
| N/A | 5,645,903 |

Tests compare all original interval endpoints and the first, last and count of
covered entries per populated range. The [2024 final scorecard](https://www.cricbuzz.com/live-cricket-scorecard/87878/rsa-vs-ind-final-icc-mens-t20-world-cup-2024)
supplies independent first-six-over totals of 45 for India and 42 for South Africa.
The Kohli comparison verifies recorded IPL powerplay runs and balls faced
through 2026 against the original JSON. This is internal reconciliation.


## Calendar and series

Use the completed eight-table Silver directory as input. The command writes
two fresh Delta tables and publishes their manifest after readback checks.

```powershell
. .\setup-spark.ps1
$env:SILVER_RUN = 'data/silver/101bb5b0226740a7bf2178967458a597'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.dimensions $env:SILVER_RUN
```

The calendar is continuous from 2001-12-19 to 2026-12-19 inclusive. Use
integer YYYYMMDD keys for both start and end dates. ISO weeks must be
grouped with iso_year. ISO weekday 1 is Monday. Weekend flags cover Saturday
and Sunday.

A named series groups matches by the exact source event name and season.
This is an analytical grouping. Separate tours can share a label. The table
retains the observed formats and genders as arrays to avoid selecting an
arbitrary match as representative. There are 2,192 named groups. Each of the
89 unnamed matches has its own fallback key and is_unnamed=true. Exclude
these fallback rows when counting named competitions.

Use cricsheet_lakehouse.dimensions.keyed_matches on dim_match to derive
date_key, end_date_key and series_key without rewriting upstream tables.
Named keys use the event: prefix and SHA-256 of a Spark JSON array containing
event name and season. Fallback keys use match: followed by the source ID.
These keys are specific to this independent project. They differ from the
Databricks hash convention. Join cross-platform comparisons on source values.

Keep the season label separate from dates. The IPL opener on 2008-04-18 has
the label 2007/08. The 2020 IPL has label 2020/21. Use start_date for calendar
year analysis, and season for tournament reporting. First and last match
dates reflect observed coverage only.
