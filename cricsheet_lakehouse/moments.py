"""Batting acceleration, ten-ball scoring stretches and scoreless deliveries."""

from html import escape

from .social import CREDIT


def longest_dots(totals):
    start = left = best = 0
    for i, runs in enumerate(totals):
        if runs:
            left = i + 1
        elif i - left + 1 > best:
            start, best = left, i - left + 1
    return start, best


def running_window(runs):
    """Earliest highest-scoring ten balls faced with no batter score above three."""
    best = None
    total = length = 0
    for i, value in enumerate(runs):
        if value > 3:
            total = length = 0
            continue
        total += value
        length += 1
        if length > 10:
            total -= runs[i - 10]
        if length >= 10 and (best is None or total > best[1]):
            best = (i - 9, total)
    return best


def moment(mid, digest, doc, pick):
    mode, _, name = pick.partition(":")
    info = doc["info"]
    fmt = info["match_type"]
    if fmt not in ("T20", "ODI") or mode not in ("bat", "dots", "running") or not name:
        raise ValueError("Use bat:name, running:name or dots:name for an ODI or T20")
    batting = mode != "dots"
    role = "batter" if batting else "bowler"
    groups = []
    for inn in doc["innings"]:
        if inn.get("super_over"):
            continue
        balls = [
            (o["over"] + 1, i, d)
            for o in inn["overs"]
            for i, d in enumerate(o["deliveries"], 1)
            if d[role] == name and (not batting or "wides" not in d.get("extras", {}))
        ]
        if balls:
            groups.append((inn["team"], balls))
    if len(groups) != 1:
        raise ValueError("Expected one regulation innings for this player")
    team, balls = groups[0]
    day = info["dates"][0]
    fixture = " v ".join(info["teams"])
    rows = []

    def row(label, start, end):
        part = balls[start:end]
        rows.append(
            {
                "label": label,
                "positions": [[o, i] for o, i, d in part],
                "runs": [
                    d["runs"]["batter" if batting else "total"] for o, i, d in part
                ],
            }
        )

    if mode == "running":
        runs = [d["runs"]["batter"] for _, _, d in balls]
        best = running_window(runs)
        if best is None or not best[1]:
            raise ValueError("No scoring ten-ball window using only 0 to 3 runs")
        start, total = best
        row(f"Balls faced {start + 1} to {start + 10}", start, start + 10)
        part = runs[start : start + 10]
        title = f"{name} scored {total} off 10 consecutive balls faced without a four or six."
        detail = f"1s: {part.count(1)} | 2s: {part.count(2)} | 3s: {part.count(3)} | Dots: {part.count(0)}"
        note = "Best 10-ball stretch with 0 to 3 runs off the bat per ball. Wides excluded."
    elif batting:
        n = 20 if fmt == "ODI" else 10
        if len(balls) < 2 * n:
            raise ValueError("Batting windows overlap")
        row(f"First {n} balls", 0, n)
        row(f"Last {n} balls", -n, None)
        a, b = [sum(r["runs"]) for r in rows]
        total = sum(d["runs"]["batter"] for o, i, d in balls)
        title = f"{name} scored {a} off the first {n} balls and {b} off the last {n}."
        detail = f"{total} runs off {len(balls)} balls"
        note = "Runs off the bat per ball faced. Wides excluded."
    else:
        start, best = longest_dots(d["runs"]["total"] for _, _, d in balls)
        if not best:
            raise ValueError("No scoreless deliveries")
        for offset in range(0, best, 10):
            first = start + offset
            end = min(first + 10, start + best)
            row(f"Deliveries {first + 1} to {end}", first, end)
        title = f"{team} scored no runs off {best} consecutive deliveries from {name}."
        detail = (
            f"Overs {balls[start][0]} to {balls[start + best - 1][0]}"
            if balls[start][0] != balls[start + best - 1][0]
            else f"Over {balls[start][0]}"
        )
        note = "Only this bowler's deliveries count. Other bowlers may have conceded runs in between."
    body = f"{title}\n{detail}\n\n{fixture} | {fmt} | {day}"
    x = (
        body
        + "\n\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
    )
    if len(x) > 280:
        raise ValueError("Shorten X copy")
    return {
        "match_id": mid,
        "sha256": digest,
        "date": day,
        "venue": info["venue"],
        "gender": info["gender"],
        "fixture": fixture,
        "format": fmt,
        "player": name,
        "mode": mode,
        "batting_team": team,
        "rows": rows,
        "detail": detail,
        "note": note,
        "slides": [{"title": title}],
        "posts": [x],
        "instagram": f"{body}\n\n{note}\n\n{CREDIT}",
    }


def card(data, brand):
    highlight = 2 if data["mode"] == "running" else 4
    rows = ""
    for r in data["rows"]:
        cells = "".join(
            f'<span class="{"big" if x >= highlight else ""}">{x}</span>'
            for x in r["runs"]
        )
        rows += f'<div class="row"><b>{escape(r["label"])}</b><strong>{sum(r["runs"])} runs</strong></div><section>{cells}</section>'
    return f"""<!doctype html><meta charset=utf-8><style>
    *{{box-sizing:border-box}}body{{margin:0;font:34px Arial;color:#f7f5ec;background:linear-gradient(135deg,#092834,#12484b)}}
    main{{height:1350px;padding:68px;display:flex;flex-direction:column;justify-content:space-between}}
    header,footer,.row{{display:flex;justify-content:space-between;font-weight:bold;font-size:25px}}
    h1{{font-size:74px;letter-spacing:-2px;margin:24px 0}}strong,header,b{{color:#cefa73}}
    .row{{font-size:36px;margin:24px 0 14px}}section{{display:grid;grid-template-columns:repeat(10,1fr);gap:9px}}
    span{{background:#24565e;text-align:center;padding:15px 0;border-radius:10px;font-weight:bold}}.big{{background:#cefa73;color:#092834}}p{{color:#afdcd8;font-size:29px}}
    </style><main><header>{escape(brand)}<b>ARCHIVE / {data["format"]} / {escape(data["date"])}</b></header>
    <div>{escape(data["fixture"])}<h1>{escape(data["slides"][0]["title"])}</h1>{escape(data["detail"])}</div>
    <div>{rows}<p>{escape(data["note"])}</p></div>
    <footer>Data from Cricsheet.org<b>Open Data Commons Attribution 1.0</b></footer></main>"""
