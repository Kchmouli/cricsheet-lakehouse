# Player-excluded editorial review · 31 December 2026

Run `python -B -m examples.strategy_review --relationships` with the
[phase review inputs](PHASE_REVIEW.md). The local WPL and IPL outputs
are in data/editorial-reports. Open index.html for each league. The
comparison sheets use the previous phase-strategy exports. A checkout
without those exports falls back to strategy-review when its revisions
match. Retain the phase-strategy inputs for the exact comparison.

| Measure | WPL | IPL |
|---|---:|---:|
| Primary report cards, previous → revised | 24 → 18 | 26 → 21 |
| Team leads changed | 0/5 | 0/10 |
| Ranked alternatives | 15 | 28 |
| Separate player proofs | 3 | 12 |
| League graphics | 1 | 2 |

The previous team leads survived selection. Historical transformations
end with evidence from the comparison period. A single-season player
cannot account for that movement. For same-season contrasts only the
stronger phase and larger positive component qualify for player support.
An individual can instead lead a separate recommendation. Three alternatives
at most are shown. Related rules for the same phase set and repeated
player-role claims are collapsed. This is heuristic deduplication.

## Calculations

Open research.json at team → evidence → phase → players → bat or bowl
→ first or last → comparisons. Season uses all qualifying group games.
Matched uses Cricsheet team lists, including appearances with no phase
opportunity. A recorded delivery also establishes participation. If
the team list misses that observation the matched comparison is flagged
and cannot be promoted. These are participation records, not evidence
of injury or selection decisions. Eleven nonstandard or undecided IPL
games remain excluded. The WPL data ends 5 February 2026, IPL 31 May 2026.

* Batting uses batter runs × 100 divided by non-wide balls. Extras are
  excluded. Dots count balls without batter runs. Boundaries exclude
  all-run fours and sixes. Shares use total batter runs and balls.
* Bowling uses six times charged runs divided by legal balls. Credited
  wickets exclude run-outs. Team differentials still use all team runs.
  Rate gaps are player minus rest. Lower economy is favourable.
* Each side needs 30 balls and the player needs three observed games.
  Missing denominators produce nulls. Four latest phase/overall views
  lacked usable exposure and were withheld from lead selection. Support
  must clear the advantage threshold in both scopes. Rates are rounded
  after calculation. Allocation and effectiveness use the original
  per-six basis for comparability.
* Grace Harris scored 172 off 100 powerplay balls. Her RCB teammates
  made 186 off 190, a strike rate of 97.89. The rate difference was
  74.11. Finn Allen's teammates scored at 127.07 over 13 qualifying
  games and 137.01 over his ten appearances. In the WPL powerplay
  Marizanne Kapp conceded 124 from 144 legal balls (5.17 per over)
  versus 223 from 144 (9.29) for the other bowlers.

The league charts use one absolute maximum across all pages in each
league. Darker fills indicate larger magnitudes. Signed numbers remain
visible. Team abbreviations come from examples/league_abbreviations.json.
Stacked contributions require positive components. Offsetting changes
retain signed bars. A first-to-last contrast compares phases within a
season, not changes across seasons.

## Checks

63 tests passed using the [phase review suite](PHASE_REVIEW.md) plus
tests.test_editorial and tests.test_player_comparisons. The added archive
test recomputes both scopes from raw deliveries for each endpoint, checks
lineups, balls, runs, dots, boundaries, bowling wickets and rates and checks
matrix equality to the independently verified prior reports. Tests cover
reversed discipline, missing players, ties, unequal exposure and sample
gates. Both reports rendered at 360px and their image and link targets
were checked. Visual inspection included player and team proofs, league
graphics and signed versus additive charts. Ruff passed on the changed
analysis, report and test modules.

## Publication blockers

These are private proofs without owner decisions. The existing review
dashboard and previous approvals do not authorize these assets. Before
publication, recheck any prospective fixture and roster claims against
the current organizer registry, and obtain owner decisions for the exact
platform exports. Do not publish a missing-exposure comparison.

## Optional improvements

Review the scoring weights against owner ratings. Review text similarity
beyond shared claim identifiers. Some headlines retain template phrasing.
The current evidence does not establish causality. No new competitions
or data feeds were introduced.
