# Incremental Silver

Run from the project directory after Silver acceptance. Use the same three
snapshot paths as acceptance. Set LANDING_RUN to a verified local landing
directory containing source.zip and manifest.json.

```powershell
. .\setup-spark.ps1
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.incremental $env:LANDING_RUN --baseline $env:EVENTS_RUN $env:PHASE_RUN $env:DIMENSIONS_RUN
```

On subsequent runs set LANDING_RUN to the next landed archive and omit
--baseline. A two-day archive works for daily runs. After a gap, choose a
window covering the last successful load or reconcile with a full archive.
Missing matches in a window never signal deletions. The loader cannot
detect a missed download or a correction omitted by the feed.

Initialization verifies Bronze metadata against the original landing and
pins version zero of each immutable Silver table. New matches and higher
revisions replace entire match histories, including dependent events and
phases. Stale and identical matches are skipped. Conflicting payloads at
one revision, unsupported versions and schema changes require review.
Use --registers PATH for a new captured register snapshot. This rebuilds
shared dimensions. Rebuild the baseline for changes to historical identity
mappings, since unchanged match rows retain their original resolution.

## Reading a consistent snapshot

```python
from pathlib import Path
from cricsheet_lakehouse.incremental import current, read_table

snapshot = current(Path("data/incremental"))
balls = read_table(spark, snapshot, "deliveries")
events = read_table(spark, snapshot, "wicket")
```

Keep the same snapshot for all reads in one report. Original Delta paths
continue to show historical data. The incremental raw_matches table is
also accessed through read_table. Each successful batch has a manifest
with source, revisions, hashes and check results. An unchanged replay
without a register change creates no batch.

## Operating limits

Use one local writer on a filesystem supporting hard links. The default
root is data/incremental. Use --root to isolate another baseline. A commit
JSON file makes a validated batch visible. Failed attempts can leave
unreferenced batch directories. Retry against the same root without
--baseline if commit zero already exists. Keep all referenced directories
in place because the commits contain absolute paths.

This implementation targets small updates. It rebuilds shared dimensions,
stores the match index per commit and reads prior batches through unions.
Periodically rebuild and accept a new baseline in a separate root to
bound query cost. Compaction is manual. For daily scheduling, see
[operations](OPERATIONS.md).
