# WPL 2027 V5.1 validation · 31 December 2026

Select WPL 2027 · v5.1 in `data/social/review.html`. The private
`data/wpl-2027/v5.1-review.zip` contains index.html, standalone.html,
captions, evidence, cover and slide sheets, alternating V5/V5.1 cover
pairs and 360 × 450 previews. Only the owner can decide on each version.

## What changed

The local V5 input had 24 PNGs. Combining the recurring finalist with the
title timeline and folding the champions’ seed sequence into the first
card reduced this to 22. The finals score table replaces a league trend.
X has eight single drafts, one single-post comparison and one two-post
scoring thread. Instagram has one graphic and nine carousels. Ordered
media groups bind every slide to a post. Validation still checks every
file and requires the full evidence replay.

The campaign audit found ten different cover treatments and no adjacent
identical chart types. Question and ratio covers still share the same
large-number design. Four contribution charts, four lines and three
paired comparisons recur. The audit detects exact openings, explanations
and displayed comparisons. It cannot establish semantic originality.
The selection rules use the underlying relationships and available room.
They do not optimize all decks jointly.

## Evidence and rounding

The [V5 reconciliation](WPL_V5.md) still applies. No underlying rate
calculation changed. Contributions of −0.013561, +0.164684 and +0.302512
sum to +0.453635 runs per over. Death overs account for 66.69%, shown
as 67%. The share describes scoring and exposure together. Suppress
shares when offsets are substantial or the total approaches zero.

MI’s death differential fell from +3.30538 to −0.30919, a change of
−3.61457. Rounded components +1.24 and −4.85 give −3.61. Subtracting
rounded endpoints would give −3.62. GG improved by 4.125, displayed
components +2.21 and +1.92. RCB's title split compares two seasons
with two. DC's four regulation totals are listed first against the
opposition, irrespective of batting order. They are not victory margins.
The 2027 squad and fixture registry was checked on 30 December 2026.

## Inspection and reproduction

Inspected every 1080 × 1350 PNG and mobile preview. Corrected oversized
comparison panels and the partial-width boundary stack during proofing.
No visible clipping or collisions in final proofs. The RCB seasonal card
is the densest. MI's +0.02 marker sits almost on zero, so the direct
label matters. Attribution is small at phone width.

48 targeted tests passed including archive and browser checks. IPL and
BBL checks use one team each through profile, layout and markup generation.
Long-label and extreme-value cases check layout fallback. Only WPL received
the complete visual inspection. All 20 platform checks passed and remain
pending. Edge loaded 22 images and 35 links in both extracted HTML variants.

Use the [V5 prerequisites](WPL_V5.md) and run
`python -B -m examples.wpl_v5 --refine --render` with unused export folders.
Omit --render to repackage pending proofs. Run
`python -B -m cricsheet_lakehouse.review --check` to refresh the shared
dashboard. Add tests.test_series to the V5 test command and set CATALOG_DB
to the analytics database and IPL_RUN to the matching archive directory.
