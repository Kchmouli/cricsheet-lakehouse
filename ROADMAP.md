# Product roadmap

Priorities as of 2027-01-02. Future version labels are proposals.
Use [project status](https://github.com/Kchmouli/cricsheet-lakehouse/blob/main/PROJECT_STATUS.md) for the active scope.

## Verified foundations

- MS01: Original Databricks implementation inspected.
- MS02: Architecture, dependencies and reuse decisions documented.
- MS03: [Clean historical replay](REPLAY.md) verified.
- MS04: First documented open-source release published.
- Released: v0.1.0 pipeline foundation, v0.2.0 IPL analytics and offline
  dashboard, v0.3.0 multi-competition Cricket Explorer.

- v0.4.0: [Contextual analytics and replay](CHANGELOG.md).

- v0.5.0: [Chase pressure](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.5.0).

- v0.6.0: [Local IPL story discovery](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.6.0).

- v0.7.0: [On-demand cricket research and local drafts](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.7.0).

- v0.7.1: [Historical form, toss, knockout, bowling spells and critical insights](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.7.1).

## Current editorial priority

Review the [WPL production package](CAMPAIGN_LIBRARY.md) with one proposed
primary per day. Keep the three official verification holds in place.
Only the owner decides and publishes manually. Analytics, scoring and
visual development are frozen pending a new request.

## After the freeze

Use the [independent benchmark](INDEPENDENT_VALIDATION.md) for blind owner
review before changing scoring. Prioritize fixture relevance, repeated
angles across consecutive days and variety in model leads. Reserve fresh
unseen dates for subsequent scoring tests. Keep milestone claims on hold
when source coverage is stale.

## Next releases in order

| Version | Scope | Completion evidence |
| --- | --- | --- |
| 0.8.0 | Proposed scheduling and publishing workflow for approved content. | Verify approval tracking and manual handoff. Any external integration requires a separate owner decision and revised operating instructions. |
| 0.9.0 | Engagement analysis and multilingual content. | Measure audience response and check numerical consistency across languages. |
| 1.0.0 | Reassess public dashboard and API. | Use audience evidence, cost estimates and a security review before deployment. |

Keep quality, reliability and documentation part of each milestone. Prefer
local workflows and free options. Recheck platform terms and cost before
integration. Public hosting is deferred.

## Completed match and series reviews

Keep [evergreen stories](COVERAGE.md#daily-editorial-calendar) eligible on selected match days alongside previews and future recaps.

Implemented locally for 0.7.0 across men's and women's international, domestic and
franchise cricket wherever Cricsheet coverage permits.

1. After each successful refresh, compare new and revised match records
   with expected fixtures and pending reviews. Keep missing games pending
   across days. Use the actual match dates and disclose coverage gaps.
2. Once a final result and validated deliveries are available, review each
   match for a decisive spell, partnership, scoring shift or unusual player
   contribution. Compare against a relevant baseline and show sample size.
   Handle draws, ties and no-results explicitly. Never infer a winner.
3. For a series or tournament, confirm the competition edition, format,
   final fixture list and completion independently of the last file received.
   Account for cancellations and postponements. Hold the full recap until
   all played matches are verified. Report the result, recurring patterns
   and standout contributions. Distinguish champions from table leaders.
4. Rank insights for the daily X and Instagram queue. Review every eligible
   match without requiring a post for each. Generate drafts only within the
   existing editorial window. Require owner approval per platform.

Acceptance tests should replay late and out-of-order arrivals, an incomplete
series, a cancelled finale and a corrected score. Identical refreshes must
produce no duplicate reviews. Corrections must reopen affected match and
series reviews and require fresh approval for changed drafts.

## Analytics catalogue

See the [topic audit and prioritised backlog](ANALYTICS_AUDIT.md) for implementation, test coverage and daily selection paths.

These 48 topics guide research across releases. Coverage varies by format
and season. [Next-delivery responses](OPERATIONS.md#next-delivery-responses) are available
on demand for eligible T20 competitions.

| IDs | Topics | Evidence or dependency |
| --- | --- | --- |
| 1-4 | Batting, bowling, fielding and keeping, player matchups | Existing scorecards and player figures |
| 5-8 | Team matchups, venues, innings phases, partnerships | Existing team and innings data |
| 9-13 | Acceleration, chase pressure, post-wicket recovery, standings and champions, context adjustment | Existing measures with scope limits in [API.md](API.md) |
| 14-17 | Strike rotation, dot-ball recovery, boundary dependence, collapses | Identify opportunities, legal deliveries and wicket sequences |
| 18-21 | Finishing, bowling under pressure, spell effectiveness, partnership dependence | Define roles, pressure bands and spell breaks |
| 22-26 | Batting order, player dependence, toss advantage, captaincy decisions, knockout performance | Require verified captain and stage data for attribution |
| 27-30 | Form cycles, milestones, era adjustment, opposition strength | Define time windows, coverage and historical baselines |
| 31-34 | Expected runs, win probability, player impact, score forecasting | Validate on later seasons and report calibration |
| 35-37 | Pace versus spin, batter handedness, weather and pitch conditions | Additional player and venue observations |
| 38-40 | Auction value, fantasy projections, squad optimization | Prices, rules, rosters and player availability |
| 41-44 | Shot maps, speed and placement, movement and bounce, batting control | Tracking or annotated video |
| 45-48 | Drops and runs saved, catch difficulty, field positions, physical workload | Fielding opportunities, tracking or consented sensor data |

Use the [Cricsheet schema](https://cricsheet.org/format/json/) to check
what can be observed. [IPL statistics](https://www.iplt20.com/stats),
[ICC rankings](https://www.icc-cricket.com/rankings/faqs) and
[CricViz analysis](https://cricviz.com/broadcast-and-media/) provide
examples. Build independent measures and document missing inputs.

## Later possibilities

Predictive models with held-out evaluation, a grounded cricket assistant,
fantasy analysis, licensed live feeds and scouting tools. No commitments.
