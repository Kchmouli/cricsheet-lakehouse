"""Versioned local recap statistics. No draft generation or owner actions."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

from . import recaps
from .timing import india_today

RULES = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions(
 id INTEGER PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL,
 recorded TEXT NOT NULL, catalog_version INTEGER, rules INTEGER NOT NULL,
 payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS history ON revisions(kind,subject,id);
CREATE TABLE IF NOT EXISTS heads(
 kind TEXT,subject TEXT,signature TEXT,revision INTEGER REFERENCES revisions,
 PRIMARY KEY(kind,subject));
CREATE VIEW IF NOT EXISTS latest AS
 SELECT r.* FROM heads h JOIN revisions r ON h.revision=r.id;
CREATE VIEW IF NOT EXISTS insights AS
 SELECT r.kind,r.subject,r.id AS revision,r.recorded,r.catalog_version,
 CAST(j.key AS INTEGER)+1 AS rank,json_extract(j.value,'$.topic') AS topic,
 json_extract(j.value,'$.summary') AS summary,j.value AS evidence
 FROM latest r,json_each(r.payload,'$.insights') j;
CREATE TABLE IF NOT EXISTS checkpoint(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), synced TEXT,catalog_version INTEGER,rules INTEGER);
"""


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def signatures(db, today):
    # A new or revised earlier fixture can enter a comparison even if it
    # was absent from the previous sample. Only strictly earlier dates count.
    rows = db.execute("""SELECT competition,level,gender,format,balls_per_over,date,match_id,sha256
        FROM matches ORDER BY competition,level,gender,format,balls_per_over,date,match_id""")
    for group, fixtures in groupby(rows, key=lambda r: tuple(r[:5])):
        history = hashlib.sha256()
        comparable = group[0] and group[3] in ("T20", "ODI", "ODM")
        for day, same_day in groupby(fixtures, key=lambda r: r[5]):
            prefix = history.hexdigest() if comparable else ""
            for row in same_day:
                mid = row[6]
                raw = encode(tuple(row))
                yield (
                    mid,
                    row[7],
                    encode([RULES, raw, prefix, day <= today.isoformat()]),
                )
                history.update(raw.encode())


def sync(db, store, editions, today):
    stats, _ = sync_with_queue(db, store, editions, today, None, require_queue=False)
    return stats


def sync_with_queue(db, store, editions, today, previous, *, require_queue=True):
    """Build one queue from the same transaction used for the revision index."""
    queue = None
    store.executescript(SCHEMA)
    version = db.execute("SELECT version FROM checkpoint").fetchone()
    version = version[0] if version else None
    stamp = datetime.now(UTC).isoformat()
    stats = {"computed": 0, "reused": 0, "revisions": 0, "removed": 0}
    with store:
        store.execute("BEGIN IMMEDIATE")
        prior = {
            (k, s): (sig, rev)
            for k, s, sig, rev in store.execute("SELECT * FROM heads")
        }

        def save(kind, key, signature, payload):
            old = prior.pop((kind, key), None)
            text = encode(payload)
            if (
                old
                and store.execute(
                    "SELECT payload FROM revisions WHERE id=?", (old[1],)
                ).fetchone()[0]
                == text
            ):
                rev = old[1]
            else:
                rev = store.execute(
                    "INSERT INTO revisions(kind,subject,recorded,catalog_version,rules,payload) VALUES(?,?,?,?,?,?)",
                    (kind, key, stamp, version, RULES, text),
                ).lastrowid
                stats["revisions"] += 1
            store.execute(
                "INSERT OR REPLACE INTO heads VALUES(?,?,?,?)",
                (kind, key, signature, rev),
            )

        for mid, digest, sig in signatures(db, today):
            old = prior.get(("match", mid))
            if old and sig == old[0]:
                prior.pop(("match", mid))
                stats["reused"] += 1
                continue
            item = recaps.match_record(db, mid, today, {}, digest, None)
            save("match", mid, sig, item)
            stats["computed"] += 1

        if editions or require_queue:
            queue = recaps.build(
                db, editions, today, previous, lookup=lambda mid: cached(store, mid)
            )
            for key, entry in queue["tours"].items():
                save("tour", key, encode([RULES, entry["state"]]), entry)
            for key, entry in queue["series"].items():
                save("series", key, encode([RULES, entry["state"]]), entry)
        for kind, key in prior:
            store.execute("DELETE FROM heads WHERE kind=? AND subject=?", (kind, key))
            stats["removed"] += 1
        store.execute(
            "INSERT OR REPLACE INTO checkpoint VALUES(1,?,?,?)", (stamp, version, RULES)
        )
    return stats, queue


def cached(store, mid):
    row = store.execute(
        "SELECT payload FROM latest WHERE kind='match' AND subject=?", (mid,)
    ).fetchone()
    if not row:
        raise ValueError(f"Unindexed match {mid}")
    record = json.loads(row[0])
    return record["insights"], record["window_teams"]


def refresh(root):
    config = root / "recap-series.json"
    editions = (
        json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else []
    )
    if not isinstance(editions, list):
        raise TypeError("Expected a series array")
    with (
        closing(
            sqlite3.connect(
                (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
            )
        ) as db,
        closing(sqlite3.connect(root / "insights.sqlite")) as store,
    ):
        db.execute("BEGIN")
        return sync(db, store, editions, india_today())


def past_actions(root, results):
    """Match saved facts to intact local exports, never authorize reuse."""
    from .approval import snapshot

    ledger = root / "owner-decisions.sqlite"
    if not ledger.is_file():
        return
    with closing(
        sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        rows = db.execute("""SELECT folder,platform,version,action,recorded FROM decisions
        WHERE id IN (SELECT max(id) FROM decisions GROUP BY folder,platform,version)
        ORDER BY id DESC""").fetchall()
    for folder, platform, version, action, recorded in rows:
        path = Path(folder)
        try:
            story = json.loads((path / "story.json").read_text(encoding="utf8"))
            request = story["recap"]
            kind = {"series": "series", "matches": "match", "tours": "tour"}[
                request["kind"]
            ]
            leads = story["evidence"]["leads"]
            if snapshot(path, platform)[0] != version:
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for result in results:
            if (result["kind"], result["subject"]) != (kind, request["id"]):
                continue
            for lead in leads:
                if {
                    k: v
                    for k, v in result["_lead"].items()
                    if k != "comparison" or k in lead
                } == lead:
                    result["past_exports"].append(
                        {
                            "platform": platform,
                            "last_action": action,
                            "recorded": recorded,
                            "version": version,
                        }
                    )
                    break


def search(root, term, limit=10):
    """Look up saved leads without updating either database."""
    if not 1 <= limit <= 100:
        raise ValueError("Use a limit between 1 and 100")
    dbpath = (root / "insights.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(dbpath, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.create_function(
            "contains_term", 1, lambda s: int(term.casefold() in s.casefold())
        )
        results = [
            dict(r)
            for r in db.execute(
                """
            SELECT i.kind,i.subject,i.revision,i.rank,i.topic,i.summary,i.evidence,
            json_extract(r.payload,'$.date') AS day,
            json_extract(r.payload,'$.competition') AS competition,
            json_extract(i.evidence,'$.comparison.hits') AS hits,
            json_array_length(i.evidence,'$.comparison.sample') AS sample_size
            FROM insights i JOIN revisions r ON r.id=i.revision
            WHERE contains_term(i.subject||' '||i.topic||' '||i.summary||' '||
                coalesce(json_extract(r.payload,'$.competition'),'')||' '||
                coalesce(json_extract(r.payload,'$.teams'),''))
            ORDER BY day DESC,i.subject,i.rank LIMIT ?
        """,
                (limit,),
            )
        ]
    for item in results:
        item["_lead"] = json.loads(item.pop("evidence"))
        item["past_exports"] = []
    past_actions(root, results)
    for item in results:
        del item["_lead"]
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument(
        "--find",
        help="Search saved summaries, subjects, competitions, teams and topics",
    )
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    result = (
        refresh(args.root)
        if args.find is None
        else search(args.root, args.find, args.limit)
    )
    print(json.dumps(result, indent=2))
