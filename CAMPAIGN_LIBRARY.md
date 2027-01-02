# WPL 2027 preseason editorial review

Open `data/wpl-2027/wpl-production-standalone.html` or extract
`data/wpl-2027/wpl-production.zip` and open index.html. The production
selection contains ten requested drafts plus UP Warriorz and two official
fixture or venue checks. All 56 entries have production captions.
The calendar proposes one WPL story each day with #45 and #41 covering
the two fixture holds. Seven launch drafts remain alternatives. The calendar
does not change with checkbox selections. The original ranked research
library remains in `data/social/wpl-library.html`.
Search by team or player, filter by series or dependency and select stories.
Selections persist in local browser storage where available. Use JSON
export and import to move a shortlist. Open the graphic at full size or expand the
evidence for denominators, comparison samples and source match IDs.
Each story JSON carries the archive hashes. The main `data/social/review.html`
links to the library and excludes stories blocked on both platforms.

## Review workflow · 2 January 2027

1. Open the production package. The 22 slides in
   `data/social/wpl-contact-sheet.pdf` show the original 13 proposals.
   The ZIP's `proposed-calendar.json` gives the primary for each date in IST.
   The two lists differ on the dates below.
2. Match the primary's stable ID to the local production folder shown in the
   evidence link. Check the headline, ordered graphics, caption, sample,
   historical seasons, attribution and potential duplication. Use the source
   workspace for preflight. The ZIP contains review copies.
3. From the repository root, check both platforms with the exact folder path.
   Replace the placeholder with the full versioned directory printed in the
   package. A failed check blocks use. Review warnings and the decision
   field even when the command succeeds.

   ```powershell
   $draft = 'data/social/<production-folder>'
   python -m cricsheet_lakehouse.approval $draft x check
   python -m cricsheet_lakehouse.approval $draft instagram check
   ```

4. Only the owner may record decisions or publish manually. A fresh
   version needs new platform decisions. Follow the [launch checklist](LAUNCH.md)
   and [owner rules](DOT_INSTRUCTIONS.md). Do not infer publication from
   a proposed date, a shortlist or a successful preflight.

| Proposed date | Historical primary | Held selection |
| --- | --- | --- |
| 10 January | #45 Richa Ghosh at the death | #12 venue preview |
| 13 January | #41 Amelia Kerr at the death | #21 opening fixture |

The squad alternative #19 has no primary slot. The ZIP's
`original-launch-inventory.json` preserves the earlier plan and reserves.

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

The 31 December replay requires the local [research inputs](EDITORIAL_VALIDATION.md),
catalog, Cricsheet archives, `data/wpl-2027/wpl.sqlite`, matching registry,
private `data/wpl-2027/production.json`, launch inventory, configured A2.2
pack, Playwright and Edge. A clean Git clone lacks those private inputs.

From the repository root run `python -B -m examples.wpl_production` only
when regeneration is needed. It compares the original library against
the fixed 2026-12-31 replay, renders missing production drafts, rechecks
both platforms and rebuilds the review files. Preserve earlier review
packages before regeneration. Stop on a mismatch and retain the original
exports. New copy or evidence needs a fresh version.

The separate `examples.campaign_library` command defaults to the current
IST date. To recreate missing original folders for this specific replay,
use the original inputs and the fixed date in an isolated working copy.

```sh
python -B -c "from examples.campaign_library import library, render; render(library(as_of='2026-12-31'))"
```

Validate the standalone file alone in an empty directory with networking
disabled. Extract the ZIP separately and check both pages, all 92 images,
caption files, evidence links and shortlist round trips. The 31 December
package passed these checks. Keep populated outputs outside Git.
