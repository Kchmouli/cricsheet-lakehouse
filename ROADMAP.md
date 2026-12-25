# Product roadmap

Priorities as of 2026-12-25. Future version labels are proposals.
Use [project status](PROJECT_STATUS.md) for the active scope.

## Verified foundations

- MS01: Original Databricks implementation inspected.
- MS02: Architecture, dependencies and reuse decisions documented.
- MS03: [Clean historical replay](REPLAY.md) verified.
- MS04: First documented open-source release published.
- Released: v0.1.0 pipeline foundation, v0.2.0 IPL analytics and offline
  dashboard, v0.3.0 multi-competition Cricket Explorer.

- v0.4.0: [Contextual analytics and replay](CHANGELOG.md).

- v0.5.0: [Chase pressure](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.5.0).

## Next releases in order

| Version | Scope | Completion evidence |
| --- | --- | --- |
| 0.6.0 | Find noteworthy statistics automatically. | Ranked candidates with sources, coverage, sensitivity checks and duplicate detection. |
| 0.7.0 | Generate local graphics and captions. | Reproducible, attributed draft posts linked to supporting records. |
| 0.8.0 | Schedule and publish approved content. | Approval queue, manual fallback and explicit authorization before external posting. |
| 0.9.0 | Engagement analysis and multilingual content. | Measure audience response and check numerical consistency across languages. |
| 1.0.0 | Reassess public dashboard and API. | Use audience evidence, cost estimates and a security review before deployment. |

Keep quality, reliability and documentation part of each milestone. Prefer
local workflows and free options. Recheck platform terms and cost before
integration. Public hosting is deferred.

## Analytics catalogue

These 48 topics guide research across releases. Coverage varies by format
and season. The next editorial priority is to test responses to dot balls
and boundaries before expanding to model-based stories.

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
