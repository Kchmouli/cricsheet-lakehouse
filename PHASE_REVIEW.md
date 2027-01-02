# League phase research · 31 December 2026

Run `python -B -m examples.strategy_review --relationships` with the
[prior strategy reports](STRATEGY_VALIDATION.md), their unchanged source
revisions, the V5.1 exports, the local brand pack, Edge and Playwright.
Open `data/phase-strategy/{wpl,ipl}/index.html`. The prior reports remain
available. comparison.png pairs covers and all-slides.png pairs decks.
league-1.png and, where needed, league-2.png are standalone proofs.
These reports do not enter the decision ledger.

## Evidence

The WPL 2026 league stage supports all six proposed comparisons. Ranks
use unrounded team runs per six legal balls minus opponents' equivalent
rate. Overall rates pool deliveries. They are different from official NRR.

| Observation | Recalculation |
|---|---|
| RCB ranked second in each phase and first overall | +1.40, +0.80, +2.00 and +1.19 overall |
| MI led the middle and came last in the powerplay | +1.56 and −2.25 |
| DC finished last in the middle and first at the death | −1.08 and +2.06 |
| MI scored fastest at the death but fell behind | 11.11 scored, 11.42 allowed, net −0.31 |
| RCB powerplay change from 2023 | +0.02 scored and 1.67 fewer allowed |
| Gujarat powerplay change from 2023 | +2.21 scored and 1.92 fewer allowed |

Calculate differences before rounding. MI's middle versus powerplay
gap rounds to 3.81 while the displayed contributions sum to 3.80.
The 2023–26 comparison includes standard decided league games only.
WPL has 88 verified archive games including playoffs and IPL has 281.
Eleven IPL games are excluded. Match identifiers and season denominators
appear in research.json. The revision map and coverage are in evidence.json.

## How the reports changed

The earlier team selector compared one historical change against an
existing editorial priority. This version scores league relationships
and player contrasts together. All 15 team sections use the same rules.
The other five WPL sections retain their existing subjects and templates.
WPL has 65 candidates and 24 cards across ten sections. IPL has 82
candidates and 26 cards across ten sections. The comparison graphics
are additional. RCB's lead moved from title seasons to league-wide
consistency. Mumbai's IPL report promoted Tilak Varma's death scoring
above its earlier team trend. UP's league report highlights deficits
in every phase and keeps the squad breakdown in supporting text.

A team needs four observed matches and 60 legal balls on each side.
Reliability saturates at 150 balls. A wide phase spread needs at least
half the rank range and 0.75 runs per over. Near-zero differences cannot
qualify as large reversals. Shared ranks remain visible. Support increases
priority by up to 0.45 and repeated story types incur a capped penalty.
These weights are editorial heuristics. The deterministic order affects
diversity. Player fame is not estimated.

## Player interpretation

The player mart reconciles runs, balls, dismissal or wicket counts and
boundaries to team innings by phase. Each report compares first and last
observed seasons, including 629 WPL and 1,816 IPL player-role comparisons
across phases and overall. These are not distinct people. Batting rates
use bat runs per six non-wide balls. Bowling economy uses charged runs per
six legal balls. Player dots count no runs off the bat or none charged
respectively. Bowling boundary percentages count boundaries per legal
ball exposure. Position is the mean recorded batting slot in participating
innings. Compare shares within the same role and phase.

Players need 30 balls in three matches to qualify. Featured players also
need at least 15% of balls and a favourable rate gap of 0.5 per six.
For comparable returning players, change in share times average rate
measures opportunity. Change in rate times average share measures
effectiveness. These sum to the change in weighted rate. First-only and
last-only contributions remain separate. Absence cannot establish why a
player missed a phase. No estimates of selection intent or causality.

## Verification and limits

55 tests passed with archive and browser checks enabled. Add
`tests.test_phase_research` to the previous suite. A separate outcome-table
aggregation reproduces team batting rates, runs allowed and batting and
net ranks for all 240 team-season views. Player shares sum to one and
returning contributions reconcile. Synthetic cases cover changing phase
order, league size, ties, low exposure, missing phases and season cutoffs.
The cutoff is by completed edition, not a historical source snapshot.

The adapter accepts contiguous T20 intervals consistent with the existing
mart. The supplied reports use the existing three phases. The independent
outcome-table regression uses those phase columns and single-calendar-year
editions. League cards paginate at five teams and three phases. Initials
are derived when no verified alias is configured. Story language remains
templated and player appearances depend on archive coverage. The 360px
browser checks and visual previews do not replace owner editorial review.
