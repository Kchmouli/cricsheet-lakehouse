"""Publish validated, replayable source archives as immutable runs."""

import hashlib
import json
import re
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen
from zipfile import ZipFile

BASE = "https://cricsheet.org/downloads/"
FEEDS = {"full": "all_json.zip"} | {
    f"{kind}-{days}": f"recently_{kind}_{days}_json.zip"
    for kind in ("added", "played")
    for days in (2, 7, 30)
}


def download(url, target):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=300) as response, target.open("wb") as out:
                while chunk := response.read(1024 * 1024):
                    out.write(chunk)
            return
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def inspect_archive(path):
    matches = {}
    notices = []
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename
            if name.lower() in {"readme.txt", "license.txt"}:
                notices.append(name)
                continue
            if not re.fullmatch(r"(?:wi_)?[0-9]+\.json", name):
                raise ValueError(f"Unexpected archive member: {name}")
            if entry.file_size > 32 * 1024 * 1024:
                raise ValueError(f"Oversize match: {name}")
            match_id = name[:-5]
            if match_id in matches:
                raise ValueError(f"Duplicate match: {match_id}")
            raw = archive.read(entry)
            doc = json.loads(raw)
            if not isinstance(doc, dict) or not isinstance(doc.get("info"), dict):
                raise ValueError(f"Missing match info: {name}")
            meta = doc.get("meta")
            if not isinstance(meta, dict) or type(meta.get("revision")) is not int:
                raise ValueError(f"Invalid revision: {name}")
            version = meta.get("data_version")
            if not isinstance(version, str) or not version or meta["revision"] < 1:
                raise ValueError(f"Invalid metadata: {name}")
            matches[match_id] = dict(
                revision=meta["revision"], data_version=version,
                sha256=hashlib.sha256(raw).hexdigest(),
            )
    return matches, notices


def land(root, feed="added-7", source=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    run_id = now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex
    destination = root / run_id
    with TemporaryDirectory(dir=root, prefix=".stage-") as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        archive = stage / "source.zip"
        if source is None:
            origin = BASE + FEEDS[feed]
            download(origin, archive)
        else:
            import shutil

            origin = Path(source).resolve().as_uri()
            shutil.copyfile(source, archive)
        matches, notices = inspect_archive(archive)
        if not matches and source is None and feed == "full":
            raise ValueError("Empty historical archive")
        with archive.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        manifest = dict(
            run_id=run_id, started_at=now.isoformat(), source=origin,
            feed=feed if source is None else "local",
            sha256=checksum, size_bytes=archive.stat().st_size,
            match_count=len(matches), matches=matches, notices=notices,
        )
        (stage / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
        )
        stage.rename(destination)
    return destination


