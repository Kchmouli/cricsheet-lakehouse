# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-29 | End-to-end storytelling & workflow audit

Audited ingestion -> catalog -> ideas -> draft export -> preflight -> review desk and closed all discovered handoff gaps. Built `critical_draft.py` (A2.2 storytelling cards/threads + unbeaten chase Final stories) wired into `preflight.py` and `approval.py`, unified `on_demand.py` (`critical`, `spells`, `toss`, `knockout`, `form`), added `v0.7.1` descriptive insights (`toss_bias`, `knockout_split`, `form_cycle`) to daily Ideas, and added auto-advance to tomorrow in `review.py` once today's Ideas are remembered. Refreshed `README.md`, `ANALYTICS_AUDIT.md`, `OPERATIONS.md`, `STORYTELLING.md`, `LAUNCH.md`, `API.md`, and `COVERAGE.md` to match `v0.7.1` and the unified storytelling workflow. Verified 50/50 regression tests, doc link checks, `git diff --check`, exported and visually inspected 4 A2.2 storytelling drafts (Maxwell, Kapp, Wolvaardt, ILT20 Final; all `Check passed` and `Pending`), and rebuilt `data/social/review.html`. Next: launch-week A2.2 draft generation when the Jan 2/5/8 window opens, or `0.8.0` work.

## 2026-12-29 | v0.7.1 GitHub release published

Published `v0.7.1` on GitHub at `59e9a4f` after both hosted CI workflows (`Offline tests` and `Container smoke test`) passed cleanly. Built verified local release assets in `data/dist071verified/release` and confirmed all three uploaded GitHub asset SHA-256 digests (`cricsheet_lakehouse-0.7.1-py3-none-any.whl`, `cricsheet_lakehouse-0.7.1.tar.gz`, `SHA256SUMS`) match local hashes. Recorded the release in `PROJECT_STATUS.md` and `ROADMAP.md`. Next: launch-week A2.2 draft generation when the Jan 2/5/8 editorial window opens, or `0.8.0` work.

## 2026-12-29 | v0.7.1 release preparation

Bumped version to `0.7.1` in `pyproject.toml` and `uv.lock`, added `ANALYTICS_AUDIT.md` and `STORYTELLING.md` to `MANIFEST.in`, and drafted the `0.7.1` release notes and schema 9 upgrade instructions in `CHANGELOG.md`. Verified offline tests (`314 passed, 59 skipped`), `regression --check`, and offline `uv build` sdist/wheel checks (all 79 tracked test/example files present, 0 private files leaked, outside-checkout wheel smoke test passed). Next: commit, push for CI verification, and tag `v0.7.1` when ready.

## 2026-12-29 | Historical regression automation

Added `python -m cricsheet_lakehouse.regression` and `--check` in CONTRIBUTING.md. Verified the pinned archive and schema 9 catalog, rejected the daily catalog, and isolated version-zero Gold and Silver links without editing original snapshots. After correcting a runner test, all 373 tests passed in one run (286.445 s, zero skips), including Spark, Delta and historical inputs. Windows Delta checksum writes warned about unset HADOOP_HOME. Browser checks remain separate. Next proposed step is v0.7.1 release preparation.

## 2026-12-29 | Explorer uncertainty and sample sizes

Added 95% Wilson intervals for toss and team stage win rates, prior self innings counts for form and small-sample guidance across all four Explorer integrations. Passed 37 focused tests without skips and Edge at 1280 and 390 pixels. Intervals assume independent outcomes and apply to individual rates only. Next proposed work is regression environment automation.
