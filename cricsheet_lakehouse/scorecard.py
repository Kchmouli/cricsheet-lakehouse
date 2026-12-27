"""Compare manually transcribed regulation Test, ODI and T20 scorecards."""

TOTALS = ("runs", "wickets", "legal_balls")
BAT = ("runs", "balls")
BOWL = ("legal_balls", "conceded", "wickets")


def numbers(record, keys):
    if any(type(record.get(k)) is not int or record[k] < 0 for k in keys):
        raise ValueError(f"Expected nonnegative integers for {keys}")
    if record.get("wickets", 0) > 10:
        raise ValueError("Too many wickets")


def validate_card(row):
    card = row["scorecard"]
    if (
        row["format"] not in ("ODI", "T20", "Test")
        or not isinstance(card, list)
        or not (2 <= len(card) <= 4 if row["format"] == "Test" else len(card) == 2)
    ):
        raise ValueError("Supply every regulation innings of a Test, ODI or T20")
    if {i["team"] for i in card} != {row["team"], row["opponent"]}:
        raise ValueError("Both teams must bat")
    if any(
        sum(i["team"] == team for i in card) > 2
        for team in (row["team"], row["opponent"])
    ):
        raise ValueError("At most two innings per team")
    for inn in card:
        if set(inn) - {"team", *TOTALS, "batting", "bowling"}:
            raise ValueError("Unknown scorecard field")
        numbers(inn, TOTALS)
        for role, keys in (("batting", BAT), ("bowling", BOWL)):
            players = inn.get(role, {})
            if not isinstance(players, dict):
                raise TypeError("Use player names as keys")
            for name, stats in players.items():
                if (
                    not name.strip()
                    or not isinstance(stats, dict)
                    or set(stats) != set(keys)
                ):
                    raise ValueError(f"Invalid {role} entry")
                numbers(stats, keys)


def compare_card(db, mid, card):
    issues = []

    def compare(label, keys, expected, actual):
        if len(actual) != 1:
            issues.append(f"{label} has {len(actual)} catalog matches")
            return
        for k, v in zip(keys, actual[0], strict=True):
            if v != expected[k]:
                issues.append(f"{label} {k} expected {expected[k]}, found {v}")

    if db.execute("SELECT count(*) FROM innings WHERE match_id=?", (mid,)).fetchone()[
        0
    ] != len(card):
        issues.append("Innings count differs")
    for n, inn in enumerate(card, 1):
        label = f"Innings {n}"
        totals = db.execute(
            "SELECT team,runs,wickets,legal_balls FROM innings WHERE match_id=? AND number=? AND forfeited=0",
            (mid, n),
        ).fetchall()
        compare(label, ("team", *TOTALS), inn, totals)
        for role, keys, team in (
            ("batting", BAT, inn["team"]),
            (
                "bowling",
                BOWL,
                next(i["team"] for i in card if i["team"] != inn["team"]),
            ),
        ):
            for name, expected in inn.get(role, {}).items():
                sql = (
                    "SELECT runs,balls FROM figures WHERE batted=1"
                    if role == "batting"
                    else "SELECT legal_balls,conceded,wickets FROM figures WHERE (legal_balls>0 OR conceded>0 OR wickets>0)"
                )
                actual = db.execute(
                    sql + " AND match_id=? AND number=? AND team=? AND player=?",
                    (mid, n, team, name),
                ).fetchall()
                compare(f"{label} {role} {name}", keys, expected, actual)
    return issues
