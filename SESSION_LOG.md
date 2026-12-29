# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-29 | v0.7.1 release preparation

Bumped version to `0.7.1` in `pyproject.toml` and `uv.lock`, added `ANALYTICS_AUDIT.md` and `STORYTELLING.md` to `MANIFEST.in`, and drafted the `0.7.1` release notes and schema 9 upgrade instructions in `CHANGELOG.md`. Verified offline tests (`314 passed, 59 skipped`), `regression --check`, and offline `uv build` sdist/wheel checks (all 79 tracked test/example files present, 0 private files leaked, outside-checkout wheel smoke test passed). Next: commit, push for CI verification, and tag `v0.7.1` when ready.

## 2026-12-29 | Historical regression automation

Added `python -m cricsheet_lakehouse.regression` and `--check` in CONTRIBUTING.md. Verified the pinned archive and schema 9 catalog, rejected the daily catalog, and isolated version-zero Gold and Silver links without editing original snapshots. After correcting a runner test, all 373 tests passed in one run (286.445 s, zero skips), including Spark, Delta and historical inputs. Windows Delta checksum writes warned about unset HADOOP_HOME. Browser checks remain separate. Next proposed step is v0.7.1 release preparation.

## 2026-12-29 | Explorer uncertainty and sample sizes

Added 95% Wilson intervals for toss and team stage win rates, prior self innings counts for form and small-sample guidance across all four Explorer integrations. Passed 37 focused tests without skips and Edge at 1280 and 390 pixels. Intervals assume independent outcomes and apply to individual rates only. Next proposed work is regression environment automation.

## 2026-12-29 | Explorer bowling spells

Added on-demand bowling spells to six-ball limited-overs scorecards and `/v1/bowling-spells`. Replay verifies source hashes and innings totals. Return spells, entry pressure and within-innings peer comparisons are available, with comparisons omitted for interrupted or reduced innings. Passed 36 focused tests without skips and Edge at 1280 and 390 pixels, including 24 and 11 spells in match 1384439. A matching local archive is required. Next proposed work is statistical confidence indicators.

## 2026-12-29 | Knockout comparisons

Added `/v1/knockout` and stage comparisons in player profiles and Teams, including opponent filtering. Only editions with recorded knockouts in the selected competition, format, level, gender and over length qualify. Year filters restrict displayed matches within editions. Verified 30 tests without skips and Edge at 1280 and 390 pixels, including India ODI knockout counts (32 overall, 9 against Australia). Next proposed integration is bowling spell effectiveness.
