"""Report catalog coverage, with optional hash-verified source metadata."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from html import escape
from pathlib import Path
from zipfile import BadZipFile

from .discover import sources

FIELDS = ("gender", "level", "format", "balls_per_over")


def inventory(db, archives=None):
    groups = {}
    ids = {}
    hashes = {}
    fields = (*FIELDS, "competition")
    for row in db.execute("""SELECT gender,level,format,balls_per_over,competition,match_id,date,season,sha256,
           EXISTS(SELECT 1 FROM figures f WHERE f.match_id=m.match_id AND f.batted=1),
           EXISTS(SELECT 1 FROM batter_pressure b WHERE b.match_id=m.match_id)
           FROM matches m ORDER BY gender,level,format,balls_per_over,competition,date,match_id"""):
        key = tuple(row[:5])
        mid, day, season, digest, batting, pressure = row[5:]
        scope = groups.setdefault(
            key,
            {
                **dict(zip(fields, key, strict=True)),
                "matches": 0,
                "first": day,
                "seasons": set(),
                "with_batting": 0,
                "with_pressure": 0,
            },
        )
        scope["matches"] += 1
        scope["last"] = day
        scope["seasons"].add(season)
        scope["with_batting"] += batting
        scope["with_pressure"] += pressure
        ids[mid] = key
        hashes[mid] = digest
    gaps = Counter()
    if archives:
        for mid, doc in sources(hashes, archives):
            info = doc["info"]
            flags = []
            if not info.get("event", {}).get("name"):
                flags.append("no_event_name")
            if not info.get("player_of_match"):
                flags.append("no_player_of_match")
            if not info.get("city"):
                flags.append("no_city")
            if info.get("missing"):
                flags.append("declared_missing_metadata")
            if info["match_type"] in ("T20", "IT20", "ODI", "ODM") and not any(
                i.get("powerplays") for i in doc["innings"]
            ):
                flags.append("limited_overs_without_powerplay_ranges")
            gaps.update(flags)
            groups[ids[mid]].setdefault("source_flags", Counter()).update(flags)
    for g in groups.values():
        g["seasons"] = sorted(g["seasons"])
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "matches": len(ids),
        "scope_count": len({k[:4] for k in groups}),
        "event_names": len({k[4] for k in groups if k[4]}),
        "unnamed": sum(g["matches"] for g in groups.values() if not g["competition"]),
        "archive_flags": dict(gaps) if archives else None,
        "groups": list(groups.values()),
    }


def page(report):
    rows = []
    for g in report["groups"]:
        flags = g.get("source_flags")
        notes = (
            "Not scanned"
            if flags is None
            else ", ".join(
                f"{k.replace('_', ' ')} ({n})" for k, n in sorted(flags.items())
            )
            or "None flagged"
        )
        cells = [
            g["competition"] or "Unnamed event",
            g["gender"],
            g["level"],
            g["format"],
            g["balls_per_over"],
            g["matches"],
            g["with_batting"],
            g["with_pressure"],
            g["first"],
            g["last"],
            notes,
        ]
        rows.append(
            "<tr>" + "".join("<td>" + escape(str(v)) + "</td>" for v in cells) + "</tr>"
        )
    return (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cricket coverage</title><style>
body{margin:3%;background:#f4f6ef;color:#092a30;font:16px/1.5 Arial}h1{margin-bottom:4px}
section{overflow:auto;max-height:65vh}table{border-spacing:0;background:white;width:100%;font-size:14px}
th,td{padding:10px;text-align:left;border-bottom:1px solid #d8e2de}
th{position:sticky;top:0;color:white;background:#0d4143}td:first-child{font-weight:bold;min-width:180px}
td:last-child{min-width:240px}td:nth-child(9),td:nth-child(10){white-space:nowrap}
input,button,select{padding:9px;margin:0 8px 10px 0;font:inherit}output{font-weight:bold}
</style><h1>Cricket coverage</h1>
<p>Cricsheet match data in this catalog. Event names include tours and naming changes. Pressure counts cover qualifying standard chases. Metadata flags can overlap.</p>
<input type="search" placeholder="Find an event" aria-label="Event">
<select aria-label="Gender"><option value="">All genders</option></select>
<select aria-label="Level"><option value="">All levels</option></select>
<select aria-label="Format"><option value="">All formats</option></select>
<select aria-label="Balls per over"><option value="">All over lengths</option></select>
<button>Reset</button><output></output>
<section><table><thead><tr><th>Event</th><th>Gender</th><th>Level</th><th>Format</th><th>Balls/over</th><th>Matches</th><th>Batting</th><th>Pressure</th><th>First</th><th>Latest</th><th>Source flags</th></tr></thead>
<tbody>"""
        + "".join(rows)
        + """</tbody></table></section><p>Data from <a href="https://cricsheet.org/">Cricsheet</a> under the <a href="https://opendatacommons.org/licenses/by/1-0/">Open Data Commons Attribution License</a>.</p>
<script>
const rows=Array.from(document.querySelectorAll("tbody tr")),fields=Array.from(document.querySelectorAll("input,select"))
function filter(){
 let n=0,m=0
 for(const r of rows){
 r.hidden=!fields.every((f,i)=>!f.value||(i?r.cells[i].textContent===f.value:r.cells[i].textContent.toLowerCase().includes(f.value.toLowerCase())))
 if(!r.hidden){n++;m+=Number(r.cells[5].textContent)}
 }
 document.querySelector("output").textContent=m.toLocaleString("en-US")+" matches / "+n+" groups"
}
fields.forEach((f,i)=>{if(i)for(const v of [...new Set(rows.map(r=>r.cells[i].textContent))].sort())f.add(new Option(v,v));f.oninput=filter})
document.querySelector("button").onclick=()=>{fields.forEach(f=>f.value="");filter()}
filter()
</script></html>"""
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument("--archive", type=Path, action="append")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--editions", action="store_true", help="Check pinned IPL/WPL season leaders")
    args = parser.parse_args()
    if args.editions and (args.archive or args.out):
        parser.error("--editions reads the catalog and prints JSON without --archive or --out")
    try:
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            if args.editions:
                from .edition_checks import edition_inventory

                report = edition_inventory(db)
                print(json.dumps(report, indent=2))
                if report["held"]:
                    raise SystemExit(1)
                return
            report = inventory(db, args.archive)
        if args.out:
            with args.out.open("x", encoding="utf-8") as stream:
                if args.out.suffix.lower() == ".html":
                    stream.write(page(report))
                else:
                    json.dump(report, stream, indent=2)
            print({k: v for k, v in report.items() if k != "groups"})
        else:
            print(json.dumps(report, indent=2))
    except (ValueError, OSError, sqlite3.Error, BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
