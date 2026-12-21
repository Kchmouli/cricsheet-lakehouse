# Cricket Explorer review

Scope covers ingestion, analytics definitions, user experience and test
coverage. This is a repository review with local validation. No external
reviewer has signed off.

## What makes a comparison useful?

[Cricket Head to Head](https://www.crickethead2head.com/about) already offers
filtered player matchups. [CricViz](https://cricviz.com/data-science/) describes
contextual impact models. The opportunity here is to publish the calculation,
coverage and sensitivity alongside each result. These examples do not establish
that a particular statistic is unique.

## An example from the 2008-2026 IPL snapshot

How did Virat Kohli score relative to the other batters in the same innings
and over range? Differences are runs per 100 balls. The second cutoff removes
more short comparisons. [Formula and API](API.md#scoring-pace-vs-teammates).

| Overs | Gap at 6+ teammate balls | Balls included | Gap at 12+ | Balls included |
| --- | ---: | ---: | ---: | ---: |
| 1-6 | -4.55 | 2682 / 2684 | -4.85 | 2607 / 2684 |
| 7-15 | -12.65 | 3396 / 3407 | -12.85 | 3389 / 3407 |
| 16 onward | +10.30 | 797 / 835 | +8.94 | 619 / 835 |

The direction held across both cutoffs. The late phase loses 178 balls when
the threshold rises, so that estimate depends more on which innings qualify.
The original deliveries from 1,242 IPL files reproduced all six differences.
This checks computation. It does not control for which bowlers each player
faced, role, wickets, chase requirements or survival to the last overs.
Avoid interpreting a gap as runs won or lost for a team.

## Prioritized findings and acceptance checks

1. **Make definitions visible.** Spark phases use source powerplay intervals
   in phases.py. The local catalog uses fixed bands, including in shortened
   games. Keep distinct labels. Test a shortened innings and a missing
   powerplay before adding an official powerplay toggle.
2. **Expose freshness and revisions.** The operational feed windows cover
   missed runs. Older corrections can still require the full reconciliation
   described in [operations](OPERATIONS.md). Display the last successful
   refresh, latest match date and last full reconciliation separately.
   Verify with an empty recent feed and a corrected older scorecard.
3. **Check cohorts before ranking.** Venue spelling fragments samples.
   Add reviewed venue identifiers with original labels retained. Show how
   many innings are excluded, and suppress rankings for thin samples.
4. **Make results traceable.** Add an expandable innings list with match links,
   batter and peer runs and balls, plus each contribution to the gap. Match
   the totals to the phase summary and permit export of filtered evidence.
5. **Test context before prediction.** Compare scoring and dismissal risk
   in the first 12 legal deliveries after a wicket, matched on over, wickets
   remaining and innings. Separate chases by required rate and exclude
   missing or revised targets until target history is validated. Use held-out
   seasons and match-level resampling before making predictive claims.
6. **Separate release checks.** Keep offline fixtures fast. Run historical
   catalog, browser and Spark checks against a pinned snapshot before a
   release. A skipped suite supplies no evidence about that layer.

The UI checks cover reset behavior, rankings, team selections, scorecard
navigation, chart interaction, the two cutoffs and mobile layouts. Keyboard
and viewport simulations still need real-device and screen-reader review.
