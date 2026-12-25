# Cricket coverage and contextual drafts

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

## Find the available competitions

Use a schema 5 catalog. Choose a new filename for each report. HTML gives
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
- The catalog has pressure records in 16,557 matches. The eight advanced
  discovery topics and their balanced editorial queue still target the
  IPL. Extend them first to six-ball leagues with tested phase and target
  rules. Build distinct models for five-ball sets and multi-day cricket.
- Source archives contain historical observations. Upcoming fixtures,
  squad availability and news relevance require separate inputs. No
  automatic schedule matching, live scoring or external posting is enabled.
- See the [source schema](https://cricsheet.org/format/json/) for available
  fields. Shot locations, drops, speed and ball movement require extra data.
