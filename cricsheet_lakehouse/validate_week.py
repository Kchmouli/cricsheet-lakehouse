"""Validate weekly player and T20 reversal cards against archived deliveries."""

import argparse
import json
import sqlite3
import struct
import zlib
from contextlib import closing
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path
from zipfile import BadZipFile

from .approval import snapshot
from .discover import sources
from .moments import moment
from .turning_point import draft


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def comparison_pool(db, archives, key, start):
    a, b = key[:2]
    rows = db.execute(
        """select match_id,sha256,exists(select 1 from batter_pressure p where p.match_id=m.match_id) from matches m where team1 in (?,?) and team2 in (?,?) and format=? and gender=? and level=? and (competition=? or level='international') and date<?""",
        (a, b, *key, start),
    ).fetchall()
    needed = {m: h for m, h, ok in rows if ok}

    result = {"counts": (len(rows), len(needed)), "bat": {}, "dots": {}, "running": {}}
    for m, d in sources(needed, archives):
        for inn in d["innings"]:
            if inn.get("super_over"):
                continue
            balls = [x for o in inn["overs"] for x in o["deliveries"]]
            for p in {x["bowler"] for x in balls}:
                runs = [x["runs"]["total"] for x in balls if x["bowler"] == p]
                result["dots"][m, p] = max(
                    (len(list(g)) for v, g in groupby(runs) if v == 0), default=0
                )
            n = 10 if key[2] == "T20" else 20
            for p in {x["batter"] for x in balls}:
                runs = [
                    x["runs"]["batter"]
                    for x in balls
                    if x["batter"] == p and not x.get("extras", {}).get("wides")
                ]
                windows = [runs[i : i + 10] for i in range(len(runs) - 9)]
                best = max((sum(w) for w in windows if max(w) <= 3), default=None)
                if best is not None:
                    result["running"][m, p] = best
                if len(runs) >= 2 * n:
                    result["bat"][m, p] = (sum(runs[:n]), sum(runs[-n:]))
    return result


def portrait(png, height=1350):
    require(png.startswith(bytes.fromhex("89504e470d0a1a0a")), "Invalid PNG signature")
    pos = 8
    data = bytearray()
    channels = 0
    while pos + 12 <= len(png):
        size, kind = struct.unpack_from(">I4s", png, pos)
        end = pos + 8 + size
        require(
            end + 4 <= len(png)
            and zlib.crc32(png[pos + 4 : end])
            == int.from_bytes(png[end : end + 4], "big"),
            "Damaged PNG chunk",
        )
        chunk = png[pos + 8 : end]
        if kind == b"IHDR":
            require(
                pos == 8
                and size == 13
                and chunk[:9] == struct.pack(">IIB", 1080, height, 8)
                and chunk[9] in (2, 6)
                and chunk[10:] == bytes(3),
                f"Expected 1080 by {height} RGB or RGBA",
            )
            channels = 3 if chunk[9] == 2 else 4
        elif kind == b"IDAT":
            data.extend(chunk)
        elif kind == b"IEND":
            require(
                channels and not size and end + 4 == len(png), "Invalid PNG structure"
            )
            stride = 1080 * channels + 1
            decoder = zlib.decompressobj()
            try:
                raw = decoder.decompress(data, stride * height + 1)
            except zlib.error as exc:
                raise ValueError("Invalid PNG compression") from exc
            require(
                decoder.eof
                and not decoder.unused_data
                and len(raw) == stride * height
                and max(raw[::stride]) <= 4,
                "Invalid PNG scanlines",
            )
            return
        pos = end + 4
    raise ValueError("Incomplete PNG")


def check(db, archives, root, alternates, start, row, pools, seen):
    c = row["suggestion"]
    f = root / alternates / c["match_id"] if c else root / row["existing_draft"]
    require(f.resolve().is_relative_to(root.resolve()), "Outside social folder")
    version = snapshot(f, "x")[0]
    s = read(f / "story.json")
    mid = s["match_id"]
    require(
        mid == f.name and mid.isdecimal() and mid not in seen,
        "Invalid or duplicate match ID",
    )
    seen.add(mid)
    for name, text, limit in [
        ("x-01.txt", s["posts"][0], 280),
        ("instagram.txt", s["instagram"], 2200),
    ]:
        require(
            (f / name).read_text(encoding="utf-8") == text and len(text) <= limit,
            f"Incorrect {name}",
        )
    portrait((f / "01.png").read_bytes())
    record = db.execute(
        "select sha256 from matches where match_id=?", (mid,)
    ).fetchone()
    require(record, "Match missing from catalog")
    digest = record[0]
    require(digest == s["sha256"], "Source or title mismatch")
    _, doc = next(sources({mid: digest}, archives))
    require(doc["info"]["dates"][0] == s["date"], "Incorrect match statistic")
    require(s["date"] < start, "Match must precede week")
    if c is None:
        require(s == draft(mid, digest, doc), "Reversal replay mismatch")
        for inn, t in zip(doc["innings"], s["sides"], strict=True):
            require(t["team"] == inn["team"], "Incorrect match statistic")
            for stop, r, w in [(15, "after15", "down"), (20, "final", "wickets")]:
                ds = [
                    d for o in inn["overs"] if o["over"] < stop for d in o["deliveries"]
                ]
                require(
                    sum(d["runs"]["total"] for d in ds) == t[r],
                    "Incorrect match statistic",
                )
                require(
                    sum(
                        wk["kind"] not in ("retired hurt", "retired not out")
                        for d in ds
                        for wk in d.get("wickets", [])
                    )
                    == t[w],
                    "Incorrect match statistic",
                )
            require(
                t["last5"] == t["final"] - t["after15"], "Incorrect match statistic"
            )
        a, b = s["sides"]
        require(
            a["last5"] - b["last5"] == s["swing"]
            and doc["info"]["outcome"]["by"]["runs"] == a["final"] - b["final"],
            "Incorrect match statistic",
        )
        return version, s
    require(s == moment(mid, digest, doc, c["pick"]), "Player replay mismatch")
    require(
        all(c[k] == s[k] for k in ("match_id", "date", "gender", "format"))
        and c["fixture"] == sorted(doc["info"]["teams"]),
        "Fixture mismatch",
    )
    require(
        c["title"] == s["slides"][0]["title"] and c["sha256"] == digest,
        "Source or title mismatch",
    )
    a, b = c["fixture"]
    level, comp = db.execute(
        "select level,competition from matches where match_id=?", (mid,)
    ).fetchone()
    key = (
        a,
        b,
        c["format"],
        c["gender"],
        level,
        comp if level != "international" else None,
    )
    cache_key = (key, start)
    if cache_key not in pools:
        pools[cache_key] = comparison_pool(db, archives, key, start)
    require(
        pools[cache_key]["counts"] == (c["catalog_matches"], c["eligible_matches"]),
        "Incorrect match coverage",
    )
    pool = pools[cache_key][s["mode"]]
    v = pool[mid, s["player"]]
    if s["mode"] == "bat":
        require(
            v == tuple(sum(r["runs"]) for r in s["rows"]), "Incorrect match statistic"
        )
        pool = {k: y - x for k, (x, y) in pool.items()}
    elif s["mode"] == "running":
        part = s["rows"][0]["runs"]
        require(
            len(part) == 10 and max(part) <= 3 and sum(part) == v,
            "Incorrect running window",
        )
    else:
        require(v == sum(len(r["runs"]) for r in s["rows"]), "Incorrect bowling streak")
    require(pool[mid, s["player"]] == c["value"], "Incorrect match statistic")
    require(
        len(pool) == c["eligible_innings"]
        and sum(x >= c["value"] for x in pool.values()) == c["equal_or_higher"],
        "Incorrect rarity counts",
    )
    require(
        c["value"] > 0 and c["equal_or_higher"] * 10 <= len(pool),
        "Outside rarity threshold",
    )
    return version, s


def validate(db, archives, root, days, alternates="weekly-alternates"):
    start = date.fromisoformat(days[0]["day"])
    require(
        [d["day"] for d in days]
        == [(start + timedelta(days=i)).isoformat() for i in range(7)],
        "Expected seven consecutive days",
    )
    results = []
    pools = {}
    seen = set()
    for row in days:
        if (
            row.get("reason") in ("past", "deferred")
            and row.get("suggestion") is None
            and row.get("existing_draft") is None
        ):
            results.append(
                {"day": row["day"], "status": "SKIPPED", "issues": [row["reason"]]}
            )
            continue
        try:
            cutoff = date.fromisoformat(row.get("generated_on", start.isoformat()))
            gap = (date.fromisoformat(row["day"]) - cutoff).days
            if "generated_on" in row:
                require(
                    gap >= 0 and (gap <= 1 or row.get("advance") is True),
                    "Invalid generation window",
                )
            version, s = check(
                db, archives, root, alternates, cutoff.isoformat(), row, pools, seen
            )
            issues = []
            if "s's 15-over" in s["instagram"]:
                issues.append("Rephrase team possessive")
            if "respectively" in s["posts"][0]:
                issues.append("Label both teams in X score comparison")
            result = {
                "status": "WARNING" if issues else "PASS",
                "issues": issues,
                "version": version,
            }
        except (
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            IndexError,
            OSError,
            sqlite3.Error,
            BadZipFile,
        ) as exc:
            pools.clear()
            result = {"status": "FAIL", "issues": [str(exc)]}
        results.append({"day": row["day"], **result})
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("week", type=Path)
    p.add_argument("--alternates", default="weekly-alternates")
    p.add_argument("--archive", type=Path, action="append", required=True)
    p.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    args = p.parse_args()
    try:
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            report = validate(
                db,
                args.archive,
                args.week.parent,
                read(args.week)["days"],
                args.alternates,
            )
    except (ValueError, KeyError, TypeError, IndexError, OSError, sqlite3.Error) as exc:
        p.error(str(exc))
    print(json.dumps(report, indent=2))
    return max(
        (
            ["PASS", "WARNING", "FAIL"].index(r["status"])
            for r in report
            if r["status"] != "SKIPPED"
        ),
        default=1,
    )


if __name__ == "__main__":
    raise SystemExit(main())
