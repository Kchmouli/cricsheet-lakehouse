# CricByNumbers campaign review · 31 December 2026

Open [the ten covers and five comparisons](data/social/wpl-2027-comparison.html) or
[the review queue](data/social/review.html). Choose **WPL 2027 · v4**. The contact sheet
shows the first two slides of every deck. Select a thumbnail for a 360 px preview,
full-size artwork, a comparison with the other edition and slide notes. Notes stay
in the browser, keyed to version, platform and slide. They have no decision status.
Select X or Instagram for exact copy. All 20 platform versions await owner review.

## Audit and editorial choices

| Original | Problem | Revised treatment |
| --- | --- | --- |
| Introduction | Fixture count showed zero, then a venue tangent. The headline used a gendered cliché. | The trophy timeline and the repeated finalist tell one story. The caption counts the registry fixtures, including playoff slots. |
| Evolution | First-innings headline over overall run rate. Venue rotation offered as an explanation for chase outcomes. | Separate series show death scoring, first-innings mean and dots. Each labels a reversal. |
| Venues | Small mismatched columns and an implied chase advantage. | Compare archive counts, then show the regulation chase fraction. A successful defence average describes a subset. |
| Opening match | Head-to-head, player milestones and a toss claim competed with phase analysis. Both signs had similar bar lengths and directions. | Compare the same phase against all opponents. Decompose the largest gap, give the closest phase and then restrict results to direct meetings. |
| Champions | League-stage team rate conflated with bowler economy. Four editions encouraged overstatement. | Count league leaders who won, plot champion seeds, then compare pooled league-phase rates against teams missing the playoffs. |
| Bengaluru | Mixed a career win percentage, league points and a stale middle-over deficit. | Follow league results into the change of sign in middle overs and finals conversion. |
| Mumbai | Historical high win rate hid a decline. | Compare the first and latest league rates, death performance and roster continuity. |
| Delhi | Repeated the same champion comparison as the other clubs. | Separate final appearances from trophies and inspect league form. |
| Gujarat | A long-run death deficit was assumed to persist. | Show the change in league wins and the powerplay reversal. |
| UP | A Super Over win went missing. Squad changes were treated as tactical evidence. | Count the official winner and show squad turnover separately from historical results. |

The original X and Instagram copy reused the same paragraphs. Revised X posts
carry the figures, comparison scope and attribution. Instagram adds interpretation
and sample limits to the visual sequence. A2.2 retains the private wordmark,
ivory, red, Playfair and Inter. The original final-point accent and fixed four-year
strip gave way to tied rank highlights, direct labels, common win-rate scales,
a central zero and explicit signs. Accent indicates focus. Direction also uses
position and text. The original review page had platform switching and a carousel
but lacked campaign health, per-slide comparison and notes.

## Evidence and boundaries

- [Findings](cricsheet_lakehouse/story_findings.py) hold scoped IDs, values,
  comparisons, direction, samples, ranks, deltas, qualification and limits.
  Counts and rate components are supplied where available. Match IDs resolve
  through the revision map in each story. The official registry hash covers
  schedule, aliases and post-auction status. A squad observation comes from
  the registry. Its denominator counts players, while the accompanying match
  IDs supply historical context only.
- [Selection](cricsheet_lakehouse/wpl_cards.py) scores sample, effect size,
  originality, audience interest, simplicity, chart fit and relevance. The weights
  are editorial heuristics. The score has no predictive interpretation. Equivalent
  numeric comparisons are deduplicated within each subject. A ranked candidate
  may supply context where the brief calls for a specific comparison. The fixture
  preview prioritizes the widest like-for-like phase gap. Club profiles let
  alternative leads compete. Top-scorer share measures concentration by innings,
  without assuming the same player led each time.
- League wins count a decided Super Over. Scoring excludes extra innings.
  League ordering uses wins then full-quota NRR for exhausted innings, including
  the short unsuccessful chase with a retirement. Net phase rate uses actual
  legal balls and team runs in both directions. Batting first means one first
  innings per match. Dots count deliveries yielding zero team runs. Early chases
  can change the sample at the death. The championship comparison weights
  by balls, so it can differ from an average of season rates. No inference about
  causes, toss benefit or current team selection follows from these comparisons.
- The general research mart's historical proxy standings and previously exported
  reports are unchanged. Use the revised campaign's calculation for these decks.
  Four completed editions give only four independent title outcomes. The registry
  reflects the [post-auction list](https://www.wplt20.com/cms/files/vnnp2s7xqnss/11URzu4iuoeht1sY581WOV/1313ebbc0893401f90101682f5e32a9b/TATA_WPL_2027_-_Playing_Squad_-_28.10.2026.pdf)
  and the [Wankhede revision](https://www.wplt20.com/news/article/wankhede-stadium-to-host-mumbai-leg-of-tata-womens-premier-league-2027).
  Recheck withdrawals, trades and any new fixture advisory before release.
  The seven-day warning is a review reminder.
- [Charts](cricsheet_lakehouse/story_graphics.py) cover this campaign's
  timelines, hero numbers, bars, paired rates, seasonal lines, signed comparisons
  and squad splits. Long series can fall back to a labelled observation. Detailed
  player matchup charts, scatterplots and live scoring timelines remain outside
  the campaign. Cross-league checks exercise shared calculations and graphics.
  The WPL adapter still owns team aliases, stable deck keys, edition size,
  standard T20 format, the local registry path and preseason date gate.
  The legacy composer exists only for replay of preserved v2 exports.

## Proofs and tests

Inspected all 31 originals and all 27 final cards at native size and in mobile
sheets. The intermediate proof wrapped the rightmost year and value. Non-wrapping
labels corrected it. The signed four-season cards have the tightest vertical
spacing. Credits remain smaller than the data labels. Browser previews simulate
phone sizes, without platform recompression. Repeated screenshots in one session
must match byte for byte. Across Edge sessions the image test permits at most
100 changed colour channels out of 5,832,000 and at most three levels per channel
to accommodate antialiasing.

The local checks replay the 88 archive revisions, compare regulation phase
totals, legal balls, dots and outcomes and exercise selected IPL and BBL teams.
Synthetic cases change results, names, sizes, phase gaps, titles, direction
and coverage. All v4 exports have separate evidence and caption files under
`data/social/a2-wpl2027-v4-*`. The intermediate layout proof is outside the queue.

From the repository root with the existing brand pack, Edge and cached Playwright,
use a fresh prefix on every revision. The following example prepares another
private export and replays checks. No action records a decision.

```powershell
uv run --offline --no-project --with playwright python -B -m cricsheet_lakehouse.wpl_cards --prefix a2-wpl2027-next
.\.venv\Scripts\python.exe -B -m cricsheet_lakehouse.review --check
$env:CRICKET_RESEARCH_ROOT = 'data'
$env:STORY_BROWSER = '1'
uv run --offline --no-project --with playwright python -B -m unittest tests.test_story_engine
```

The archive replay test targets the v4 reference folders. If the catalog or
registry changes, verify the difference before preparing a new reference.
Keep the populated registry, drafts, notes and approval ledger private.
