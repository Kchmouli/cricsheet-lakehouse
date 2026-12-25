# Project status

**Checkpoint 2026-12-25.** [v0.4.0](CHANGELOG.md) packages contextual
analytics, interactive charts and the historical replay command. Check the
[GitHub releases](https://github.com/Kchmouli/cricsheet-lakehouse/releases)
for published assets. Upgrade the local catalog before starting Explorer.

- Historical browser checks now accept CATALOG_DB. Keep all regression
  inputs on version zero, including the sources linked by Gold manifests.
- All four original milestones are verified. [Historical replay](REPLAY.md)
  landed 23,646 matches and validated 11,894,730 deliveries. Explorer serves
  23,645 matches after excluding void fixture 1473495.
- Both browser suites passed at 1280 and 390 px. A clean installation
  verified the templates, acceleration rates and recovery counts.
- Four ambiguous squad entries remain unresolved. Keep fixed over bands
  separate from source powerplays. Treat overlapping recovery windows and
  longer batting cohorts as descriptive samples.
- Local access: launch `Open Explorer.cmd` or open an existing offline IPL
  export. [API and measures](API.md) | [IPL guide](LIVE.md) | [Operations](OPERATIONS.md).

**v0.5.0 published.** [Chase pressure](API.md#chase-pressure) is available
on main. Standard six-ball targets were checked at 2, 5 and 10 overs left
across 1,242 IPL fixtures. Revised targets remain excluded. [Batter pressure](API.md#batter-pressure)
now covers five pre-delivery bands with minimum samples and dismissal rates.
All 89 acceptance tests passed without skips. The clean wheel and both
browser suites passed. Batter runs and balls reconciled across 130,119
historical and 130,222 working batter innings after a team join fix.


**v0.6.0 in development.** [Local IPL discovery](API.md#local-ipl-discovery)
ranks 38 pressure comparisons in the historical snapshot. With matching by over and
wickets, 11 of 38 met the default overlap and direction checks. [Review history](API.md#avoid-repeating-stories)
now filters repeated stories locally. [Next-delivery rates](API.md#next-delivery-boundary-rates)
yielded eight batter and 163 bowler comparisons at 50 attempts per group.
[Scoring profiles](API.md#boundary-dependency-and-strike-rotation)
cover 140 batters for boundary share and 103 for rotation at the default
thresholds. [Collapse analysis](API.md#first-innings-collapse-and-recovery)
found 64 recoveries in 224 assessable IPL first innings. [Finishing under pressure](API.md#finishing-under-pressure)
covers 584 qualifying IPL chases and 16 batters at the default thresholds.
[Team scoring share](API.md#team-scoring-share) covers 166 IPL team
seasons and 167 leaders including a tie. The [editorial shortlist](API.md#editorial-shortlist)
selects across eight topics from 616 eligible historical candidates before
review filtering. Next, validate v0.6.0 for release. Keep dashboards local. Prioritize
social content over public hosting. No paid services or automatic publishing
assumed.

[Working agreement](AGENTS.md) | [Roadmap](ROADMAP.md) | [Recent work](SESSION_LOG.md)
