"""Run and monitor a single-writer Cricsheet refresh."""

import argparse
import json
import os
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import api, bronze, catalog, dashboard, incremental, landing, live, registers
from .acceptance import manifest


def now():
    return datetime.now(UTC)


def save(path, value):
    tmp = path.with_name(uuid.uuid4().hex + ".pending")
    tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    tmp.replace(path)


@contextmanager
def writer(path):
    # The OS releases the lock even if the process is interrupted.
    with path.open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def window(last, start):
    age = start - datetime.fromisoformat(last)
    if age < timedelta(0):
        raise ValueError("Checkpoint is in the future")
    for days in (2, 7, 30):
        if age < timedelta(days=days, hours=-6):
            return f"added-{days}"
    return "full"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def metrics(folder, report):
    """Expose textfile collector metrics with no private path labels."""
    last = load(folder / "success.json") if (folder / "success.json").exists() else {}
    good = datetime.fromisoformat(last["started"]).timestamp() if last else 0
    stats = {
        "last_success_timestamp_seconds": good,
        "last_attempt_success": int(report["status"] == "ok"),
        "last_attempt_matches": report.get("matches", 0),
        "last_attempt_warnings": len(report["warnings"]),
        "published_version": last.get("version", -1),
    }
    tmp = folder / (report["id"] + ".tmp")
    tmp.write_text(
        "".join(f"cricsheet_{k} {v}\n" for k, v in stats.items()),
        encoding="utf-8",
        newline="\n",
    )
    tmp.replace(folder / "cricsheet.prom")


def check_layers(state, gold):
    if (
        state["version"] != gold["version"]
        or state["batches"] != gold["history"]
        or state["base"] != gold["base"]
    ):
        raise ValueError("Silver and Gold commits disagree")
    if not gold["layers"] or not gold["layers"][0]["counts"]["results"]:
        raise ValueError("Missing IPL baseline")
    for layer in gold["layers"]:
        for table in live.FACTS:
            if (
                table not in layer["counts"]
                or not (Path(layer["path"]) / table / "_delta_log").is_dir()
            ):
                raise ValueError(f"Missing Gold table: {table}")


def health(root, at):
    ops = root / "operations"
    latest = load(ops / "latest.json")
    if latest["status"] != "ok":
        raise ValueError(
            f"{latest['status']} at {latest['step']}: {latest.get('error', '')}"
        )
    age = at - datetime.fromisoformat(latest["started"])
    if not timedelta(0) <= age < timedelta(hours=36):
        raise ValueError("No successful refresh in the last 36 hours or clock changed")
    silver = incremental.current(root / "incremental")
    gold = incremental.current(root / "gold/live")
    check_layers(silver, gold)
    if (
        latest["version"] != gold["version"]
        or Path(gold["source"]) != (root / "incremental").resolve()
    ):
        raise ValueError("Unpublished changes since the last refresh")
    if (
        not Path(latest["dashboard"]).is_file()
        or Path(latest["dashboard"]).stat().st_size != latest["bytes"]
    ):
        raise ValueError("Dashboard missing or truncated")
    if "catalog_changes" in latest and (
        api.fetch(root / "analytics.sqlite", "/v1/matches", {"limit": 1})["version"]
        != latest["version"]
    ):
        raise ValueError("Stale catalog")
    return latest


def refresh(root, full=False):
    from .spark import session

    ops = root / "operations"
    ops.mkdir(parents=True, exist_ok=True)
    source = root / "incremental"
    target = root / "gold/live"
    with writer(ops / "writer.lock"):
        start = now()
        name = start.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex
        report = {
            "started": start.isoformat(),
            "id": name,
            "status": "running",
            "warnings": [],
        }

        def step(label):
            report["step"] = label
            save(ops / "latest.json", report)

        spark = None
        try:
            step("preflight")
            silver = incremental.current(source)
            if any(target.glob("commit-*.json")):
                live.plan(incremental.current(target), source, silver)
            previous = (
                load(ops / "success.json") if (ops / "success.json").exists() else {}
            )
            phases = Path(silver["base"]["ball_phase"]).parent
            baseline = Path(manifest(phases)["landing"])
            anchor = previous.get("started") or manifest(baseline)["started_at"]
            feed = "full" if full else window(anchor, start)
            report["feed"] = feed
            step("landing")
            run = landing.land(root / "landing", feed)
            report["landing"] = str(run.resolve())
            step("verification")
            meta = bronze.verify(run)
            counts, changed = incremental.classify(silver["matches"], meta["matches"])
            report.update(
                actions=counts, matches=meta["match_count"], sha256=meta["sha256"]
            )
            if not meta["match_count"]:
                report["warnings"].append("Empty recent feed")
            if counts.get("stale"):
                report["warnings"].append("Older revisions ignored")
            if changed:
                step("silver")
                spark = session()
                try:
                    incremental.apply_run(spark, source, run)
                except ValueError as error:
                    if not str(error).startswith("Unregistered identity in "):
                        raise
                    step("register refresh")
                    refreshed = registers.capture(root / "registers")
                    incremental.apply_run(spark, source, run, refreshed)
                silver = incremental.current(source)
            step("gold")
            prior = (
                incremental.current(target)
                if any(target.glob("commit-*.json"))
                else None
            )
            if not prior or prior["version"] != silver["version"]:
                spark = spark or session()
            gold = live.update(spark, source, target)
            check_layers(silver, gold)
            report.update(version=gold["version"], total_matches=len(silver["matches"]))
            database = root / "analytics.sqlite"
            if database.exists() or "catalog_changes" in previous:
                step("catalog")
                report["catalog_changes"] = catalog.refresh(source, database)
                if (
                    api.fetch(database, "/v1/matches", {"limit": 1})["version"]
                    != gold["version"]
                ):
                    raise ValueError("Catalog version mismatch")
            step("dashboard")
            report["template_hash"] = dashboard.template_hash()
            file = Path(previous.get("dashboard", ""))
            if (
                previous.get("version") != gold["version"]
                or previous.get("template_hash") != report["template_hash"]
                or not file.is_file()
                or file.stat().st_size != previous.get("bytes")
            ):
                spark = spark or session()
                file = dashboard.export(spark, target, root / "dashboards")
            report.update(dashboard=str(file.resolve()), bytes=file.stat().st_size)
            if not report["bytes"]:
                raise ValueError("Empty dashboard")
            step("shutdown")
            if spark is not None:
                spark.stop()
                spark = None
            if (
                database.exists()
                and (root / "insights.sqlite").is_file()
                and not (root / "recap-series.json").is_file()
            ):
                from .insight_store import refresh as refresh_insights

                try:
                    report["insights"] = refresh_insights(root)
                except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
                    report["warnings"].append(f"Insight store stale: {exc}")
            if database.exists() and (root / "recap-series.json").is_file():
                from .recaps import refresh as refresh_recaps

                try:
                    report["recaps"] = refresh_recaps(root)
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    OSError,
                    AttributeError,
                    sqlite3.Error,
                ) as exc:
                    report["warnings"].append(f"Recap queue stale: {exc}")
            report.update(status="ok", step="complete", finished=now().isoformat())
            save(ops / "success.json", report)
        except Exception as error:
            report.update(
                status="failed", error=str(error)[:600], finished=now().isoformat()
            )
            raise
        finally:
            save(ops / (name + ".json"), report)
            save(ops / "latest.json", report)
            if report["status"] != "ok" or report["warnings"]:
                save(ops / ("alert-" + name + ".json"), report)
            metrics(ops, report)
            if report["status"] != "ok" or report["warnings"]:
                print(json.dumps(report), file=sys.stderr)
            if spark is not None:
                spark.stop()
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "health"])
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument(
        "--full", action="store_true", help="Force a full reconciliation"
    )
    args = parser.parse_args()
    try:
        result = (
            refresh(args.root, args.full)
            if args.command == "run"
            else health(args.root, now())
        )
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"Cricsheet {args.command} failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
