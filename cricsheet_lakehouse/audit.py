"""Reconcile current Bronze with one complete source snapshot."""
from pathlib import Path
from collections import Counter
from time import monotonic

from .bronze import verify


def reconcile(records, expected):
    errors = Counter()
    examples = {}
    seen = set()
    count = 0

    def flag(reason, key):
        errors[reason] += 1
        examples.setdefault(reason, key)

    for row in records:
        count += 1
        key = row["match_id"]
        if key in seen:
            flag("duplicate", key)
        seen.add(key)
        if key not in expected:
            flag("unexpected", key)
            continue
        meta = expected[key]
        if any(row[k] != meta[k] for k in ("revision", "data_version", "sha256")):
            flag("metadata", key)
        if row["actual"] != meta["sha256"]:
            flag("payload", key)
        if row["source_file"] != key + ".json" or not all(row[k] for k in ("run_id", "feed", "ingested_at")):
            flag("lineage", key)
    for key in expected.keys() - seen:
        flag("missing", key)
    return dict(rows=count, unique=len(seen), errors=dict(errors), examples=examples)


def audit(run, target, spark):
    from delta.tables import DeltaTable
    start = monotonic()
    manifest = verify(run)
    table = DeltaTable.forPath(spark, Path(target).resolve().as_uri())
    version = table.history(1).first().version
    rows = table.toDF().selectExpr("match_id", "revision", "data_version", "sha256",
                                    "sha2(raw_json,256) as actual", "source_file",
                                    "feed", "ingested_at", "run_id")
    result = reconcile(rows.collect(), manifest["matches"])
    result.update(run=manifest["run_id"], archive_sha256=manifest["sha256"],
                  archive_bytes=manifest["size_bytes"], expected=manifest["match_count"],
                  version=version, seconds=round(monotonic()-start, 2))
    return result


def main():
    import argparse
    import json
    from .spark import session

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    spark = session()
    try:
        result = audit(args.run, args.target, spark)
        report = json.dumps(result, indent=2, sort_keys=True)
        if args.report:
            args.report.write_text(report, encoding="utf-8")
        print(report)
        if result["errors"] or not result["expected"]:
            raise SystemExit(1)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()

