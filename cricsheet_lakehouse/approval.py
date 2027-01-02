"""Local owner review log. No credentials or publishing operations."""

import argparse
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from zipfile import BadZipFile

ACTIONS = ("approve", "reject", "defer", "changes", "revoke", "published")


def snapshot(folder, platform):
    """Bind the decision to the exact export including all media and evidence."""
    files = sorted(
        p
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".txt", ".json")
    )
    names = {p.name for p in files}
    if "story.json" in names:
        story = json.loads((folder / "story.json").read_text(encoding="utf-8"))
        count = len(story["slides"])
        if story.get("wpl_draft", {}).get("engine") in ("5.1", 6):
            from .series import validate_slides
            validate_slides(story)
        elif not count or count != len(story["posts"]):
            raise ValueError("Incomplete series")
        required = (
            {"story.json", "instagram.txt"}
            | {f"{i:02}.png" for i in range(1, count + 1)}
            | {f"x-{i:02}.txt" for i in range(1, len(story["posts"]) + 1)}
        )
        captions = (
            ["instagram.txt"]
            if platform == "instagram"
            else [f"x-{i:02}.txt" for i in range(1, len(story["posts"]) + 1)]
        )
    else:
        captions = [p.name for p in files if p.suffix == ".txt"]
        if len(captions) != 1:
            raise ValueError(
                "Select a single rendered calendar slot or series directory"
            )
        stem = Path(captions[0]).stem
        required = {
            stem + suffix
            for suffix in (".txt", ".json", "-square.png", "-portrait.png")
        }
    if names != required or any(p.is_symlink() or not p.stat().st_size for p in files):
        raise ValueError("Unexpected, empty or missing draft files")
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    version = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    return version, captions


def insight_keys(folder):
    """Compare structured claims independently of rendering and captions."""
    file, = folder.glob("*.json")
    data = json.loads(file.read_text(encoding="utf-8"))
    if "recap" in data:
        claims = data["evidence"]["leads"]
    elif "critical_draft" in data and file.name == "story.json":
        cfg = data["critical_draft"]
        if cfg.get("source_kind") == "matchup":
            claims = [{
                "batter_id": cfg["batter_id"],
                "bowler_id": cfg["bowler_id"],
                "topic": cfg["topic"],
                "match_ids": cfg["match_ids"],
            }]
        else:
            claims = [{"match_id": cfg["match_id"], "topic": cfg["topic"], "sha256": cfg["sha256"]}]
    elif "match_id" in data and file.name == "story.json":
        claims = [{k: data.get(k) for k in ("match_id", "mode", "player")}]
    elif file.name == "story.json":
        claims = [entry["story"] for entry in data["evidence"]]
    else:
        claims = [data["story"]]
    return claim_keys(claims)


def claim_keys(claims):
    keys = set()
    for claim in claims:
        fact = {k: v for k, v in claim.items() if k not in (
            "id", "review_key", "reviewed", "headline", "repeat_index",
        )}
        if isinstance(fact.get("evidence"), list):
            fact["evidence"] = sorted(fact["evidence"], key=lambda r: json.dumps(r, sort_keys=True))
        keys.add(hashlib.sha256(json.dumps(fact, sort_keys=True).encode()).hexdigest())
    return keys


def similar_publications(db, platform, version, keys):
    """Count matching publications once even if several slides overlap."""
    total = db.execute(
        "SELECT count(DISTINCT version) FROM decisions "
        "WHERE action='published' AND platform=? AND version<>?", (platform, version)
    ).fetchone()[0]
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='published_insights'"
    ).fetchone():
        return 0, total
    indexed = db.execute(
        "SELECT count(DISTINCT version) FROM published_insights "
        "WHERE platform=? AND version<>?", (platform, version)
    ).fetchone()[0]
    matches = set()
    for key in keys:
        matches.update(db.execute(
            "SELECT version FROM published_insights WHERE platform=? AND fact=? AND version<>?",
            (platform, key, version),
        ))
    return len(matches), total - indexed


def ledger(db):
    db.execute("""CREATE TABLE IF NOT EXISTS decisions(
        id INTEGER PRIMARY KEY, folder TEXT, platform TEXT, version TEXT,
        action TEXT, recorded TEXT, note TEXT)""")


def status(db, folder, platform, version):
    # Publication follows the exact export. Approval stays folder-specific.
    if db.execute(
        "SELECT 1 FROM decisions WHERE platform=? AND version=? "
        "AND action='published' LIMIT 1",
        (platform, version),
    ).fetchone():
        return "published"
    last = db.execute(
        "SELECT version,action FROM decisions WHERE folder=? AND platform=? ORDER BY id DESC LIMIT 1",
        (str(folder.resolve()), platform),
    ).fetchone()
    if not last:
        return "pending"
    return last[1] if last[0] == version else "changed"


def preflight(folder, platform, version):
    from .preflight import verify

    result = verify(folder, platform)
    if version != snapshot(folder, platform)[0]:
        raise ValueError("Draft changed during validation")
    return result


def record(db, folder, platform, version, action, note=""):
    if action not in ACTIONS or platform not in ("x", "instagram"):
        raise ValueError("Invalid decision or platform")
    if action in ("approve", "published"):
        preflight(folder, platform, version)
    keys = insight_keys(folder) if action == "published" else set()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if version != snapshot(folder, platform)[0]:
            raise ValueError("Draft changed during review")
        state = status(db, folder, platform, version)
        if state == "published":
            raise ValueError("Already recorded as published")
        if action == "published" and (state != "approve" or not note.strip()):
            raise ValueError(
                "Requires approval of this exact version and a publication reference"
            )
        if action == "revoke" and state not in ("approve", "changed"):
            raise ValueError("No approval to revoke")
        if keys:
            db.execute("""CREATE TABLE IF NOT EXISTS published_insights(
                platform TEXT, fact TEXT, version TEXT,
                PRIMARY KEY(platform, fact, version))""")
            db.executemany(
                "INSERT INTO published_insights VALUES (?,?,?)",
                [(platform, key, version) for key in keys],
            )
        db.execute(
            "INSERT INTO decisions(folder,platform,version,action,recorded,note) VALUES (?,?,?,?,?,?)",
            (
                str(folder.resolve()),
                platform,
                version,
                action,
                datetime.now(UTC).isoformat(),
                note,
            ),
        )


REVIEW_ERRORS = (
    OSError, ValueError, KeyError, TypeError, sqlite3.Error, EOFError,
    BadZipFile, IndexError, AttributeError,
)


def check(folder, platform, path):
    """Replay evidence independently of the read-only publication lookup."""
    version, _ = snapshot(folder, platform)
    blockers = []
    try:
        report = preflight(folder, platform, version)
    except REVIEW_ERRORS as exc:
        report = {}
        blockers.append(f"Evidence or draft validation failed: {exc}")
    state = "pending"
    similar = unindexed = 0
    try:
        path.stat()
    except FileNotFoundError:
        pass
    else:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            state = status(db, folder, platform, version)
            if not blockers and state != "published":
                keys = insight_keys(folder)
                if snapshot(folder, platform)[0] != version:
                    raise ValueError("Draft changed during comparison")
                similar, unindexed = similar_publications(db, platform, version, keys)
    if unindexed:
        report.setdefault("warnings", []).append(
            f"Check {unindexed} older publication(s) manually. No evidence index available."
        )
    if similar:
        report.setdefault("warnings", []).append(
            f"Matching cricket evidence in {similar} previous post(s) on {platform}. "
            "Review the overlap before posting."
        )
    if state == "published":
        blockers.append(f"Already recorded as published on {platform}")
    if state == "changed":
        blockers.append("Draft changed since the last decision. Review this version again.")
    return {
        **report, "platform": platform, "version": version,
        "decision": state, "blockers": blockers,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("platform", choices=("x", "instagram"))
    parser.add_argument(
        "action",
        nargs="?",
        choices=("status", "history", "check", *ACTIONS),
        default="status",
    )
    parser.add_argument("--note", default="")
    args = parser.parse_args()
    try:
        path = Path("data/owner-decisions.sqlite")
        if args.action == "check":
            report = check(args.folder, args.platform, path)
            print(json.dumps(report, indent=2))
            if report["blockers"]:
                parser.exit(2)
            return
        if args.action in ("approve", "published"):
            checked = snapshot(args.folder, args.platform)[0]
            report = preflight(args.folder, args.platform, checked)
            print(json.dumps(report, indent=2))
        path.parent.mkdir(exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            ledger(db)
            if args.action == "history":
                for row in db.execute(
                    "SELECT recorded,action,version,note FROM decisions WHERE folder=? AND platform=? ORDER BY id",
                    (str(args.folder.resolve()), args.platform),
                ):
                    print(*row)
                return
            version, captions = snapshot(args.folder, args.platform)
            if args.action in ("approve", "published") and version != checked:
                raise ValueError("Draft changed after validation")
            print(
                args.platform, status(db, args.folder, args.platform, version), version
            )
            if args.action == "status":
                return
            if args.action == "approve":
                similar, older = similar_publications(
                    db, args.platform, version, insight_keys(args.folder)
                )
                if similar or older:
                    print(f"Review overlap before approval. Matching posts: {similar}. "
                          f"Older posts without evidence index: {older}.")
            if not sys.stdin.isatty():
                raise ValueError("Owner decisions require an interactive terminal")
            for filename in captions:
                print(filename, (args.folder / filename).read_text(encoding="utf-8"))
            print("Inspect all graphics in", args.folder.resolve())
            phrase = f"{args.action} {args.platform} {version[:12]}"
            if input(f"Owner only. Type {phrase} to record this decision: ") != phrase:
                raise ValueError("No decision recorded")
            record(db, args.folder, args.platform, version, args.action, args.note)
            print("Recorded locally. Nothing was sent.")
    except REVIEW_ERRORS as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
