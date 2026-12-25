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
