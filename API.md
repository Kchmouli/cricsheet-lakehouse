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

## Read-only HTTP interface

Each GET returns a JSON object with a Silver version and a rows array.
Use limit (1 to 500, default 50) and offset for pagination. Compare versions
between pages and restart pagination if the snapshot changes.

| Endpoint | Returned rows |
| --- | --- |
| [/v1/competitions](http://127.0.0.1:8765/v1/competitions?level=international) | Match counts by competition, level, match format, gender and balls per over |
| [/v1/matches](http://127.0.0.1:8765/v1/matches?competition=Big%20Bash%20League) | Match metadata and outcomes, newest first |
| [/v1/innings](http://127.0.0.1:8765/v1/innings?match_id=1152848) | Regulation scores, dismissals, legal balls and forfeitures |
| [/v1/players](http://127.0.0.1:8765/v1/players?level=international&format=ODI&player_id=ba607b88) | Batting, bowling and fielding totals by person, level, format, gender and balls per over |

Filters are exact matches for year (match start), season, competition, level,
format, gender, match_id and venue. Innings and players also accept team
and opponent. Players accept player_id and sort by runs, wickets, catches,
stumpings, legal_balls or run_outs. Values in queries must be URL encoded.
Unknown filters, repeated parameters or invalid pagination return HTTP 400.

## Interpretation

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

For a historical regression, set CATALOG_DB to data/analytics.sqlite and run
`python -m unittest tests.test_catalog -v`. See the [scorecard references](FORMAT_TESTS.md).
The synthetic suite checks archive rollback, replay, corrections and HTTP errors.
