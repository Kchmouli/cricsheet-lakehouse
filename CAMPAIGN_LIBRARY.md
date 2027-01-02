# WPL 2027 preseason editorial review

Open `data/wpl-2027/wpl-production-standalone.html` or extract
`data/wpl-2027/wpl-production.zip` and open index.html. The production
selection contains ten requested drafts plus UP Warriorz and two official
fixture or venue checks. All 56 entries have production captions.
The calendar proposes one WPL story each day with #45 and #41 covering
the two fixture holds. Seven launch drafts remain alternatives. The calendar
does not change with checkbox selections. Use `python -B -m examples.wpl_production`
with the private production.json and the original library to regenerate.
The original 56 remain available in `data/social/wpl-library.html`.
Search by team or player,
filter by series or dependency and select any combination of stories.
Selections persist in local browser storage where available. Use JSON
export and import to move a shortlist. Open the graphic at full size or expand the
evidence for denominators, comparison samples and source match IDs.
Each story JSON carries the archive hashes. The main `data/social/review.html`
links to the library and excludes stories blocked on both platforms.

## 31 December 2026 checkpoint

56 suggestions and 92 graphics. The 53 historical suggestions comprise
18 transformations, 14 player comparisons, nine phase contrasts, five
tournament histories, four league rankings and three contradictions.
Two player comparisons use matched league appearances and twelve use
the full league season. For example, Grace Harris made 172 off 100
powerplay balls while the other RCB batters made 186 off 190 in 2026.
Shabnim Ismail's 5.20 versus 10.27 economy comparison covers seven
matched Mumbai games. These comparisons describe contributions without
attributing team outcomes to a player.

Both platforms passed replay for all 53 historical entries. The browser
loaded all 92 images at 360 CSS pixels, with no horizontal page overflow.
The same team story rules produced 59 distinct IPL ideas including 22
player comparisons from the existing IPL report. IPL league pages share
a scale and include the overall metric.

## Publication blockers

Both fixture stories and the squad story are held on both platforms.
Reconfirm the fixtures, venues or squad against current official sources
and issue freshly verified versions before considering release. The current
versions intentionally fail preflight. No owner decisions were recorded.
Every story still requires separate owner review for X and Instagram.
Rerun the existing checks before using any draft. The page is a snapshot.

## Editorial limitations and optional improvements

Ranks combine existing phase priorities and rescaled tournament scores.
They are suggestions, not human ratings. Shared team and phase tags warn
about possible overlap. Read shortlisted captions together because similar
themes can use different tags. Future owner feedback could inform ordering.
Match counts refer to source coverage and may include wider historical
context. Consult the evidence for the exact denominator of each claim.

## Reproduce

Use the local inputs in [the comparison report](EDITORIAL_VALIDATION.md),
the WPL registry, A2.2 brand pack, Playwright and Edge. Run
`python -B -m examples.campaign_library` from the repository root for the
current preseason snapshot. Existing matching exports are reused. Changed
drafts require a fresh version directory. Replay uses each stored as-of date.
Keep generated private media and source data outside Git.
