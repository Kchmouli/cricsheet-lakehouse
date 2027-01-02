# Cricket coverage and contextual drafts

## 29 December 2026 reconciliation

The scheduled run passed health. All 23 entries in the two-day feed were
unchanged. A separate seven-day probe found 60 entries and no new,
revised, older or conflicting IDs. All 23,660 catalog hashes agreed with
the incremental index, recap queue and locally available archive members.
This checks the stored sample, not the completeness of Cricsheet.

The private check through 28 December covers 25 bilateral fixtures and
seven recent BBL results. It excludes same-day fixtures, future fixtures
and competitions without an expected-results list. Nineteen matched,
13 were missing and none contradicted the recorded result.

| Tracked group | Matched | Pending |
|---|---:|---:|
| India men vs Sri Lanka, ODIs and T20Is | 3 ODIs | 3 T20Is |
| South Africa women vs India, Test, ODIs and T20Is | 1 Test and 2 ODIs | 1 ODI and 1 T20I |
| New Zealand women vs Bangladesh, ODIs and T20Is | 2 ODIs and 3 T20Is | 1 ODI |
| Australia men vs England, ODIs and T20Is | 3 ODIs and 5 T20Is | 0 |
| BBL games 9 through 15 only | 0 | 7 |

The [ICC series report](https://www.icc-cricket.com/news/sooryavanshi-iyer-star-as-india-complete-3-0-sweep)
confirms the last men's T20I was played. The recap still needs deliveries.
For the separate tournament watch, BBL has eight linked games. WBBL
(43) and ILT20 (34) are ready for historical review. SMAT Elite has 120
linked, four unplayed and one played fixture missing. SMAT Plate has 13
linked and three unplayed. Keep the SMAT holds separate from the 13 gaps.

Recheck the private snapshot after refresh with
`python -m cricsheet_lakehouse.freshness --fixtures data/checked-results-through-20261228.json`.
Extend the result list for later dates. Use dated historical ideas while
latest claims are on hold.

## Catalog baseline

The local catalog through 21 December 2026 contains 23,660 matches. All
matched their pinned source hashes. The project excludes void fixture
1473495 from 23,661 input files. The [Cricsheet downloads page](https://cricsheet.org/downloads/)
also reported 388 withheld matches involving Afghanistan or its Premier
League on 25 December 2026. Public coverage varies by place and era.

| Catalog group | Matches | Six-ball T20 and IT20 | Five-ball Hundred | Other formats |
| --- | ---: | ---: | ---: | ---: |
| Women, international | 3,021 | 2,337 | 0 | 684 |
| Women, domestic and club | 1,795 | 1,280 | 188 | 327 |
| Men, international | 7,999 | 3,937 | 0 | 4,062 |
| Men, domestic and club | 10,845 | 7,134 | 201 | 3,510 |

The catalog has 18 populated combinations of gender, level, format and
balls per over, 1,134 distinct event names and 1,429 event groups within
those combinations. The 57 domestic and club labels include sponsor names
and renamed competitions. Many international labels are tours. Of the
1,429 groups, 724 have fewer than five matches. Avoid career or all-time
claims based on these groupings.

## IPL and WPL season leaders

Run `python -m cricsheet_lakehouse.coverage --editions` to check the local
catalog without writing files. Exit code 1 indicates at least one held
edition. The registry covers IPL 2008–2026 and WPL 2023–2026. It compares
catalog match IDs and source hashes against the reviewed archive, then
checks top runs and wickets and all tied player IDs. It does not reread
the ZIP files or certify appearances, career totals, awards or rates.

The reviewed fixture sets and leader IDs come from the local Cricsheet
catalog, excluding void IPL match 1473495. Independent checks of leading
totals used the [IPL runs table](https://www.dream11.com/cricket/series/ipl-2026/orange-cap),
[IPL wickets table](https://www.business-standard.com/cricket/ipl/2008-to-2026-full-list-of-purple-cap-winners-in-indian-premier-league-126053100787_1.html)
and [WPL tables](https://www.livemint.com/sports/cricket-news/wpl-2026-orange-cap-purple-cap-who-topped-charts-for-most-runs-and-most-wickets-in-womens-premier-league-11770364875932.html).
Review source corrections independently before changing a pinned entry.

For a season leaderboard, use the full competition and one year, exact
season, or last season. For example:

```powershell
python -m cricsheet_lakehouse.on_demand --competition WPL --year 2026 --metric wickets
```

The equivalent WPL season label is `2025/26`. Only registered, matching
full-edition queries receive leader wording. A mismatch holds that research
scope from export. Team, player and matchup filters remain sample research
without an edition-leader claim. Select a new key after an evidence change.

## Basic aggregate draft eligibility

For an explicit IPL or WPL competition filter, either RCB name includes both
eras. IPL also links the Punjab, Delhi and Rising Pune renames. Scores retain
their original team names. Without a competition filter, use the exact team
name. A franchise ID never combines the IPL and WPL.

Multi-match international totals from basic context queries remain research
only until fixture coverage is verified. Check `scope.research_only` before
selection. Preview, on-demand export and direct rendering reject those totals.
The 2023 men's ODI World Cup sample omits Afghanistan fixtures. Use a
specific match for a match story. Specialist profiles, highlights and
separately checked series recaps have their own evidence rules.

For unfiltered player leaderboards, on-demand research returns `sample_rank`,
`tied` and `joint_leaders` (the number sharing first place for first-ranked
rows, zero otherwise). Ranking uses all eligible candidates for that metric
before applying the output limit. Ties share rank and the next rank skips
the tied positions. A sample rank cannot establish a career record or award.
A player-specific query omits ranking fields.

## Content coverage by format

Counts describe catalog fixtures, not matches guaranteed to yield stories.
All groups support basic measures and scorecard highlights. Advanced
profiles require compatible rules, evidence and sufficient samples.

| Group | Men | Women | Additional profiles |
|---|---:|---:|---|
| Domestic T20, six-ball | 7,134 | 1,280 | [T20 discovery](#advanced-t20-discovery) |
| Domestic Hundred, five-ball | 201 | 188 | [Closing 20 balls](#hundred-profiles) |
| International T20 | 3,697 | 2,257 | T20 discovery |
| International IT20 | 240 | 80 | T20 discovery |
| International ODI | 2,660 | 629 | [Three ODI profiles](#odi-profiles) |
| International ODM | 476 | 30 | [One-day profiles](#international-one-day-profiles) |
| Domestic ODM | 1,264 | 327 | [One-day profiles](#domestic-one-day-profiles) in seven of nine labels |
| Tests | 909 | 25 | Fourth innings, recovery, workload and pressure |
| Domestic MDM | 2,246 | 0 | [Five multi-day profiles](#domestic-multi-day-profiles) |
| International MDM | 17 | 0 | [Intercontinental profiles](#international-multi-day-profiles) |
| Total | 18,844 | 4,816 | |

## Find the available competitions

Use a refreshed local catalog (schema 5+ / current schema 9). Choose a new filename for each report. HTML gives
a searchable local inventory. JSON includes source season labels.
Supply all source ZIPs covering the catalog to check metadata and hashes.

```sh
python -m cricsheet_lakehouse.coverage --out data/coverage.html
python -m cricsheet_lakehouse.coverage --archive path/to/full.zip --archive path/to/update.zip --out data/coverage.json
```

## Select a story

Use a recorded event name, or specify a broader compatible group. Narrow
by team, opponent, player ID or unique player name fragment. Team names
are exact source labels. A name shared by multiple IDs requires an ID.
Two IDs occurred on both sides of individual matches in this snapshot.
Unfiltered rankings omit those IDs within affected selections. Choose a
team to disambiguate. All five metrics use regulation innings.

```sh
python -m cricsheet_lakehouse.context --competition "Women's Premier League" --last-seasons 2
python -m cricsheet_lakehouse.context --competition "The Hundred Men's Competition" --last-seasons 1
python -m cricsheet_lakehouse.context --gender male --level international --format Test --team India --opponent Australia --player Kohli --since 2020-01-01
python -m cricsheet_lakehouse.context --gender female --level international --format ODI --year 2025 --metric wickets
python -m cricsheet_lakehouse.context --gender male --level club --format T20 --balls-per-over 6 --year 2025 --metric runs
```

Use one of `--year`, `--season`, `--last-seasons` or `--since`. Optionally
add `--as-of YYYY-MM-DD`. Dates use match starts, including for multi-day
games. This is a retrospective filter, not a reconstruction of what was
known on a particular day. Last N recorded seasons requires one event and
includes a partial latest season. No window means all available dates.
Source codes are case insensitive. T20 and IT20 remain separate. The
latter represents non-official international T20s. ODM means one-day
matches and MDM means multi-day matches.

The engine ranks positive totals within runs, wickets, catches, stumpings
and run-out involvements, cycling through metrics before taking the next
rank. Ties use player IDs for display order. Each story includes one best
innings and its opponent. Use `--json` for contributing records and hashes.
Use `--fresh` to skip reviewed stories or `--reviewed KEY` to record a
decision separately. No content is posted.

## Render locally

With Playwright and Edge installed, add `--out` and a new directory. The
examples below use uv to supply Playwright. Use `--channel chromium` for
an installed Playwright Chromium. The output includes index.html, square
and portrait PNGs, text captions and JSON evidence. Inspect the wording
and layout before use. Keep the generated files local.

```sh
uv run --no-project --with playwright python -m cricsheet_lakehouse.context --competition "Women's Premier League" --last-seasons 2 --out data/social/wpl
uv run --no-project --with playwright python -m cricsheet_lakehouse.social --archive path/to/source.zip --out data/social/ipl
```

## Gaps and priorities

- The source audit found 89 matches without event names, 1,649 without
  cities, 6,446 without player-of-the-match entries and 2,852 with explicit
  missing metadata. In 274 limited-overs matches no innings had recorded
  powerplay ranges. Flags overlap. An absent award may be valid. Unnamed
  events remain available via broader filters.
- No women's domestic multi-day fixtures, Ranji Trophy or Vijay Hazare
  Trophy were present under those labels. An absent label does not prove
  a match never occurred. Cross-season comparisons need reviewed mappings
  for renamed teams and competitions such as the T20 Blast.
- Full-length profiles exclude shortened games. Missing targets and
  small player samples limit one-day coverage. Use highlights when the
  selected profile yields no candidates.
- Source archives contain historical observations. Upcoming fixtures,
  squad availability and news relevance require separate inputs. The
  [preview queue](#fixture-preview-queue) reads local schedules. The [fixture importer](#fixture-discovery) can populate it.
  Live scoring and external posting remain unavailable.
- See the [source schema](https://cricsheet.org/format/json/) for available
  fields. Shot locations, drops, speed and ball movement require extra data.


## Advanced T20 discovery

Use the same tournament filters with `discover`, `editorial` and `social`.
Omitting the competition keeps the IPL default and existing review keys.
Use the exact source event name. Select one gender, level and format when
an event spans several groups. The engine rejects five-ball sets. Supply
all matching source ZIPs using repeated `--archive` options when needed.

```sh
python -m cricsheet_lakehouse.discover --competition "Women's Premier League" --topic rotation --archive path/to/source.zip
python -m cricsheet_lakehouse.editorial --competition "Big Bash League" --last-seasons 5 --archive path/to/source.zip
uv run --no-project --with playwright python -m cricsheet_lakehouse.social --competition "ICC Women's T20 World Cup" --archive path/to/source.zip --out data/social/world-cup
```

Use the same competition filters when recording a review. A restricted
season window has its own review keys. The most recent recorded season
can be incomplete. The [editorial rules](API.md#editorial-shortlist) use
the same sample thresholds across competitions. They can return no picks.
Team names use the existing IPL alias mapping where applicable. No event
labels are merged. For example, ICC World Twenty20 and ICC Men's T20
World Cup cover separate records.

### Domestic audit

Catalog v1 through 21 December 2026. Counts are eligible candidates before
review history, topic balancing and player deduplication. Source data from
[Cricsheet](https://cricsheet.org/) under the [Open Data Commons Attribution
License](https://opendatacommons.org/licenses/by/1-0/). Seven of 13 women's
labels and 22 of 25 men's labels produced at least one candidate. A zero
means no result passed that topic's rules in this snapshot. It does not
mean the competition had no matches.

Pressure uses the matched comparison. Dots and boundaries measure the next
delivery. Dependency is the batter's boundary run share. Team share is the
season contribution. These are descriptive leads for human review.

| Competition | Gender | Pressure | Finishing | Dots | Boundaries | Rotation | Dependency | Team share | Collapse | Total |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Charlotte Edwards Cup | female | 0 | 0 | 0 | 14 | 1 | 11 | 6 | 0 | 32 |
| FairBreak Invitational Tournament | female | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| New Zealand Cricket Women's Twenty20 | female | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 | 6 |
| T20 Blaze | female | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Vitality Blast Women | female | 0 | 0 | 0 | 16 | 0 | 3 | 17 | 0 | 36 |
| Women's Big Bash League | female | 0 | 3 | 4 | 71 | 54 | 75 | 82 | 7 | 296 |
| Women's Caribbean Premier League | female | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Women's Cricket Super League | female | 0 | 0 | 0 | 16 | 2 | 10 | 10 | 0 | 38 |
| Women's Premier League | female | 0 | 0 | 0 | 16 | 2 | 15 | 4 | 0 | 37 |
| Women's Super Smash | female | 0 | 0 | 0 | 11 | 9 | 26 | 17 | 1 | 64 |
| Women's T20 Blaze | female | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Women's T20 Challenge | female | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Women's T20 Challenge Match | female | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Bangladesh Premier League | male | 1 | 1 | 0 | 66 | 34 | 58 | 71 | 4 | 235 |
| Big Bash League | male | 1 | 1 | 0 | 77 | 60 | 92 | 74 | 8 | 313 |
| CSA Pro20 | male | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| CSA T20 Challenge | male | 0 | 0 | 0 | 19 | 1 | 11 | 3 | 0 | 34 |
| Caribbean Premier League | male | 0 | 2 | 2 | 66 | 34 | 54 | 64 | 5 | 227 |
| Cricket Ireland Inter-Provincial Twenty20 Trophy | male | 0 | 0 | 0 | 19 | 2 | 7 | 4 | 0 | 32 |
| European T20 Premier League | male | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 | 6 |
| HRV Cup | male | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| HRV Twenty20 | male | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Indian Premier League | male | 11 | 16 | 8 | 163 | 103 | 140 | 167 | 8 | 616 |
| International League T20 | male | 0 | 0 | 0 | 30 | 6 | 21 | 28 | 0 | 85 |
| Lanka Premier League | male | 0 | 0 | 0 | 17 | 6 | 15 | 15 | 0 | 53 |
| Major Clubs T20 Tournament | male | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 2 |
| Major League Cricket | male | 0 | 0 | 0 | 12 | 1 | 8 | 12 | 0 | 33 |
| MiWAY T20 Challenge | male | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 2 |
| Mzansi Super League | male | 0 | 0 | 0 | 2 | 0 | 1 | 6 | 0 | 9 |
| NatWest T20 Blast | male | 0 | 0 | 0 | 95 | 32 | 76 | 72 | 0 | 275 |
| Nepal Premier League | male | 0 | 0 | 0 | 3 | 0 | 3 | 3 | 0 | 9 |
| Pakistan Super League | male | 0 | 1 | 1 | 64 | 25 | 47 | 48 | 5 | 191 |
| Ram Slam T20 Challenge | male | 0 | 0 | 0 | 13 | 3 | 16 | 7 | 0 | 39 |
| SA20 | male | 0 | 0 | 0 | 20 | 5 | 15 | 18 | 1 | 59 |
| Super Smash | male | 0 | 0 | 0 | 40 | 24 | 37 | 31 | 4 | 136 |
| Syed Mushtaq Ali Trophy | male | 0 | 0 | 0 | 91 | 23 | 88 | 17 | 0 | 219 |
| Vitality Blast | male | 0 | 0 | 0 | 140 | 73 | 135 | 118 | 8 | 474 |
| Vitality Blast Men | male | 0 | 0 | 0 | 47 | 0 | 14 | 36 | 0 | 97 |

## Single matches and short tournaments

Use a match ID for one scorecard, or add `--highlights` to a context
selection. This works with the local catalog, without the source ZIPs.

```sh
python -m cricsheet_lakehouse.context --match-id 1146789
python -m cricsheet_lakehouse.context --competition "Women's T20 Blaze" --highlights --json
uv run --no-project --with playwright python -m cricsheet_lakehouse.context --match-id 1146789 --limit 4 --out data/social/example-match
```

The engine cycles through four sets of regulation scorecard facts.

- All-round performances require 20 or more runs and two or more credited
  wickets across the same match. Sort by wickets, runs and fewer runs conceded.
- Batting innings sort by runs, then fewer balls faced.
- Bowling innings sort by wickets, then fewer runs conceded.
- Partnerships sort by team runs during an uninterrupted pair's stand,
  including extras, then fewer legal balls.

Repeated players or pairs move later in the list. Use `--team`, `--player`
or `--opponent` to narrow the selection. A player's partnerships include
their partner. Use `--fresh` and `--reviewed KEY` to track stories across
selections. The date is the match start. Captions identify single matches
and flag samples below ten fixtures. These cards describe performances
without making trend claims. The advanced discovery thresholds still apply
to the separate editorial queue.

All nine domestic labels without qualifying advanced stories in the
audit above yielded batting, bowling and partnership highlights.

## ODI profiles

Use a refreshed local catalog (schema 5+ / current schema 9). Combine one mode with the usual competition, team,
opponent, player and date filters. Add `--json` for match-level evidence,
`--fresh` to skip reviewed stories or `--out` with a new directory for local
drafts. These profiles run separately from the T20 editorial queue.

```sh
python -m cricsheet_lakehouse.context --gender female --odi control
python -m cricsheet_lakehouse.context --gender male --odi chase --player "Shahid Afridi"
uv run --no-project --with playwright python -m cricsheet_lakehouse.context --gender female --odi acceleration --out data/social/odi-example
```

All three modes use the [standard chase checks](API.md#batter-pressure).
The same fixture filter applies to both innings. Catalog version 1 includes
524 of 629 women's and 2,181 of 2,660 men's ODIs under these checks.
Revised targets, ties, incomplete results and invalid chases are excluded.
The over bands are fixed even when fielding restrictions differ by era.

| Mode | Measure | Minimum across at least ten matches |
| --- | --- | --- |
| control | Bowler runs conceded per six legal balls in overs 11-40, with credited wickets | 300 legal balls |
| acceleration | Strike rate in overs 41-50 minus strike rate in overs 11-40, using only innings with balls faced in both bands | 100 balls faced per band |
| chase | Strike rate on deliveries with at least eight runs required per over immediately before delivery, at any chase stage | 100 balls faced |

Pool runs and balls before calculating rates. Remove each match in turn
and recompute. For control, rank the lowest worst-case economy first.
For the other modes, rank the highest remaining minimum first. Acceleration
must stay positive after every removal. Wides count toward bowler charges
and can carry striker dismissals even when no ball is faced. Matches
count toward the minimum only when the denominator is positive.

These samples select regulation winners and batters who lasted into the
measured phases. Results describe scoring and bowling in those situations.
They do not adjust for opposition, venue or era, establish match impact,
or represent complete career totals.

## Test fourth innings

Select individual scores or balls faced. Combine these modes with team,
opponent, player, event, date or match filters. The same performance
shares a review key across both rankings. Use `--json` for the evidence.

```sh
python -m cricsheet_lakehouse.context --gender female --fourth-innings runs
python -m cricsheet_lakehouse.context --gender male --fourth-innings balls --result draw
uv run --no-project --with playwright python -m cricsheet_lakehouse.context --match-id 474625 --fourth-innings runs --out data/social/test-example
```

Results are from the batting team's perspective. The default includes
draws. Use `--result win`, `loss`, `draw` or `tie` to narrow the list.
Coverage counts are before player and result filters. A team filter
selects that side batting fourth. Rank only positive values of the
selected measure. Balls faced include no-balls and exclude wides.
An asterisk denotes no recorded dismissal. Dates are match start dates.

Calculate the target as one plus the opposition's runs minus the batting
side's runs through three innings, including follow-ons. Omit uncertain
targets. The version 1 snapshot had 666 men's and 19 women's fourth
innings. All targets were reconstructed from scores. The catalog is a
partial historical sample. Balls faced alone cannot establish whether
a batter saved a match or how long they batted.

## Test recovery

```sh
python -m cricsheet_lakehouse.context --test-recovery --gender female --archive source.zip --limit 3
python -m cricsheet_lakehouse.context --test-recovery --match-id 1145001 --player "TM Head" --archive source.zip
```

Repeat `--archive` to supply all selected match revisions. Every JSON must
match its catalog hash. Use `--team` for the batting side or `--opponent`
for the fielding side. Either partner can match the player filter.

We chose 50 runs as the inclusive cutoff at the third dismissal in any
Test innings. The score includes pre-innings penalties and delivery runs.
Count the next pair through the first dismissal, retirement, pair change
or innings end. Include extras and runs on the final delivery. Wides and
no-balls do not count as legal balls. Retired hurt and retired not out
do not count as dismissals. A missing next delivery is reported separately
before player filtering. Rank by runs added then legal balls descending.

The working snapshot contains 818 such stands in 909 men's Tests and
32 in 25 women's Tests. Of these, 197 and 9 respectively added at least
50. These are observations in the archive. The small women's sample and
different periods limit comparisons. No match outcome is implied.

## Test bowling

```sh
python -m cricsheet_lakehouse.context --test-bowling pressure --gender male --player Herath --archive source.zip
python -m cricsheet_lakehouse.context --test-bowling workload --gender female --archive source.zip
```

Repeat `--archive` for matching revisions. Team selects the bowling side.
Both modes require 120 legal balls per bowler in one innings, a workload
cutoff chosen for this analysis. Workload ranks legal deliveries and
reports total dots. Pressure ranks the longest consecutive run of legal
deliveries with zero team runs by that bowler, breaking ties by workload.
Wides, no-balls and any runs including byes break the streak. Scoreless
wickets count. Other bowlers' deliveries are ignored. Sequences may span
spells and days within the innings. These measures describe workload and
scoring patterns. They cannot establish fatigue or psychological pressure.

## Domestic one-day profiles

```sh
python -m cricsheet_lakehouse.context --competition "Rachael Heyhoe Flint Trophy" --domestic-one-day control
python -m cricsheet_lakehouse.context --competition "Royal London One-Day Cup" --domestic-one-day acceleration
python -m cricsheet_lakehouse.context --competition "Royal London One-Day Cup" --domestic-one-day chase
```

Choose one competition. Profiles use club ODM fixtures with six-ball overs
and the same validated 50-over chase and sample rules as [ODI profiles](#odi-profiles).
The working snapshot has 963 eligible matches among 1,591 fixtures.
Counts below are qualifying player profiles within each competition.

| Competition | Eligible / fixtures | Control | Acceleration | Chase |
|---|---:|---:|---:|---:|
| CG United Women's Super50 | 0 / 8 | 0 | 0 | 0 |
| Cricket Ireland Inter-Provincial Limited Over Cup | 61 / 90 | 23 | 0 | 0 |
| ECB Women's One-Day Cup | 0 / 130 | 0 | 0 | 0 |
| Major Clubs Limited Over Tournament | 100 / 160 | 16 | 0 | 0 |
| One-Day Cup | 124 / 301 | 24 | 0 | 0 |
| One-Day Cup (Australia) | 43 / 58 | 7 | 0 | 0 |
| Rachael Heyhoe Flint Trophy | 150 / 189 | 56 | 4 | 0 |
| Royal London One-Day Cup | 428 / 586 | 170 | 23 | 2 |
| The Marsh Cup | 57 / 69 | 15 | 0 | 0 |

Both competitions with zero eligible matches lack recorded target overs
throughout. Use scorecard highlights there. Zero profiles in an eligible
competition means no player passed all filters for that metric.

## Domestic multi-day profiles

```sh
python -m cricsheet_lakehouse.context --competition "County Championship" --domestic-multi-day fourth-runs
python -m cricsheet_lakehouse.context --competition "Plunket Shield" --domestic-multi-day fourth-balls --result draw
python -m cricsheet_lakehouse.context --competition "Sheffield Shield" --domestic-multi-day recovery --archive source.zip
python -m cricsheet_lakehouse.context --competition "Bob Willis Trophy" --domestic-multi-day pressure --archive source.zip
```

Choose a single club MDM competition. Sponsor-era labels remain separate.
The two fourth-innings modes use the catalog. Recovery, pressure and
workload require matching deliveries (repeat `--archive` as needed).
The same [recovery](#test-recovery) and [bowling](#test-bowling) rules apply.
Forfeited innings are excluded. Bowling counts are individual bowler
innings of at least 120 legal balls. A streak can span spells.

| Source label | Fixtures | Fourth innings | Recovery stands | Bowling innings |
|---|---:|---:|---:|---:|
| Bob Willis Trophy | 47 | 32 | 62 | 196 |
| County Championship | 750 | 423 | 704 | 3,672 |
| LV= County Championship | 262 | 167 | 237 | 1,350 |
| Major League Tournament | 134 | 61 | 128 | 435 |
| Marsh Sheffield Shield | 19 | 16 | 16 | 127 |
| Plunket Shield | 355 | 260 | 328 | 1,738 |
| Sheffield Shield | 208 | 155 | 232 | 1,159 |
| Specsavers County Championship | 471 | 284 | 473 | 2,342 |
| Total | 2,246 | 1,398 | 2,180 | 11,019 |

The snapshot contains only men's domestic multi-day matches. The 17
international MDM fixtures are outside this selection.

## International multi-day profiles

```sh
python -m cricsheet_lakehouse.context --competition "ICC Intercontinental Cup" --international-multi-day fourth-runs
python -m cricsheet_lakehouse.context --competition "ICC Intercontinental Shield" --international-multi-day pressure --archive source.zip
```

The same five [multi-day modes](#domestic-multi-day-profiles) apply to
international MDM only. Select one event. Tests remain separate.

| Men's event | Fixtures | Fourth innings | Recovery stands | Bowling innings |
|---|---:|---:|---:|---:|
| ICC Intercontinental Cup | 15 | 11 | 16 | 56 |
| ICC Intercontinental Shield | 2 | 2 | 0 | 11 |

Coverage spans 2006 to 2017 and is incomplete. Both Shield matches
reached three wickets above 50 in every innings. An empty recovery
selection is expected. Avoid tournament-wide record claims.

## International one-day profiles

```sh
python -m cricsheet_lakehouse.context --competition "ICC Women's World Cup Qualifier" --international-one-day finish --player "KJ Garth"
python -m cricsheet_lakehouse.context --competition "CWC Challenge League" --international-one-day control
```

These profiles select international ODM fixtures separately from ODIs.
The same validated [50-over criteria](#odi-profiles) apply. Of 506 fixtures
across 25 labels, 404 passed. Control returned 33 player profiles across
five labels. Acceleration and chase returned none at the existing
multi-match thresholds.

Use `finish` for individual innings in either international or domestic
one-day ODM competitions. Rank positive batter runs in overs 41-50 with
at least ten balls faced in that window. International ODM produced
1,074 performances across 23 labels. ICC Cricket World Cup Qualifier had
no validated matches. ICC Women's World Cup Qualifying Series Europe Region
had no qualifying positive score. Keep raw event labels separate.

## Hundred profiles

```sh
python -m cricsheet_lakehouse.context --competition "The Hundred Women's Competition" --hundred finish --player "DJS Dottin" --archive source.zip
python -m cricsheet_lakehouse.context --competition "The Hundred Men's Competition" --hundred control --last-seasons 1 --archive source.zip
```

Supply matching archives, repeating `--archive` as needed. Select club T20
with five-ball sets. Require two regulation innings, 20 scheduled sets
and a 20-set chase target. Exclude no-results, method-adjusted matches
and innings exceeding 100 legal balls. Ignore super overs.

Rank single innings in scheduled balls 81-100. Wides and no-balls do
not advance the window. Finish ranks batter runs descending with at least
five balls faced, excluding wides from balls faced. Control ranks runs
charged ascending with at least ten legal deliveries. Byes and leg byes
are excluded from bowler runs. Ties use a stable ID.

| Competition | Eligible / fixtures | Batting performances | Bowling performances |
|---|---:|---:|---:|
| Women | 179 / 188 | 562 | 137 |
| Men | 189 / 201 | 614 | 244 |

Use team, opponent, season or date filters to narrow the story.
Add `--limit 2 --out data/social/my-preview` with a new directory for
local review. No schedule lookup or automatic posting is performed.

## Fixture preview queue

Replay two historical editorial requests with the included schedule.

```sh
python -m cricsheet_lakehouse.preview examples/ipl-replay.json --today 2025-03-22 --limit 1
```

Copy the [example](examples/ipl-replay.json) for your own schedule. Each
JSON row requires a date, competition, gender, level, format and balls
per over. Use source labels. The default window covers today and
tomorrow in IST. Use `--away-date` for confirmed absences. Exact
duplicates are removed and rows run in date order. Check fixtures and
postponements before use. The tool does not fetch schedules or confirm lineups.

- Omit teams for a tournament preview. Add `team` and `opponent` for
  head-to-head history from one side. Reverse them for the other side.
- Set `player` to a unique name fragment or ID and `last_seasons` to a
  positive count of recorded seasons. Otherwise use all matching history.
- Optional metrics are runs, wickets, catches, stumpings and run_outs.
  Omit the metric to rotate through them. The limit applies per row.
  Use `--fresh` to skip reviewed stories.
- All rows share a cutoff before the selected day, even for later fixtures.
  The catalog uses start dates. Repeat `--archive` for matching source
  ZIPs to verify contributing matches ended before the cutoff. This is
  required for Test and MDM. An overlapping contribution skips the row.
  Replays use current data revisions and cannot reproduce earlier releases.
- Add `--out data/social/preview-week` with a fresh directory and the
  existing Playwright setup to render local cards, captions and evidence.
  Historical players may be retired. No drafts are published.

## Advanced scheduled previews

Set one `profile` per schedule row and omit `metric`. Replay the
[advanced example](examples/advanced-replay.json) with matching archives.

```sh
python -m cricsheet_lakehouse.preview examples/advanced-replay.json --today 2025-03-22 --archive source.zip --limit 1
```

| Source format | Available profiles |
|---|---|
| T20 or IT20, six-ball | pressure, finishing, dots, boundaries, dependency, rotation, team-share, collapse |
| T20, five-ball Hundred | finish, control |
| ODI | control, acceleration, chase |
| Domestic or international ODM | control, acceleration, chase, finish |
| Test or MDM | fourth-runs, fourth-balls, recovery, workload, pressure |

Use exact source levels and formats. The historical cutoff applies before
selecting the most recent recorded seasons. An ongoing season includes
only matches before the cutoff. Profiles retain their original minimum
samples and can produce no stories. There is no automatic fallback.

Six-ball T20 profiles use the editorial ranking rules, including matched
situations and stability checks for pressure. Team filters apply only to
team-share and collapse. Use a player name fragment or ID for all except
collapse. Opponent filters are unsupported for these eight profiles.
All six-ball profiles except team-share require matching ZIPs. Hundred,
Test and MDM previews also require archives. Repeat `--archive` as needed.

## Fixture discovery

The optional importer reads [SportiCals cricket calendars](https://sporticals.com/sports/cricket).
Run both commands on the same editorial date. Choose a fresh output filename.

```sh
python -m cricsheet_lakehouse.fixtures --feed bbl --feed internationals --feed womens-internationals --out data/week.json
python -m cricsheet_lakehouse.preview data/week.json --limit 1
```

- Repeat `--feed` for ipl, wpl, bbl, wbbl, the-hundred, the-hundred-women,
  internationals or womens-internationals. No API key is required.
  Only these calendars are supported. Coverage depends on the provider.
- The default window is seven calendar days including today. Use
  `--today YYYY-MM-DD` and `--days N` on both commands for consistent
  boundaries. Import defaults to India time. Override with a fixed
  `--offset-minutes` from UTC. All-day entries retain their listed dates.
  Preview defaults to the computer's local day. Check same-day start
  times manually. The importer does not determine whether play has begun.
- Local calendars are cached for six hours. Refresh before publication
  and confirm fixtures with the organizer. No background job is installed.
  This reader handles the provider's UTC and date-only event subset.
  Cancelled and tentative events are excluded. Repeated pairings on
  the same day collapse to one request.
- Domestic previews require prior meetings in the named competition.
  International head-to-head requests match both teams across series
  within one gender and format. The importer recognizes T20I, ODI and
  Test descriptions. A women's team suffix is removed for catalog lookup.
  Unknown pairings and ambiguous formats are skipped. The first listed
  side is the focus. No playing XI or player availability is inferred.
- Outputs are local editorial inputs. No redistribution rights for the
  source calendars have been established. Keep raw feeds out of Git.
  Use named competition rows for advanced profiles.

## Daily editorial calendar

For selected dates, add a row with `"kind": "evergreen"` alongside regular
fixture rows. Its date is the intended editorial day. No corresponding
fixture is required. For example, adapt the date to the current IST window.

```json
{"date":"2026-12-27","kind":"evergreen","competition":"Indian Premier League","gender":"male","level":"club","format":"T20","balls_per_over":6,"last_seasons":5,"metric":"runs"}
```

The calendar prefers an eligible fixture first and one eligible evergreen
story second, within the daily limit. On quiet days it can select a history
story alone. Use a different matchup or a wider competition scope to avoid
duplicate coverage. Subject, evidence, review and timing rules still apply.
Evergreen is an editorial choice. The historical flag separately indicates
that the latest evidence is over a year old. Omit kind for normal fixtures.

Combine the [fixture importer](#fixture-discovery) output or a manually
curated preview schedule with the existing story review history.

```sh
python -m cricsheet_lakehouse.calendar data/week.json --daily 3 --out data/social/daily
```

Open the new directory's `index.html` for the daily plan. The companion
`calendar.json` includes captions, evidence, the source request, candidate
rank, review key and skipped requests. Add `--cards` with Playwright to
generate linked square and portrait graphics. Use a new directory each
time. Supply matching `--archive` inputs when a profile requires them.

The planner uses the first 30 unreviewed candidates per request. It picks
at most one story per matchup per day. Within a run it avoids repeating a
player, partnership member, team subject or matchup and topic combination.
When slots compete, the planner favors the gender with fewer selections
so far, explicit profiles or players, at least three contributing matches,
and evidence within 365 days of the editorial cutoff. It then favors
less-used topics and the original candidate ranking. These are editorial
preferences. They do not establish statistical significance or selection
for an upcoming squad. The calendar flags older evidence as archival.

Preview, calendar and series commands use today and tomorrow in IST.
Use --away-date YYYY-MM-DD only for a confirmed absence, once per date.
A longer --days window alone cannot enable early drafts. Reserve --today
for historical replay. Refresh the catalog and verify fixtures before use.
Default capacity is three drafts per fixture date. The calendar can leave
slots empty. It never records reviews, schedules jobs or publishes posts.
The same historical cutoff applies throughout the window. Confirm local
fixture dates, times, team names and availability before using a draft.

## X and Instagram drafts

Use a separate preview schedule for one player story. Give each row a
player and an explicit metric or profile. The default requires one eligible
request and generates one post and one image. For a thread, select two to
six distinct topics about the same player ID, competition, date, gender,
level, format and balls per over. Rows must fall on an eligible posting date.
Each contributes its highest-ranked unreviewed candidate. The tool stops
on missing evidence, mixed identities or incompatible requests.

Replay the [Kohli example](examples/advanced-replay.json) with the existing
Playwright setup and matching ZIPs.

```sh
python -m cricsheet_lakehouse.series examples/advanced-replay.json --today 2025-03-22 --archive source.zip --thread --out data/social/kohli-carousel
```

The first and last posts open and close the discussion. A boundary-share
profile with two to five represented seasons adds a chart of the runs in
the selected evidence. Source season labels are preserved. Each graphic
is 1080 by 1350 pixels. Open index.html to review the numbered X texts,
ordered Instagram images, caption and story.json evidence. The local text
budgets are conservative checks, not platform validation. Check lengths
and wording before posting. This command does not upload, schedule or
mark drafts reviewed. Video generation remains future work.

### Automatic format selection

Use `--auto` instead of `--thread` to let the editor choose. Replay the
[single-request example](examples/auto-player.json) with matching archives.

```sh
python -m cricsheet_lakehouse.series examples/auto-player.json --today 2025-03-22 --archive source.zip --auto --out data/social/kohli-smart
```

The default remains one post. Automatic mode accepts one to six in-window
requests. A lone six-ball T20 boundary-share request also checks the latest
recorded season's team-share leaders for the same player ID. For other
profiles provide the related requests explicitly.

Reviewed and ineligible candidates are excluded. Within each topic keep
the largest distinct-match sample, breaking ties in input order. Use a
thread and carousel when at least two topics each have three or more
supporting matches. Use only those qualifying topics. Otherwise choose
the single topic with the most matches. This is an editorial heuristic.
Evidence can overlap between topics. Missing archives and incompatible
identities remain errors. No eligible story means no export.

The review page explains the choice. The selection object in story.json
records sample counts and unavailable requests. The team-share ring shows
the player's contribution in green against the rest of the team's runs.

## Owner review log

Use the local terminal yourself. Select one rendered calendar slot or an
entire series folder. Inspect the actual text and images before confirming.
The following commands only inspect status and history.

```sh
python -m cricsheet_lakehouse.approval data/social/kohli-smart x
python -m cricsheet_lakehouse.approval data/social/kohli-smart instagram history
```

Append one action after the platform to record a decision interactively.
Options are `approve`, `changes`, `reject`, `defer` and `revoke`. Add
`--note "reason"` for context. After manually publishing an approved
version, use `published --note "post URL or ID"` to log its reference.
This records a receipt only. No command sends or schedules a post.

Decisions are keyed by the local directory and platform. A digest covers
the ordered filenames and bytes of all exported PNG, TXT and JSON files.
Changing even one of these files makes the current export differ from
the reviewed version on both platforms. Use new folders for revisions.
Publication status follows an identical export across folders on the same
platform. Copying a draft never transfers approval. History remains specific
to the folder. Changes to filenames, captions, graphics or evidence produce
a different version. Check similar stories manually before posting.

The log is stored in data/owner-decisions.sqlite and is separate from
shortlist review history. The daily planner and calendar prefer
fixture and evergreen stories without matching evidence logged as published
in the last 14 India calendar days. They preserve the fixture and evergreen
slots and flag repeats when no fresh alternative qualifies. Use --platform x
or --platform instagram to consider only that platform. By default both
count. The calendar reads owner-decisions.sqlite beside the catalog.
Older posts without fingerprints still require manual comparison.

The confirmation prompt is a local safeguard. Anyone with terminal or
database access could impersonate the owner. Keep the decision database
and social account permissions outside assistant access for enforceable
separation. See [Dot instructions](DOT_INSTRUCTIONS.md).

## Reserve posts

Use a verified match ID where the chasing team was ahead after 15 overs
but lost after 20. Both innings must contain 20 six-ball overs without a
result adjustment or penalty adjustment. The run swing compares the two
teams' runs in overs 16-20. It does not estimate win probability.

```sh
python -m cricsheet_lakehouse.turning_point 1348641 --archive source.zip --out data/social/pune-example
```

Supply multiple IDs for a batch. Use the existing Playwright and Edge
setup. Each folder contains an image, X and Instagram text, a source hash
and the scores needed for review. Use the owner review log separately for
each platform. See [Launch checklist](LAUNCH.md).

## Visual review

For the WPL preseason selection use the [production review](CAMPAIGN_LIBRARY.md).
The general dashboard below also includes earlier editions and other drafts.

On Windows, double-click **Open Review.cmd** in the repository. It rebuilds
and opens the local review snapshot. From a terminal, use the following
command and open the resulting HTML file.

```sh
python -m cricsheet_lakehouse.review data/social --check
```

Open `data/social/review.html` locally. To include ranked ideas, run
`python -m cricsheet_lakehouse.review data/social --check --ideas data/fixture-week.json`
with your updated schedule. The snapshot uses the current India date.
Rebuild after data or schedule changes. Open Ideas, expand Evidence and scoring if needed, choose a
platform and request a draft or a different angle. Edit the request and
copy it to chat. Skip hides an idea until restore or reload. These actions
leave approvals unchanged. The separate daily report includes additional
trackers and skipped requests.

Run from the repository root so evidence
checks use the local data directory. Omit `--check` for a quick snapshot
with no evidence replay. The quick inventory counts existing decisions.

Checked review excludes drafts blocked on both platforms except for changes during review. Older artwork remains outside the default queue even when no current artwork exists. Drafts excludes incomplete exports and research-only totals, including unverified international aggregates. Excluded launch slots need replacements. Source files and decisions stay intact. Select Drafts and choose X or Instagram. The queue starts with drafts to review when
available. Search by name, team or caption. Use the queue selector to see
blocked, approved or all drafts. Reset filters returns to current drafts awaiting review for the
selected platform. More filters narrows by collection, decision or check.
Choose a draft to see its artwork, caption and evidence. Previous and Next
(or the left and right arrow keys) move between drafts. Use the controls
under the artwork for individual slides. On a phone, tap List to return.
In the Drafts sidebar, Launch plan opens the optional weekly inventory. Expand Full plan for individual entries.

The checked view
replays each platform, shows evidence dates and surfaces stale evidence,
publication history and overlap warnings. Blocked approvals are excluded
from the checked inventory count. Warnings need manual review. A passed
check never grants approval. Rebuild after source refreshes and run the
individual final check again before manual posting.

Recaps, standalone rendered cards and calendar exports share this queue. Use View evidence to check the source. Calendar
slots without rendered media appear as incomplete. Standalone series and
reserve exports with story.json are included.

New calendars rendered with --cards also link to their own review.html.
To rebuild one, pass its output directory instead of data/social. Rebuild
after edits or decisions. This static page contains local captions and
status, so keep it private. The launcher never records decisions or posts.
Use the [owner review log](#owner-review-log) for decisions.

## 2026/27 tournament check

The 21 December catalog and matching Cricsheet JSON archives contain WBBL
league numbers 1 through 40 plus the Knockout, Challenger and Final. ILT20
contains 1 through 30 plus both Qualifiers, the Eliminator and Final.
All 77 dates and team pairings matched the independent sources below.

Comparing the [BCCI groups](https://www.bcci.tv/news/article/big-names-bigger-challenges-intense-action-smat-2026-27-is-here)
with unique team pairs through 26 November leaves eight SMAT gaps.
Exclude the Plate final when counting round-robin matches.

- Elite Group D (23 of 28 pairs recorded) lacks Chhattisgarh v Gujarat,
  Goa v Hyderabad, Gujarat v Vidarbha, Mumbai v Vidarbha and Odisha v Uttarakhand.
- Plate (12 of 15 pairs recorded) lacks Arunachal Pradesh v Nagaland,
  Manipur v Services and Meghalaya v Sikkim.

BCCI match centres confirm seven abandonments without a ball bowled
and one completed match awaiting delivery data.

- [Vidarbha v Mumbai](https://www.bcci.tv/matches/240561/More), 20 November, abandoned without play.
- [Sikkim v Meghalaya](https://www.bcci.tv/matches/240635/sikkim-vs-meghalaya), 22 November, abandoned without play.
- [Chhattisgarh v Gujarat](https://www.bcci.tv/matches/240560/More), 20 November, abandoned without play.
- [Hyderabad (India) v Goa](https://www.bcci.tv/matches/53d5661f-181b-4846-b5ec-37010cdb9514/hyderabad-vs-goa/news), 20 November, abandoned without play.
- [Odisha v Uttarakhand](https://www.bcci.tv/matches/9c685851-bf4f-4327-acba-93b986129e94/uttarakhand-vs-odisha/match-details), 20 November, abandoned without play.
- [Gujarat v Vidarbha](https://www.bcci.tv/matches/240576/More/match-details), 22 November, Vidarbha won by five wickets.
- [Manipur v Services](https://www.bcci.tv/matches/ddc198f1-0c91-43e4-9fb2-180881be9268/More/match-details), 22 November, abandoned without play.
- [Nagaland v Arunachal Pradesh](https://www.bcci.tv/matches/240636/arunachal-pradesh-vs-nagaland), 22 November, abandoned without play.

## Champion comparisons

The 2026/27 fixture audit used dates and unordered opponents. The WBBL
league list is a secondary source. Both playoff brackets were checked
against organizer reports.

- WBBL, 40 league games in [Female Cricket](https://femalecricket.com/women-cricket-news/99032-wbbl-2026-schedule-full-wbbl-12-fixtures-dates-venues-and-match-timings-ist.html),
  then the [Knockout](https://www.cricket.com.au/news/4617125),
  [Challenger](https://www.cricket.com.au/news/4617112) and
  [Final](https://www.cricket.com.au/news/4619259).
- ILT20, 30 league games in the [league schedule](https://www.ilt20.ae/news/dp-world-ilt-20-season-5-desert-vipers-to-begin-title-defence-on-saturday-november-21-with-an-enthralling-clash-against-mi-emirates),
  three [playoff results](https://www.ilt20.ae/) and the
  [final report](https://www.ilt20.ae/news/narine-magic-allen-fletcher-carnage-propel-abu-dhabi-knight-riders-maiden-dp-world-ilt20-crown).

Replaying raw deliveries confirmed both six-over totals for both sides in
20 games. Sydney Sixers scored 306 to 308 in overs 1–6 and 366 to 320
in overs 7–12 across eight games. Three 16-over chases were excluded,
including two D/L results. Abu Dhabi Knight Riders scored 598 to 554 and
606 to 540 across all 12 games. These are aggregate run differences.
They do not measure win probability or explain why a team won.
