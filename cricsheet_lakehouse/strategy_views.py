"""League report views. No team or competition switches."""

from html import escape

from .league_strategy import METRICS, group
from .story_layout import visual
from .story_refinement import layout

CSS = """<style>
*{box-sizing:border-box}body{margin:0 auto;max-width:1200px;background:#f8f2e6;color:#191614;font:17px/1.5 Arial;padding:20px}
h1,h2{font:700 clamp(28px,4vw,46px)/1.1 Georgia}h3{font:700 25px Georgia}
a{color:#9d2418}section{border-top:3px solid #211c19;margin:24px 0}
.scroll{overflow:auto}table{border-spacing:3px;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:8px;text-align:right;white-space:nowrap}th:first-child{text-align:left}
td{background:#ece4d6}td small{display:block}td.good{background:#1c1917;color:#fff9ef}td.low{background:#facbbe}
figure{margin:12px 0;background:#fffaf1;padding:12px}svg{min-width:620px;width:100%;display:block}
.grid{display:flex;flex-wrap:wrap;gap:8px}.grid img{width:min(100%,360px)}
</style>"""


def heatmap(block):
    text = ['<div class="scroll"><table><tr><th>Team</th>']
    text.extend(f"<th>{k}</th>" for k in (*METRICS, "Balls for / against"))
    text.append("</tr>")
    for d in sorted(block, key=lambda x: x["rank"]["Net"] or 999):
        text.append(f'<tr><th scope="row">{escape(d["team"])}</th>')
        for k in METRICS:
            rank = d["rank"][k]
            if rank is None:
                text.append("<td>—</td>")
                continue
            tint = (
                "good"
                if rank <= len(block) / 3
                else "low"
                if rank > 2 * len(block) / 3
                else ""
            )
            n = str(d[k]) if k in ("Lost", "Taken") else f"{d[k]:.2f}"
            text.append(f'<td class="{tint}">{n}<small>#{rank}</small></td>')
        text.append(f"<td>{d['faced']} / {d['bowled']}</td></tr>")
    return "".join(text) + "</table></div>"


def plot(table, kind):
    groups = group(table, "season")
    last = list(groups.values())[-1]
    ordered = sorted(
        last,
        key=lambda x: (x["rank"]["Win %"] if kind == "bump" else -x["Econ"], x["team"]),
    )
    teams = [x["team"] for x in ordered]
    height = 116 + len(teams) * 38
    paths = []
    keys = []
    if kind == "bump":
        title = "League win percentage rank by season"
        for i, year in enumerate(groups):
            paths.append(
                f'<text x="{56 + i * 480 / max(1, len(groups) - 1)}" y="26" text-anchor="middle">{escape(str(year))}</text>'
            )
    else:
        title = "Scoring rate and bowling economy • latest season"
        ceiling = max(x[k] for x in last for k in ("Bat", "Econ")) + 1
        floor = max(0, min(x[k] for x in last for k in ("Bat", "Econ")) - 1)

        def scale(v):
            return (v - floor) / (ceiling - floor)

        paths.extend(
            [
                f'<path d="M65 16V{height - 62}H550" fill="none" stroke="#191614"/>',
                f'<text x="215" y="{height - 5}">Batting runs per over</text>',
                f'<text transform="translate(15 {height - 60}) rotate(-90)">Economy</text>',
            ]
        )
        for tick in range(int(floor) + 1, int(ceiling) + 1):
            paths.append(
                f'<text x="{65 + 485 * scale(tick)}" y="{height - 38}">{tick}</text><text x="28" y="{height - 62 - (height - 78) * scale(tick)}">{tick}</text>'
            )
    for i, t in enumerate(teams):
        color = (
            "#ac2416",
            "#24201b",
            "#725044",
            "#81314f",
            "#565827",
            "#6c3923",
            "#443444",
            "#185154",
            "#941d13",
            "#494239",
        )[i % 10]
        points = []
        for block in groups.values() if kind == "bump" else [last]:
            row = next((r for r in block if r["team"] == t), None)
            if not row:
                points.append(None)
                continue
            if kind == "bump":
                rank = row["rank"]["Win %"]
                x = 56 + len(points) * 480 / max(1, len(groups) - 1)
                y = 54 + 38 * (rank - 1)
            else:
                x = 65 + 485 * scale(row["Bat"])
                y = height - 62 - (height - 78) * scale(row["Econ"])
            if kind == "bump" and points and points[-1]:
                paths.append(
                    f'<path d="M{points[-1]}L{x},{y}" stroke="{color}" stroke-width="3" fill="none"/>'
                )
            points.append(f"{x},{y}")
            paths.append(
                f'<circle cx="{x}" cy="{y}" r="6" fill="{color}"><title>{escape(t)}</title></circle>'
            )
        prefix = f"#{ordered[i]['rank']['Win %']} " if kind == "bump" else ""
        keys.append(
            f'<text x="595" y="{45 + 38 * i}" fill="{color}">{prefix}{escape(t)}</text>'
        )
        if points[-1]:
            x, y = map(float, points[-1].split(","))
            paths.append(
                f'<path d="M{x},{y}L588,{40 + 38 * i}" stroke="{color}" stroke-opacity=".55" fill="none"/>'
            )
    return (
        f'<figure><figcaption>{title}</figcaption><div class="scroll"><svg role="img" aria-label="{title}" viewBox="0 0 930 {height}" font-size="18">'
        + "".join(paths + keys)
        + "</svg></div></figure>"
    )


def chart(relationship, rows):
    if relationship == "league":
        return heatmap(rows)
    if relationship in ("scatter", "bump"):
        return plot(rows, relationship)
    raise ValueError(relationship)


def story(x):
    h = x["history"]
    a, b = h[0], h[-1]
    phase = x["phase"].capitalize()
    years = [str(r["season"]) for r in h]
    diff = x["change"]
    direction = "rose" if diff > 0 else "fell"
    hook = (
        f"{phase} differential {direction} every season"
        if x["steady"]
        else f"{phase} differential moved from {a['Net']:+.2f} to {b['Net']:+.2f}"
    )
    if x["cross"] and not x["steady"]:
        hook = f"{phase} overs went from " + (
            "deficit to lead" if diff > 0 else "lead to deficit"
        )
    if phase == "Overall":
        hook = hook.replace("Overall overs", "The run rate gap")

    def make(title, unit, note, labels, vals, axis=False):
        c = {
            "title": title,
            "unit": unit,
            "detail": note,
            "labels": labels,
            "values": vals,
            "display": [f"{n:+.2f}" for n in vals],
            "focus": [max(range(len(vals)), key=lambda i: abs(vals[i]))],
            "chart": "diverging",
            "finding": x["phase"],
            "axis": axis,
        }
        c["layout"] = layout(c)
        return c

    note = f"In {years[-1]}, they ranked #{x['rank']} by net runs per over, {abs(x['gap']):.2f} {'above' if x['gap'] >= 0 else 'below'} the team average."
    if b["rank"]["Bat"] == 1 and b["Net"] < 0:
        note = f"In {years[-1]}, they scored fastest at {b['Bat']:.2f} per over but conceded {b['against']:.2f}."
    elif b["rank"]["Net"] == 1:
        note = f"They led the league in {years[-1]}, scoring {b['Bat']:.2f} and allowing {b['against']:.2f} runs per over."
    if phase == "Death":
        hook = hook.replace("Death differential", "The death-over gap")
    elif phase == "Powerplay":
        hook = hook.replace("Powerplay overs", "The powerplay")
    cards = [
        make(
            hook,
            "League matches · net runs per over",
            note,
            years,
            [r["Net"] for r in h],
        )
    ]
    bat, defence = x["bat"], x["defence"]
    title = (
        "Batting and defence moved opposite ways"
        if x["opposite"]
        else "Where the change came from"
    )
    note = f"They scored {abs(bat):.2f} {'more' if bat >= 0 else 'fewer'} and conceded {abs(defence):.2f} {'fewer' if defence >= 0 else 'more'} runs per over."
    if abs(abs(bat) - abs(defence)) > 0.005 and not x["opposite"]:
        title = (
            "Batting made the larger difference"
            if abs(bat) > abs(defence)
            else "Runs conceded changed more"
        )
    if max(bat, defence) < 0:
        title = "Scoring fell and opponents scored more"
    if bat > 0 > defence and diff < 0:
        title = "Higher scoring couldn’t offset the runs conceded"
    if abs(bat - defence) < 0.5 and min(bat, defence) > 0:
        title = "Batting and defence shared the gains"
    cards.append(
        make(
            title,
            f"{years[0]} to {years[-1]} · change in net runs per over",
            note,
            ["Batting", "Defence"],
            [bat, defence],
            True,
        )
    )
    if cards[0]["layout"] == "signed":
        cards[0]["labels"] = [
            year + (" · title" if row.get("title") else "")
            for year, row in zip(years, h)
        ]
    return cards


def frame(theme, competition, period, topic, cards, i):
    from .story_layout import CSS as styles
    from .story_layout import DARK, STYLE

    c = cards[i]
    source = f"{competition} · {period}"
    if c["layout"] in ("units", "venue"):
        source = c.get("registry_label", source)
    if c["layout"] == "league":
        from .phase_stories import grid

        content = grid(c)
    else:
        content = visual(c)
    page = theme.frame(
        f"{i + 1:02} / {len(cards):02}",
        topic,
        c["title"],
        content,
        c["detail"],
        source,
    )
    return page.replace(
        "</style>",
        "</style>"
        + STYLE
        + styles
        + (DARK if c.get("variant") == "charcoal" or c["layout"] == "signed" else ""),
        1,
    )
