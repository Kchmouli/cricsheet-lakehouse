# Session log

Newest first. Record outcomes, checks, unresolved issues and the next
bounded task. Keep the latest five checkpoints here. Retain older evidence
in Git history or linked reports. No private usage readings.

## 2026-12-29 | Historical regression

Resolved the historical BBL count. Version zero has 668 matches and the first verified update adds 1545504 and 1545505. Created an isolated schema 9 catalog at `data/historical-schema9/analytics.sqlite` by excluding 15 additions from a copy. All 23,645 baseline match IDs and digests matched the pinned manifest after the void exclusion. Foreign keys passed and refresh processed zero. Corrected API.md setup. All 103 tests across ten suites passed without skips using this snapshot.

## 2026-12-29 | Completion dates and historical form

Schema 9 stores the final recorded match date from verified archives. Form cutoffs and prior self/peer comparisons exclude matches ending on or after the boundary. Backed up schema 8 and upgraded 23,660 matches (3,243 multi-day). Repeat refresh processed zero. JE Root had 245 eligible Test innings before July 31, 2023 and 247 before August 1. Across ten suites 102 checks passed including historical reconciliation. One historical snapshot assertion expects 668 BBL matches while both catalogs return 670. Resolve the snapshot mismatch separately.

## 2026-12-29 | Historical form CLI

Added an exclusive match-start cutoff to the form CLI with `--as-of YYYY-MM-DD`. Verified JE Root Test results before 2024-01-01 (247 innings, latest start 2023-07-27) and fixture parity with the corresponding full-series prefix. Passed 15 checks with one historical snapshot skip. Multi-day completion dates remain unavailable.

## 2026-12-29 | Rolling peer comparisons

Form windows now compare batting runs per innings or bowling economy with other players from the selected career span before each window starts. The full-span summary remains available. Match start dates can overlap in multi-day cricket, so completion-time forecasting remains unverified. Passed 15 tests with one historical snapshot skip. Independent latest-window counts matched for JE Root (19,836 peer innings) and JM Anderson (14,909).

## 2026-12-29 | Analytics correctness review

Verified standard limited-overs quotas and targets by default in toss analysis (IPL 1,185 decisive matches, previously 1,195). Separated placement games from title knockouts and aligned case handling. Labelled the full-span peer benchmark including the player. Ten suites passed with 98 successes and 3 historical-data skips. Next decision is whether historical comparisons need per-window peer benchmarks.
