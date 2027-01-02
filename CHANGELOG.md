# Unreleased

- Added WPL phase comparisons, independent editorial stories, reusable
  captions and separate historical and current-evidence checks.
- Added a [private production package](CAMPAIGN_LIBRARY.md) with an offline
  review page, ZIP, contact sheet and a proposed WPL-first calendar.
- Included production examples in source distributions and restored the
  missing-page diagnostic for slide validation.

# 0.7.1 | Historical form, toss, knockout, bowling spells and critical insights

- **Explorer analytics (`/v1/form-cycles`, `/v1/toss`, `/v1/knockout`, `/v1/bowling-spells`):**
  Inspect rolling batting/bowling form windows against strictly prior self and peer
  baselines, venue-matched toss and bat/field splits, edition-scoped knockout versus
  group performance (with opponent filtering), and on-demand delivery-verified bowling
  spells with return-spell detection, entry pressure and 95% Wilson intervals.
- **Schema 9 catalog & descriptive analytics:** Store canonical venue keys, toss
  metadata, verified tournament stages, sub-phase splits (`team_phases`), and final
  match completion dates (`end_date`) so historical form cutoffs exclude unfinished
  multi-day matches. Added `descriptive_analytics.py` (batting order reconstruction
  with retired-hurt returns, toss advantage, knockout comparisons and form cycles),
  `bowling_spells.py` (charged runs, mid-over replacements, DLS/shortened isolation),
  and opponent/country/domestic support in `locations.py`.
- **Critical & flagship daily insights:** Added pure-stdlib time-safe Expected Runs
  and Win Probability (`win_model.py`), Turning Point (`WPA`), historically ranked
  Impact Above Expectation (`RAE`), multi-match Repeat Patterns (`flagship_insights.py`),
  and chronological deep-research threads (`critical_insights.py`) integrated into
  daily ranking, `review.html` and `Open Review.cmd`.
- **Automated historical regression:** Added `python -m cricsheet_lakehouse.regression`
  (and `--check`) to verify pinned archives, schema 9 baselines and isolated
  version-zero Gold/Silver links without mutating original snapshots.

## Upgrading from 0.7.0

Keep your original landing archives and incremental state. Stop Explorer,
upgrade the package or checkout, then run `python -m cricsheet_lakehouse.catalog`
once to upgrade your local SQLite catalog in place to schema 9 (backfilling
match context, sub-phases and completion dates from pinned archives). Refresh
the optional insight store (`python -m cricsheet_lakehouse.insight_store`) if
used.

```sh
python -m cricsheet_lakehouse.catalog
python -m cricsheet_lakehouse.api --open
python -m cricsheet_lakehouse.regression --check
```

Match data, local review logs and private themes stay excluded from the
distribution. Publishing and platform approval remain manual.

# 0.7.0 | On-demand cricket research and local drafts

- Query a player, match, team pairing or competition from the latest
  local catalog. Check the evidence dates before making current claims.
- Review verified match, series, tournament and tour results. Delayed
  files stay pending and changed records trigger another review.
- Compare finishing, chase pressure and player contributions. Query
  same-over responses to dot balls and boundaries using local archives.
- Select one result to generate a local draft. The exporter rechecks
  its evidence. Publishing and platform decisions remain manual.

## Upgrading from 0.6.0

Keep the schema 5 catalog and source ZIPs. No catalog migration is
required. Existing users of the optional recap queue should refresh it
before exporting an edition. Playwright and a compatible browser are
needed only for rendering and browser checks. Private graphics are
optional and distributed separately from this package.

```sh
python -m cricsheet_lakehouse.on_demand --help
python -m cricsheet_lakehouse.on_demand --competition IPL --player Kohli --metric runs
```

See [on-demand research](OPERATIONS.md#on-demand-insights) and
[exporting a selection](OPERATIONS.md#export-one-selected-insight).
The source distribution includes public regression fixtures. Local
catalogs, private themes, generated drafts and decisions stay excluded.

# 0.6.0 | Local IPL story discovery

Find IPL stories across eight topics, from strike rotation to scoring under
pressure. Review match evidence, sample sizes and sensitivity to individual
matches. The local shortlist avoids repeated players and featured franchises.
Only explicit review decisions change local history. Nothing is posted.

## Upgrading from 0.5.0

Keep your schema 5 catalog and original Cricsheet ZIPs. No catalog migration
is needed. Run the following with the ZIP that covers your IPL matches.
Repeat `--archive` for additional revisions.

```sh
python -m cricsheet_lakehouse.editorial --archive path/to/source.zip
python -m cricsheet_lakehouse.discover --topic team-share --fresh
```

See the [editorial guide](API.md#editorial-shortlist) and
[discovery methods](API.md#local-ipl-discovery). Use `--json` to inspect
evidence. Rankings prioritize review and do not predict audience response.
Match data and review history are excluded from the downloads.

# 0.5.0 | Chase pressure

## Upgrading from 0.4.0

Stop Explorer and keep the original landing archives and incremental state.
After upgrading, run `python -m cricsheet_lakehouse.catalog` once to backfill
schema 5. Wait for it to finish before restarting Explorer. New installations
need local match data. The package includes no match archives.

## Explore the evidence

- [Chase pressure](API.md#chase-pressure) compares team outcomes with 10,
  5 or 2 overs left. Filter by required rate and wickets in hand, review
  exclusions and open the underlying scorecards.
- [Batter pressure](API.md#batter-pressure) measures scoring and striker
  dismissals by required rate before each delivery. Filter by minimum balls
  faced and select a batter to compare all five bands.

Both views cover standard six-ball T20 and one-day chases with a regulation
winner. Revised targets and ties are excluded. The figures describe past
results. They do not estimate win probabilities.

# 0.4.0 | Contextual cricket analytics

## Upgrading from 0.3.0

Keep the original landing archives and incremental state. Stop Explorer,
upgrade the package or checkout, then run these commands from the project
root in the configured environment.

```sh
python -m cricsheet_lakehouse.catalog
python -m cricsheet_lakehouse.api --open
```

The first refresh backfills new tables from pinned archives and may temporarily
lock the database. Wait for it to finish. Later refreshes process changed
matches. Regenerate standalone IPL exports to pick up the new template.
Match data is not bundled. The local Explorer needs no public server.

## Explore the evidence

- Open a player profile to compare batting acceleration across all innings
  and the same innings of 31 or more balls. Compare scoring pace with
  teammates in the same innings and phase at two sample thresholds.
- Use Insights to examine first-innings runs and further wickets in the
  two overs following a wicket over. Switch the minimum number of matched
  comparisons and open contributing scorecards.
- Inspect matchups, venue and opponent splits, milestone rates, individual
  records and chasing results. Use Reset filters to clear the active selection.
- Compare innings on a shared chart, inspect scores by over and expand partnerships.
- Replay the pinned December regression archive locally with
  `python -m cricsheet_lakehouse.replay`. See REPLAY.md for prerequisites.

## Interpretation

Explorer uses fixed over bands. Recorded powerplays may differ. Restricting
innings by length selects longer stays, and recovery windows can overlap.
Use these descriptive comparisons alongside sample counts. See API.md for
definitions and filtering rules.
