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
        if not count or count != len(story["posts"]):
            raise ValueError("Incomplete series")
        required = (
            {"story.json", "instagram.txt"}
            | {f"{i:02}.png" for i in range(1, count + 1)}
            | {f"x-{i:02}.txt" for i in range(1, count + 1)}
        )
        captions = (
            ["instagram.txt"]
            if platform == "instagram"
            else [f"x-{i:02}.txt" for i in range(1, count + 1)]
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
    try:
        path.stat()
    except FileNotFoundError:
        pass
    else:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            state = status(db, folder, platform, version)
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
            print(json.dumps(preflight(args.folder, args.platform, checked), indent=2))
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
