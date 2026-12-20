# Scorecard validation

The two external reference matches use numeric scorecard data from the
[2008 IPL opener](https://www.indiafantasy.com/cricket/ipl-2023/ipl-2008-first-match-scorecard-kkr-decimates-rcb-with-a-historic-win/)
and the [2024 men's T20 World Cup final](https://www.cricbuzz.com/live-cricket-scorecard/87878/rsa-vs-ind-final-icc-mens-t20-world-cup-2024).
Names are keyed by Cricsheet match-local labels. The 20 December 2026 snapshot
contains both fixtures. The comparisons read the ZIP and Delta independently.

| Match | First innings | Second innings | Result |
|---|---|---|---|
| 335982 | Kolkata 222/3 | Bangalore 82 all out | Kolkata by 140 runs |
| 1415755 | India 176/7 | South Africa 169/8 | India by 7 runs |

## Reference fields

In tests/scorecards.json, score arrays contain runs, wickets and legal balls.
Batting lines contain runs, balls faced, fours and sixes. Bowling lines contain
legal balls, runs conceded and credited wickets. Extras are grouped by type.
Each fall of wicket is a dismissed player and the cumulative score. The checks
cover 34 batting lines, 23 bowling lines and 28 falls of wicket per reader.
They do not verify fielders, dismissal descriptions, maidens or wicket times.

## Broader internal checks

The archive test covers 1,242 IPL fixtures through 2026 and 44 available 2024
men's T20 World Cup fixtures. Across 2,566 regulation innings, it checks
delivery totals, batter runs plus extras, legal balls, bowler charges and
wicket attribution. Counts refer to this archive only. Super overs and the
voided match 1473495 are excluded. Update the expected coverage only after
reviewing a different snapshot. These arithmetic checks cannot detect a
consistent attribution error across the raw data and calculated totals.

The synthetic test checks pre- and post-innings penalties, a non-striker
run-out on a no-ball and a deliberately corrupted delivery.

## Run

From the repository root with the Spark environment configured, set IPL_RUN
and IPL_DELTA as in the README. Both must point to full historical inputs.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_scorecards.py -v
```

Without the two input variables only the synthetic test runs.
