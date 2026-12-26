"""Resolve one named six-ball competition without combining formats."""

import hashlib
import json

IPL = "Indian Premier League"


def arguments(parser):
    parser.add_argument("--competition", default=IPL)
    parser.add_argument("--gender", choices=("male", "female"))
    parser.add_argument("--level", choices=("club", "international"))
    parser.add_argument("--format", choices=("T20", "IT20"))
    parser.add_argument("--last-seasons", type=int)


def resolve(
    db,
    competition=IPL,
    gender=None,
    level=None,
    format=None,
    last_seasons=None,
    *,
    before=None,
):
    rows = db.execute(
        """SELECT competition,gender,level,format FROM matches
      WHERE competition=? COLLATE NOCASE AND balls_per_over=6 AND format IN ('T20','IT20')
      GROUP BY competition,gender,level,format""",
        (competition,),
    ).fetchall()
    options = [
        tuple(r)
        for r in rows
        if all(
            x is None or x == v
            for x, v in zip((gender, level, format), r[1:], strict=True)
        )
    ]
    if len(options) != 1:
        raise ValueError(
            f"Choose one named six-ball T20 competition. Matching scopes: {options}"
        )
    name, gender, level, format = options[0]
    sql = "competition=? AND gender=? AND level=? AND format=? AND balls_per_over=6"
    params = options[0]
    if before:
        sql += " AND date<?"
        params += (before,)
    seasons = db.execute(
        f"SELECT season FROM matches WHERE {sql} GROUP BY season ORDER BY max(date) DESC,season DESC",
        params,
    ).fetchall()
    if not seasons:
        raise ValueError("No tournament matches before the cutoff")
    if last_seasons is not None:
        if not 1 <= last_seasons <= len(seasons):
            raise ValueError(f"Choose 1 to {len(seasons)} recorded seasons")
        seasons = seasons[:last_seasons]
        sql += " AND season IN (" + ",".join("?" for _ in seasons) + ")"
        params += tuple(r[0] for r in seasons)
    lo, hi = db.execute(
        f"SELECT min(date),max(date) FROM matches WHERE {sql}", params
    ).fetchone()
    label = "IPL" if name == IPL else name
    if name != IPL and not any(
        x in name.lower().split() for x in ("women's", "women", "men's", "men")
    ):
        label += " (W)" if gender == "female" else " (M)"
    return {
        "sql": sql,
        "params": params,
        "label": label,
        "info": {
            "competition": name,
            "gender": gender,
            "level": level,
            "format": format,
            "balls_per_over": 6,
            "first": lo,
            "last": hi,
            "seasons": [r[0] for r in seasons],
        },
    }


def from_args(db, args):
    return resolve(
        db, args.competition, args.gender, args.level, args.format, args.last_seasons
    )


def identify(report, tournament):
    info = tournament["info"]
    report["competition"] = info
    report["label"] = tournament["label"]
    if "scope" in report:
        report["scope"] = report["label"] + ", standard regulation chases"
    if tournament["params"] != (IPL, "male", "club", "T20"):
        key = hashlib.sha256(json.dumps(tournament["params"]).encode()).hexdigest()[:16]
        for c in report["candidates"]:
            c["id"] = "t20-" + key + "-" + c["id"].removeprefix("ipl-")
    return report
