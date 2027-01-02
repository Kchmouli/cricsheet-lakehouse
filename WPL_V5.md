# WPL 2027 editorial proofs and reconciliation

31 December 2026 · Private · Pending owner review

Open `data/wpl-2027/v5-review/index.html` or extract the entire sibling ZIP
and open index.html. Covers, every slide and alternating V4/V5 covers are
linked there. Each deck includes platform copy and story.json evidence.

## Reproduction

Use the same local archive, research mart, WPL registry, brand pack,
Playwright and Edge as [V4](WPL_VISUALS.md). From the repository root run
`python -B -m examples.wpl_v5 --render` once into unused V5 folders.
Omit --render to check existing pending drafts and rebuild the package.
Keep the original folders for replay. The composer selects V5 explicitly
with engine=5 to preserve earlier drafts.

In PowerShell run the following with Playwright installed.

```powershell
$env:CRICKET_RESEARCH_ROOT='data'
$env:STORY_BROWSER='1'
python -B -m unittest tests.test_story_v5 tests.test_story_engine tests.test_review tests.test_approval tests.test_brand
```

## Reconciling V2, V4 and V5

Cricsheet.org (ODC-By 1.0), 2023–26. The archive has 80 league matches,
four eliminators and four finals. Of 176 regulation innings, 67 used
fewer than 30 legal death balls. Early finishes count at actual exposure
for phase rates. There were no DLS reductions. Team runs allowed include
extras, so the V2 figure of 7.59 should not be read as bowler economy.
V2 franchise phase samples included knockouts. V4/V5 league profiles
exclude them.

* Match 1469306 on 24 February 2025 was tied in regulation. UPW won the
  Super Over. Count that result once and exclude tiebreak deliveries.
  V2 dropped it from league decisions and inferred overall losses by
  subtraction. RCB's 2025 league 3/7 (43%) and UPW's 2/7 (29%) both
  become 3/8 (37.5%). Across all stages RCB stays 18–17 (51.4%).
  UPW changes from 11–22 (33.3%) to 12–21 (36.4%). DC finished 22–15,
  GG 13–21 and MI 23–14. No unresolved ties or no-results remain.
* Standings apply full quotas to exhausted innings. The retirement in
  1358929 matters for MI's 2023 NRR (+1.711 versus proxy +1.495).
  The historical proxy tables remain separate. Champions qualified
  second, third, second and first. Only one league leader won.
* Four champions and eight teams missing the playoffs contributed 32
  and 64 league team appearances respectively. V2 averaged team-season
  differentials equally. V4/V5 pool runs and legal balls separately for
  each side of the differential. The death gap moves from 2.67 to 2.55.

| Group and method | Powerplay | Middle | Death |
|---|---:|---:|---:|
| Champions, equal | +0.109 | +0.936 | +1.554 |
| Champions, pooled | +0.109 | +0.928 | +1.426 |
| Missed playoffs, equal | −0.802 | −0.745 | −1.113 |
| Missed playoffs, pooled | −0.802 | −0.737 | −1.122 |

## What the evidence supports

* MI and RCB alternated titles. DC won 21 of 32 league games and lost
  all four finals. Four finals cannot establish why.
* Against all opponents MI's middle differential was +0.95 versus
  RCB's −0.16. MI scored 0.13 more and conceded 0.98 fewer per over.
* RCB's middle differential averaged +0.72 in 2024 and 2026 (+0.63,
  +0.80) versus −1.34 in 2023 and 2025 (−1.92, −0.76). These are equal
  season means. The league win rate rose from 25% to 75%, a gain of
  50 percentage points or 200% relative to the starting rate.
* MI's death differential fell each year (+3.31, +0.49, +0.02, −0.31).
  Scoring increased 1.24 but opponents gained 4.85. GG's powerplay
  moved from −2.65 to +1.48 with 2.21 more scored and 1.92 fewer
  conceded. These are arithmetic contributions. Opponent mix, chase
  length and team selection could also influence comparisons.
* Overall scoring rose from 8.08 to 8.54, up 0.45 before display rounding.
  Subtract unrounded rates throughout. Each phase contributes six times
  its runs divided by **all** season legal balls, differenced across
  endpoints. This includes changing exposure. Powerplay −0.01, middle
  +0.16 and death +0.30 reconcile to the same change as boundaries
  +0.13 and other runs including extras +0.32. First-innings means
  were 156.6, 153.1, 163.7 and 169.1.
* The V2 introduction's zero fixtures was a lookup error. The registry
  lists 20 league games and two playoffs in 2027, 11 per venue.
  Wankhede has no WPL sample. Kotambi saw 12 successful chases in 17
  games, which says nothing directly about winning the toss. UPW's
  28 October 2026 post-auction squad, checked 30 December, has ten
  retained players and eight additions. Neither intent nor the XI is
  established. Recheck fixtures and squads before release.

## Verification and limits

42 targeted tests passed with browser and archive enabled. Replayed all
ten drafts and exercised profile selection and graphic generation on the
largest available team sample in each of IPL and BBL. These are limited
transfer checks. Profile priorities use heuristics for magnitude, pattern
and title alignment. Other subjects retain structured editorial templates.
There is no calibrated human preference model or campaign-wide uniqueness
guarantee. The MI and GG follow-ups share a question but show opposite
component patterns.

Inspected 24 PNGs at desktop and mobile preview sizes. No visible clipping,
overlap, misalignment or contrast failure. RCB's four seasonal bars leave
the least mobile space. MI's +0.02 is almost invisible at zero, so keep
the signed label. Both local and extracted pages loaded 24 full-resolution
images, 20 caption panels and all 37 link targets. All 20 platform checks
were pending. No owner decisions were recorded.
