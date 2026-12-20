# Contributing to Cricsheet Lakehouse

For a first contribution, try reproducing a statistic from a scorecard,
adding a small edge case or clarifying a setup step. Use the
[architecture diagram](README.md#architecture) to find the relevant module.

## Run the offline tests

From a clone of the repository, create a branch and run the same command
as the GitHub Actions workflow. CI uses Python 3.13. The offline tests use
the standard library and synthetic or checked-in fixtures.

```sh
git switch -c fix/scorecard-example
python -m unittest discover -s tests -v
```

Tests that need Spark or historical data skip when their inputs are absent.
Check the skip count before drawing conclusions about a change.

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
