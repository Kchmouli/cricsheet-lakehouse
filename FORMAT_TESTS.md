# Format and exception tests

Run from the repository root with the environment in README.md.
IPL_RUN and IPL_DELTA must point to the full historical landing and Bronze
paths even for international matches.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_formats.py -v
```

The nine cases below run against both readers. Published sources provide
score checkpoints. Exact ball counts, player labels, event order and grouping
are also tested as Cricsheet snapshot expectations. This is not independent
verification of every field. The D/L test uses the supplied target and does
not recompute the rain adjustment.

| Match ID | Published reference | Checkpoint |
|---|---|---|
| 1384439 | [ODI World Cup final](https://www.cricket.com.au/matches/CA%3A17217/tbc-tbc-icc-men-s-odi-world-cup-2023) | India 240, Australia 241/4. Head scored 137. |
| 1152848 | [Headingley Test](https://www.cricket.com.au/matches/CA%3A198/england-men-australia-men-england-v-australia-test-series-2019) | Australia 179 and 246, England 67 and 362/9. The target was 359. |
| 1252666 | [The Hundred](https://www.ipl.com/matches/the-hundred-mens-120613/oval-invincibles-men-vs-manchester-originals-men-49300/scorecard) | 145/8 and 136/7 in 100 legal balls each. |
| 1082625 | [IPL tie](https://www.iplt20.com/news/article/match-report-m35-gl-vs-mi) | 153 each, then Mumbai 11 and Gujarat 6. Bumrah took 2/32 in regulation. |
| 1338040 | [Women's T20 World Cup](https://srilankacricket.lk/2023/02/chamari-athapaththu-player-of-the-match-68-as-sri-lanka-women-deliver-world-cup-shock-upsetting-hosts-south-africa-by-3-runs/) | Sri Lanka 129/4, South Africa 126/9. |
| 1160280 | [Plunket Shield](https://www.canterburycricket.org.nz/wp-content/uploads/2019/10/98653-Canterbury-Cricket-Annual-Report-2018_19-proof.pdf#page=55) | Two forfeitures between 352/7 declared and 207. |
| 1554537 | [Bahrain v Bhutan](https://www.cricbuzz.com/live-cricket-scorecard/173723/bhr-vs-btn-5th-match-icc-mens-t20-world-cup-asia-sub-regional-qualifier-a-2026) | 139/5 and 73. The archive records a catch and retired out together. |
| 1530205 | [Zimbabwe v Australia](https://www.mykhel.com/cricket/zimbabwe-vs-australia-2026-3rd-odi-scorecard-m270436/) | 271/8 and 272/9. Kaia retired hurt on 55. |
| 1525657 | [South Africa v Australia](https://www.cricket.com.au/matches/CA%3A39989) | 322/9 and 145/4. The revised target was 191, giving a 45-run margin. |

The [Headingley chase summary](https://www.cricbuzz.com/cricket-news/109576/ashes-2019-ben-stokes-england-cricket-team-australia-cricbuzzcom)
illustrates why a chase can finish above target. The test compares scores
before and after the winning ball.

## Scoring contract

- cards(doc) retains regulation innings in order. Forfeitures have a null
  score and no batting, bowling or dismissal records. Missing overs on an
  ordinary innings remain an error.
- cards(doc, super_overs=True) scores the tie-break innings separately,
  preserving their order without mutating the input.
- The historical ZIP scan selects JSON containing super_over, forfeited,
  penalty_runs or retired hurt. The 20 December 2026 snapshot yielded
  620 unique matches, 1,462 regulation slots including 14 forfeits, and
  234 tie-break innings. The scan checks arithmetic and preservation of
  innings slots. It overlaps other benchmarks. Review changes in coverage
  before updating the expected counts.
