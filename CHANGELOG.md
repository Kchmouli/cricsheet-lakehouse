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
