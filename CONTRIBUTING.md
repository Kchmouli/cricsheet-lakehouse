# Contributing to Cricsheet Lakehouse

For a first contribution, try reproducing a statistic from a scorecard,
adding a small edge case or clarifying a setup step. Use the
[architecture diagram](README.md#architecture) to find the relevant module.

## Run the offline tests

Start with `git status --short --branch` and `git fetch origin`. Compare
`git log --oneline --left-right HEAD...origin/main` before updating.
On a clean, behind-only `main`, use `git pull --ff-only origin main`.
Preserve local work and reconcile divergence before continuing.

From a clone of the repository, create a branch and run the same command
as the GitHub Actions workflow. CI uses Python 3.13. The offline tests use
the standard library and synthetic or checked-in fixtures.

```sh
git switch -c fix/scorecard-example
python -m unittest discover -s tests -v
```

Tests that need Spark or historical data skip when their inputs are absent.
Check the skip count before drawing conclusions about a change.

## Verify the proposed change

Review `git diff --cached --check` and `git diff --cached --stat` before
committing. Include new tracked examples and test fixtures in `MANIFEST.in`.
Update the relevant guide and keep historical validation results dated.

- [Offline tests](.github/workflows/tests.yml) run on pushes and pull
  requests. They test the checkout and unpacked source distribution,
  check fixture inclusion and smoke-test the installed wheel.
- [Container smoke test](.github/workflows/container.yml) runs for pull
  requests, pushes to `main` and manual dispatches. It checks the image,
  offline tests, Spark, Delta and persistent state.
- After pushing, check the runs for the actual commit. In PowerShell use
  `gh run list --commit (git rev-parse HEAD)`. After a merge verify the
  new `main` commit and confirm the tracking branch is synchronized.

For campaign changes, separately verify the [private review package](CAMPAIGN_LIBRARY.md).
The hosted workflows use public fixtures and synthetic inputs.

## Run the historical regression

Use this from the repository root when the December 2026 archive, linked
Bronze and Silver tables, live Gold baseline, reference Gold tables,
version-zero dashboard and schema 9 historical catalog are available.
The [replay guide](REPLAY.md) covers the base snapshots. The separate
Gold batting, bowling, fielding, team, NRR, matchup and phase matchup
outputs must also exist under the selected root.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.regression --check
if ($LASTEXITCODE) { throw 'Check historical inputs' }
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.regression
if ($LASTEXITCODE) { throw 'Historical regression incomplete' }
```

The runner defaults to `data`. Use `--root` for another snapshot tree and
`--catalog` to select its version-zero SQLite file. By default it prefers
`historical-schema9/analytics.sqlite` under that root, then checks
`analytics.sqlite`. A daily catalog above version zero will fail validation.
The runner verifies archive and catalog identities and checks the Silver
and live Gold links. It selects the most recently modified matching
version-zero reference manifests and dashboard, following the NRR and
phase matchup manifests to their original team and matchup tables.

Temporary copies of the fielding and matchup outputs and the live Gold
commit point to a private copy of the version-zero incremental commit.
Daily updates and the original manifests stay in place. `--check` stages
these inputs without starting Spark. A full run repeats setup and fails
on discovery errors, empty suites, failed tests or skips. Run the
[browser checks](API.md#historical-regression-after-daily-updates) separately.

## Choose checks for your change

| Change | What to check |
| --- | --- |
| Landing or Bronze | Replay a local ZIP and test repeated loads, revisions and conflicting records. See [Bronze validation](BRONZE_VALIDATION.md). |
| Silver models | Follow [snapshot acceptance](SILVER.md#reproduce-from-the-project-root) with linked manifests. Check keys, counts and source identities. |
| Incremental updates | Follow [incremental Silver](INCREMENTAL.md). Verify that replay keeps the version stable and a revision removes obsolete child records. |
| Gold statistics | Add a small synthetic case and run the relevant historical checks with the output path set. See the [Gold guide](README.md#gold-ipl-batting). |
| Documentation | Check local links and run any commands you change against a disposable output directory. |

For Spark, follow the [setup instructions](README.md#local-bronze-with-spark-and-delta).
Use a separate output root for experiments. The historical checks refer to
a specific archive. A current download may include corrections or new games.

## Report a discrepancy

Include the match ID, season, source revision, expected value, observed
value and a link to the scorecard or standings. For delivery issues, add
the innings number, over and delivery position. A wide can make a printed
ball number ambiguous. For example, a net run rate report should include
both the legal-ball count and the elapsed balls on the scorecard.

Trace differences back to a source record or scoring rule. When updating a
fixture, include its source and explain why the old expectation changed.
Document unresolved discrepancies in the relevant validation report.

## Submit a pull request

1. Fork the project if you need a writable remote. Keep the change focused.
2. Review `git diff --check` and `git status --short`. Keep downloads,
   register exports, local manifests, generated tables and credentials out
   of commits. Use synthetic fixtures where possible.
3. Open a pull request against `main`. Explain the behavior change, list
   commands run and report skipped checks. Mention any schema changes or
   steps needed to rebuild existing snapshots.

See [data attribution](README.md#data-source) before contributing
third-party material.
