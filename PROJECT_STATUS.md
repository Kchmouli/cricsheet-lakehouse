# Project status

**Checkpoint 2026-12-26.** [v0.6.0](https://github.com/Kchmouli/cricsheet-lakehouse/releases/tag/v0.6.0)
published at 34fd6b3. Both asset hashes verified. All 122 acceptance
tests passed without skips. Both browser suites and the isolated wheel
passed. Existing schema 5 catalogs need no migration.

- [Editorial shortlist](API.md#editorial-shortlist) ranks 616 eligible
  historical IPL candidates across eight topics before review filtering.
  The default preview selects eight distinct stories. Review history
  stays local. No publishing or approval is automated.
- [Historical replay](REPLAY.md) validated 11,894,730 deliveries.
  Keep regressions pinned to version zero, including the Gold sources.
  Explorer serves 23,645 historical matches excluding void fixture 1473495.
- Four ambiguous squad entries remain unresolved. Revised chases remain
  excluded from pressure analysis. Treat rankings as descriptive.
- Launch local dashboards with `Open Explorer.cmd` or an offline IPL export.
  [API and measures](API.md) | [IPL guide](LIVE.md) | [Operations](OPERATIONS.md)

**v0.7.0 in development.** [Coverage and contextual drafts](COVERAGE.md)
support five measures in all 18 observed catalog groups. The local
inventory is data/coverage-v1.html. [Advanced T20 discovery](COVERAGE.md#advanced-t20-discovery)
now accepts named six-ball T20 and IT20 events. Of 38 domestic labels,
29 generated candidates. The other nine yielded
[scorecard highlights](COVERAGE.md#single-matches-and-short-tournaments).
[ODI profiles](COVERAGE.md#odi-profiles) cover middle-over economy,
paired acceleration and high required rates in chases. [Test fourth innings](COVERAGE.md#test-fourth-innings) now
covers 685 innings. [Test recovery](COVERAGE.md#test-recovery) covers 850
stands. [Test bowling](COVERAGE.md#test-bowling) covers 6,203 qualifying
bowling innings. [Domestic one-day profiles](COVERAGE.md#domestic-one-day-profiles)
cover seven of nine competitions. [Domestic multi-day profiles](COVERAGE.md#domestic-multi-day-profiles)
cover eight men's competition labels. The [format inventory](COVERAGE.md#content-coverage-by-format)
includes 17 international MDM fixtures. [International ODM](COVERAGE.md#international-one-day-profiles)
and [Hundred](COVERAGE.md#hundred-profiles) profiles now cover the last two
format gaps. The [preview queue](COVERAGE.md#fixture-preview-queue) reads local schedules.
[Advanced previews](COVERAGE.md#advanced-scheduled-previews) support format-specific profiles.
[Fixture discovery](COVERAGE.md#fixture-discovery) supports eight calendars.
The [editorial calendar](COVERAGE.md#daily-editorial-calendar) ranks local drafts.
[X threads and Instagram carousels](COVERAGE.md#x-and-instagram-drafts) support
[automatic format selection](COVERAGE.md#automatic-format-selection).
[Owner review log](COVERAGE.md#owner-review-log) tracks X and Instagram separately.
[Launch checklist](LAUNCH.md) and reserve drafts are ready for review.
[Visual review](COVERAGE.md#visual-review) shows platform decisions locally.
[Editorial freshness](OPERATIONS.md#editorial-freshness) checks source changes, refresh age and expected fixtures. [Scorecard checks](OPERATIONS.md#compare-scorecards) compare winners, innings and selected player figures.
[Historical approvals](LAUNCH.md#historical-evidence-before-approval) allow dated Cricsheet evidence during source delays. Current claims remain on hold when data is missing.
[Daily workflow](LAUNCH.md#proposed-launch-gate) uses today or tomorrow in IST. Advance generation requires explicit owner absence dates.
[Ten-ball scoring](LAUNCH.md#ten-balls-without-a-four-or-six) verified on 413 eligible innings across 78 matches.
[Matchup scouting](LAUNCH.md#rank-matchup-performances) tested across 90 eligible matches. [Weekly recommendations](LAUNCH.md#weekly-recommendations) connect fixture requests to archive cards. [Weekly validation](LAUNCH.md#validate-weekly-cards) found six passes and one copy warning. Regenerate rehearsal examples only when due. Squad data remains missing.

[Working agreement](AGENTS.md) | [Roadmap](ROADMAP.md) | [Recent work](SESSION_LOG.md)
