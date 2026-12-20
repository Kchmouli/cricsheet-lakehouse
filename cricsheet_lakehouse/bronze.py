"""Single-writer Bronze ingestion for validated landing snapshots."""
import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

from .landing import inspect_archive

SUPPORTED = ("1.2.0", "1.3.0")


def verify(run):
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    archive = run / "source.zip"
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != manifest["sha256"]:
            raise ValueError("Archive checksum mismatch")
    matches, _ = inspect_archive(archive)
    if matches != manifest["matches"] or len(matches) != manifest["match_count"]:
        raise ValueError("Manifest does not match archive")
    return manifest


def classify(old, new):
    version = new["data_version"]
    if version not in SUPPORTED:
        return "unsupported"
    if old is None:
        return "inserted"
    if version != old["data_version"]:
        return "schema_change"
    if new["revision"] < old["revision"]:
        return "stale"
    if new["revision"] > old["revision"]:
        return "updated"
    return "unchanged" if new["sha256"] == old["sha256"] else "conflict"


def load(run, target, spark):
    from tempfile import TemporaryDirectory
    from delta.tables import DeltaTable

    run = Path(run)
    manifest = verify(run)
    path = Path(target).resolve().as_uri()
    existing = {}
    table = None
    if DeltaTable.isDeltaTable(spark, path):
        table = DeltaTable.forPath(spark, path)
        columns = ["match_id", "data_version", "revision", "sha256"]
        for row in table.toDF().select(*columns).collect():
            existing[row["match_id"]] = row

    actions = {}
    for key, meta in manifest["matches"].items():
        action = classify(existing.get(key), meta)
        actions.setdefault(action, []).append(key)
    errors = {k: v for k, v in actions.items() if k in ("unsupported", "schema_change", "conflict")}
    if errors:
        raise ValueError(f"Review required before publication: {errors}")
    changed = actions.get("inserted", []) + actions.get("updated", [])
    if changed:
        now = datetime.now(UTC).isoformat()

        def rows():
            with ZipFile(run / "source.zip") as archive:
                for key in changed:
                    name = key + ".json"
                    yield dict(match_id=key, **manifest["matches"][key],
                               raw_json=archive.read(name).decode("utf-8-sig"),
                               source_file=name, feed=manifest["feed"],
                               run_id=manifest["run_id"], ingested_at=now)

        # Write one temporary JSON Lines stream so Spark reads the raw payloads
        # without collecting the historical dataset on the Python driver.
        with TemporaryDirectory() as tmp:
            source = Path(tmp, "matches.jsonl")
            with source.open("w", encoding="utf-8") as out:
                for row in rows():
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
            schema = ("match_id STRING, data_version STRING, revision LONG, sha256 STRING, "
                      "raw_json STRING, source_file STRING, feed STRING, run_id STRING, "
                      "ingested_at STRING")
            incoming = spark.read.schema(schema).option("mode", "FAILFAST").json(source.as_uri())
            if table is None:
                incoming.write.format("delta").save(path)
            else:
                (table.alias("t").merge(incoming.alias("s"), "t.match_id = s.match_id")
                 .whenMatchedUpdateAll(condition="s.data_version = t.data_version AND s.revision > t.revision")
                 .whenNotMatchedInsertAll().execute())
    return {key: len(ids) for key, ids in actions.items()}


def main():
    from .spark import session

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--target", type=Path, default=Path("data/bronze/raw_matches"))
    args = parser.parse_args()
    spark = session()
    try:
        print(json.dumps(load(args.run, args.target, spark), sort_keys=True))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
