# Operating the local lakehouse

This is a single-writer deployment. Use one trusted checkout and keep the
working directory stable. Scheduled code runs from that checkout. Review
changes before updating it. Archives, local paths, logs and dashboard
exports belong under the ignored data directory.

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
docker run --rm --network none cricsheet-local python -m unittest discover -s tests
docker run --rm -v cricsheet-data:/work/data cricsheet-local python -m cricsheet_lakehouse --feed full
```

Build a Linux-native baseline in this volume following the same Bronze,
Silver and incremental steps. Prefix each Python command with
`docker run --rm -v cricsheet-data:/work/data cricsheet-local`. Preserve
/work/data as the mount point. Use a volume supporting hard links and
provide sufficient memory for the 2 GiB Spark driver and Python process.

```sh
docker run --rm -v cricsheet-data:/work/data cricsheet-local python -m cricsheet_lakehouse.operations run
docker run --rm --network none -v cricsheet-data:/work/data cricsheet-local python -m cricsheet_lakehouse.operations health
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
