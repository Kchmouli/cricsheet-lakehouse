# Bronze acceptance report | 20 December 2026

**Passed for the available Cricsheet archive.** All 23,646 records were
reopened from Delta and reconciled against the ZIP. This establishes a source
baseline for Silver. It does not validate downstream cricket statistics.

## Scope and evidence

- [Cricsheet full JSON feed](https://cricsheet.org/downloads/all_json.zip),
  151,236,042 bytes. The archive README reports 23,646 available and 388 withheld.
- SHA-256 `525475c3570c8b9905dbd215d6cc15bd51307ef0497b0af5e7fe5942c28c8ff2`.
- Landing run `20261220T120724Z-af0cd78a29e24167baa37e3137b37f38`. A resumed local download
  means the manifest records a local file URI. The checksum fingerprints this
  snapshot and is not a provider signature.
- Delta table `data/bronze/historical`, version 0, 34 Parquet files,
  371,407,628 bytes including logs. The 64-match sample table is separate.
- Local reports are in `data/audit.json` and `data/profile.json`.
  The latter contains distributions and sample IDs per edge case.

| Check | Result |
|---|---:|
| ZIP match files / Delta rows / distinct IDs | 23,646 each |
| Missing, extra or duplicate IDs | 0 |
| Different payload hashes, revisions or format versions | 0 |
| Missing lineage fields or incorrect source filenames | 0 |
| Replaying full archive | 23,646 unchanged |
| Replaying seven-day snapshot | 64 unchanged |
| Additional Delta commits | 0 |

## Source profile

Match starts span 2001-12-19 through 2026-12-19. Every document declares
JSON 1.3.0. The archive includes 4,813 women's and 18,833 men's matches.
There are 15,690 distinct registered people including officials, and 550
registered venue IDs. All 25 wi_ filenames retain their complete IDs.

| Source type | Matches |
|---|---:|
| T20 | 14,752 |
| ODI | 3,282 |
| MDM | 2,263 |
| ODM | 2,097 |
| Test | 932 |
| IT20 | 320 |

The source has 11,894,730 delivery entries, 9,628,057 delivery runs and
364,896 wicket entries. Every delivery balanced batter runs plus extras.
These totals include super overs and unfiltered events. Innings penalties
are separate and wicket entries include events such as retired hurt.

## Silver regression cases

Counts are matches containing at least one occurrence. Categories overlap.

| Case | Matches | Example ID | Handling |
|---|---:|---|---|
| Missing powerplay information | 719 | 1033707 | Mark unknown intervals |
| Multiple wickets on one ball | 17 | 1554537 | Keep separate wicket rows |
| Five-ball overs | 389 | 1252666 | Read balls per over |
| Miscounted overs | 579 | 1513388 | Preserve sequence |
| Retired hurt | 468 | 1530205 | Exclude from dismissal counts |
| Super overs | 114 | 1023647 | Preserve flags |
| Forfeited innings | 10 | 1160280 | Avoid phantom deliveries |
| Penalty runs | 29 | 1030217 | Reconcile independently |
| Missing impact player details | 13 | 1332927 | Record source gap |

## Local timings and limits

One run on Windows took 21.32 s to copy and validate the local ZIP,
5.05 s for Spark startup, 63.95 s for Bronze verification and load,
29.98 s for reconciliation, 20.52 s for full replay and 0.39 s for recent
replay. Download time is excluded because a partial transfer was resumed.

The first full read exhausted the Java heap. Reconciliation succeeded with
a 2 GB heap and 16-row Parquet batches. Windows still warned about the
Delta checksum sidecar. Independent SHA-256 verification covered each payload.
No live Databricks comparison was performed. The current table is a full
snapshot and future feeds must target it explicitly.
