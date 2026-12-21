# Historical replay | 21 December 2026

## Scope

The goal is to reproduce the 20 December regression snapshot from a local
Cricsheet ZIP and register CSVs. Live feeds change. Use the regular
[Silver workflow](SILVER.md) for newer inputs. This check requires the
archived data, which stays outside the repository.

## Reproduce in a fresh Windows checkout

Install Python 3.13, uv and a full JDK 21. Set JAVA_HOME and supply the
original ZIP and validated register directory including manifest.json.

```powershell
uv sync --locked --extra spark --no-install-project
. .\setup-spark.ps1
$archive = Read-Host 'Full archive path'
$registers = Read-Host 'Validated register snapshot directory'
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.replay $archive $registers data/reproduction
if ($LASTEXITCODE) { throw 'Inspect data/reproduction/logs' }
Get-Content data/reproduction/replay.json
```

Use a new output directory each time. The command rejects existing roots
and stops on a failed stage. Logs and manifests can contain local paths.
Keep them private. The output includes the standalone IPL HTML and a
separate SQLite database for the local API. To inspect the rebuilt catalog,
run `python -m cricsheet_lakehouse.api --database data/reproduction/analytics.sqlite --open`
in the activated environment.

## Observed run

A fresh local checkout of 836e9ab used a new virtual environment, cached
dependencies, a local JDK 21 and checksum-verified JARs. Python 3.13.14,
PySpark 4.0.1 and Delta 4.0.0 ran on Windows. There was no Docker dependency.
Landing, Bronze and initial Silver ran as individual commands. The replay
driver continued from those outputs. The command above combines those steps.
The final checks were rerun against the completed outputs.

| Stage | Evidence from the logs and manifests |
| --- | --- |
| Landing and Bronze | 23,646 landed, 23,646 inserted |
| Silver | 52,294 innings slots, 11,894,730 delivery entries, zero invalid slots |
| Wickets | 364,896 entries, 245,779 fielders |
| Phases | 54,142 intervals, 719 matches with missing coverage |
| Baseline and identical replay | Version 0, 23,646 unchanged |
| Live IPL Gold | 2,484 team results, 19,109 batting rows, 73,858 matchups |
| Browser checks | Standalone export and working Explorer passed at 390 and 1280 pixels |

Four ambiguous squad entries remain unresolved in matches 1130677 and
1229824. The delivery audit flags 131 unresolved deliveries. The local
catalog excludes void match 1473495. The dashboard and catalog agree on
Kohli's IPL runs. The two innings totals below are from match 1384439.

```json
{
  "archive_sha256": "525475c3570c8b9905dbd215d6cc15bd51307ef0497b0af5e7fe5942c28c8ff2",
  "landed": 23646,
  "deliveries": 11894730,
  "catalog_matches": 23645,
  "ipl_runs": 9336,
  "final_scores": [
    240,
    241
  ],
  "dashboard_bytes": 13510912,
  "dashboard_ipl_runs": 9336,
  "finals": 19
}
```

### Register file SHA-256 digests

- people.csv `a2436a60116a77927499940667120a3df2f5cd99ec39416cc30e5f86532182fb`
- venues.csv `2f549ce658cafa3d9cb0518253de239aa1fa8cbec40c4896988f9d2dddc29938`
- names.csv `46290b5534838e599ab4d0485f16d2b9f7f31d7ec11dda7f51beb5b7182fd452`
- venue_names.csv `8253ac7e743b7d0213de25243dc531dc3b1390a6badb7610be2b1e4d8f69b76e`

### Acceptance evidence

The full Spark acceptance run passed 85 tests in 303.942 seconds with
zero skips, errors or failures. It used the rebuilt Bronze, Silver, live
Gold and IPL HTML, the working catalog upgraded for acceleration and the
existing historical reference tables for batting, bowling, fielding,
matchups, phase matchups, team standings and net run rate. Those reference
tables are separate from the clean build. A subsequent test that rejects
a different archive passed separately with the other replay tests.

For a new checkout, the replay command checks the fingerprint, linked
Silver manifests, match and delivery counts, exported champions, scorecard
and batting numbers. The broader acceptance suite in [SILVER.md](SILVER.md)
requires the additional historical fixtures listed above.
