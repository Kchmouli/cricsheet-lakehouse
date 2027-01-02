# Private strategy review · 31 December 2026

See the [preimplementation audit](STRATEGY_AUDIT.md). With the local data,
brand pack, Edge and Playwright available, run
`python -B -m examples.strategy_review`. Open index.html in each
`data/strategy-review` subfolder. Regeneration replaces these private
reports. It leaves campaign exports, the approval dashboard and decisions
untouched. Each report has evidence.json with revision hashes, exclusions,
raw denominators, ranks, candidate components, selected cards and scope.

| Last four editions | WPL | IPL |
|---|---:|---:|
| Last included game | 5 Feb 2026 | 31 May 2026 |
| Verified archive matches | 88 | 281 |
| Excluded | 0 | 11 |
| Phase and overall team-season rows | 80 | 160 |
| Ranked phase and overall candidates | 20 | 40 |
| Reports / cards | 10 / 21 | 10 / 20 |

## Evidence

Matched Cricsheet.org (ODC-By 1.0) archives by SHA-256 against local
marts. Recounted regulation deliveries, including byes and leg-byes in
team runs, excluding them from charged economy. Reconciled dates, winner,
legal balls, dots, batter balls, boundary events and runs, and wickets.
Super Overs affect decisions only. WPL league profiles use 80 group games.
Comparison win rates are among included decisions. They can differ from
official standings. Wicket counts depend on exposure.

All ten WPL V5.1 JSON replays matched. Sixty independent comparison checks
cover the finding vectors, displayed splits, contributions and final scores.
Examples include title seeds 2, 3, 2, 1 and RCB's two-season means +0.72
and −1.34. The all-opponent opener comparison includes knockouts. League
matrices exclude them. See [rounding reconciliation](WPL_V51.md).
The squad registry was retrieved 30 December 2026. Mumbai's seven incoming
players comprise six additions and one trade. The archive does not confirm
future selections. Registry dates were checked locally without refreshing
the organizer's information.

Mumbai scored fastest in the 2026 league death overs (11.11), yet allowed
11.42. The resulting −0.31 uses **team** runs allowed, distinct from
11.23 charged economy. Gujarat led the powerplay at +1.48 (8.83 versus
7.35). Net rates are calculated before rounding. UP's death differential
fell from +0.18 to −1.55. The squad change is subsequent context only.

## Validation and limits

50 tests passed with archive and browser options enabled, using the
[V5 suites](WPL_V5.md), tests.test_series and tests.test_league_strategy.
The latter covers extras, missing phases, ties, reversals and chart output.
Ruff passed on the five new modules. Checked rendered previews and both
league reports. Browser checks cover card overflow, selected label
collisions, contrast, signed scales and 360px page width. Tables and SVGs
scroll horizontally. Tied ranks can overlap in the bump chart. Use the
tables for exact values.

* Both runs use the existing six-ball T20 phase standard (1–6, 7–15,
  16–20). Reject incompatible recorded boundaries, revised or shortened
  games and unresolved results. Missing official powerplay metadata relies
  on the mart convention. This does not model alternate field restrictions.
* Discovery ranks net change, distance from the unweighted team mean,
  sustained direction, reversal and conflicting components or results,
  discounted for low ball counts. The priority comparison with legacy
  editorial scores is heuristic. Some original subjects and templates
  remain fixed. The IPL transfer covers team reports and league views,
  not WPL-specific registry or campaign verification.
* Conditional records and repeat bowlers' phase participation are descriptive.
  Usage flags require four team innings per endpoint and a 40-point change.
  They cannot distinguish injury, availability and tactical selection.
  No causal inference, live update, publication or owner decision is implied.
