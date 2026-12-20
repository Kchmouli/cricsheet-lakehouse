# IPL batting and bowling checks through 2026

The seven-player panel covers 102 player-seasons and seven career totals.
The 11 fields in tests/ipl_panel.csv produce 1,199 comparisons per dataset.
1,189 agree exactly with the official IPL tables. Five seasonal differences
also affect five career values. Kohli's existing checks are separate.

## Published reference data

The following IPL tables supplied the figures on 20 December 2026.

- [Rohit Sharma](https://www.iplt20.com/players/b78c195f-b149-4136-9803-24209696c4c3/rohit-sharma/stats)
- [MS Dhoni](https://www.iplt20.com/players/312863bc-7672-4dc3-8d32-eacf60f0ee89/mahendra-singh-dhoni/stats)
- [KL Rahul](https://www.iplt20.com/players/b0c05c29-721f-4c87-aeba-ba5e3eba9c95/kl-rahul/stats)
- [Jasprit Bumrah](https://www.iplt20.com/players/352688d9-2f4c-4f66-a8fd-5538d4facaba/jasprit-bumrah/stats)
- [Yuzvendra Chahal](https://www.iplt20.com/players/9731c36a-21dd-4f26-aeb8-b54dbef5b432/yuzvendra-chahal/stats)
- [Sunil Narine](https://www.iplt20.com/players/45c7b444-b5d8-433d-9aaa-9338694a46fa/sunil-narine/stats)
- [Rashid Khan](https://www.iplt20.com/players/a724ac97-f4c9-4964-9846-c71d606fea0e/rashid-khan/stats)

## Open differences

| Player and year | Metric | Cricsheet calculation | IPL | Evidence |
|---|---|---:|---:|---|
| MS Dhoni 2012 | Appearances | 18 | 19 | [RCB vs CSK](https://www.cricbuzz.com/live-cricket-scorecard/11215/rcb-vs-csk-34th-match-indian-premier-league-2012) was abandoned after the toss |
| Sunil Narine 2024 | Appearances | 14 | 15 | [RR vs KKR](https://www.cricketnmore.com/cricket-livescore/scorecard/13071996343/indian-premier-league-1) listed Narine in the XI but had no deliveries |
| Rohit Sharma 2024 | Fours | 45 | 44 | [MyKhel](https://www.mykhel.com/cricket/players/virat-ipl-p3516/) also reports 45 |
| Jasprit Bumrah 2017 | Runs conceded | 440 | 441 | [HRG Cricket Stats](https://hrgcricstats.com/2020/10/stats-highlights-of-match-no-48-of-ipl-2020/) also reports 440 |
| Jasprit Bumrah 2016 | Not outs | 1 | 2 | Match 980973 records 6 dismissed, 980985 records 2 unbeaten. No other batting appearance was visible on a delivery. |

The last three remain unresolved against the IPL. Never add an appearance
or change a delivery solely to match the published totals. A separate fixture
and scorecard source is needed to cover players who never appear on a ball.

## Reproduction

Use the project root, the configured Spark environment, and the IPL_RUN
and IPL_DELTA paths in README.md. Run the strict comparison separately.

```powershell
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.benchmarks $env:IPL_RUN
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_panel.py -v
```

The strict command returns 1 if any published figure differs. The regression
suite separately checks that the exact differences above and their career
effects are reproducible. Any change in either direction requires review.
Without the environment variables the archive and Spark tests skip.
Both readers use the same scorer. Published figures supply the independent
reference. The fixed comparison period ends in 2026.

Bowling charges batter runs, wides and no-ball extras to the bowler. Legal
balls exclude wides and no-balls. Bowler wickets exclude run-outs and
retirements. Batting participation for not-outs includes the non-striker.
Super overs and voided match 1473495 are excluded.
