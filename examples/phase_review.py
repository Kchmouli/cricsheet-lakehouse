"""Read-only research drill-down for phase stories."""

from html import escape


def detail(data):
    parts = ["<details><summary>Ranked stories and player evidence</summary><ol>"]
    if data.get("alternatives"):
        parts.insert(
            0,
            "<h3>Other stories</h3><ol>"
            + "".join(
                f"<li>{escape(a['headline'])} · {escape(', '.join(a['phases']))} · {escape(a.get('angle', a['kind']))}</li>"
                for a in data["alternatives"]
            )
            + "</ol>",
        )
    parts.insert(
        1,
        '<div class="grid">'
        + "".join(
            f'<a href="{a["proof"]}"><img src="{a["proof"]}" alt="{escape(a["headline"])}"></a>'
            for a in data.get("alternatives", [])
            if a.get("proof")
        )
        + "</div>",
    )
    for idea in data["choices"]:
        parts.append(
            f"<li>{escape(idea['kind'].replace('_', ' '))} · {escape(', '.join(idea['phases']))} · priority {idea['priority']:.2f}</li>"
        )
    parts.append(
        "</ol><p>First and last refer to appearances in this phase only. Absence cannot establish squad membership or selection intent. An asterisk marks fewer than three games or 30 balls. Rates are descriptive.</p>"
    )

    def show(val):
        return "—" if val is None else f"{val:.1f}"

    for key, e in data["evidence"].items():
        for role, players in e["players"].items():
            parts.append(
                f'<details><summary>{escape(key.title())} · {"Batting" if role == "bat" else "Bowling"}</summary><div class="scroll"><table><tr><th>Player</th><th>Season</th><th>Games</th><th>Runs</th><th>Balls</th><th>{"Outs" if role == "bat" else "Wickets"}</th><th>Per six</th><th>Team per six</th><th>Share</th><th>Boundary %</th><th>Dot %</th><th>Position</th></tr>'
            )
            for player in players:
                for period, i in [("first", 0), ("last", -1)]:
                    p = player[period]
                    if p:
                        parts.append(
                            f"<tr><th>{escape(p['name'])}{'*' if not p['eligible'] else ''}</th><td>{e['history'][i]['season']}</td><td>{len(p['matches'])}</td><td>{p['runs']}</td><td>{p['balls']}</td><td>{p['wickets']}</td><td>{show(p['rate'])}</td><td>{show(p['team_rate'])}</td><td>{show(100 * p['share'] if p['share'] is not None else None)}%</td><td>{show(p['boundary_pct'])}</td><td>{show(p['dot_pct'])}</td><td>{show(p['position'])}</td></tr>"
                        )
                        for scope, v in p["comparisons"].items():
                            if not v:
                                continue
                            rest = v["rest"]
                            name = (
                                "Full season"
                                if scope == "season"
                                else "Matched appearances"
                            )
                            metric = v["metric"]
                            share = "runs" if role == "bat" else "wickets"
                            fraction = v["share"][share]
                            pct = f"{fraction:.1%}" if fraction is not None else "—"
                            warning = v["warning"] or (
                                "" if v["eligible"] else "Small sample"
                            )
                            parts.append(
                                f'<tr><td colspan="12">{name} · {len(v["matches"])} games · {metric} {show(v["player"]["rate"])} vs teammates {show(rest["rate"])} ({rest["runs"]} runs, {rest["balls"]} balls) · difference {show(v["differences"]["rate"])} · share of {share} {pct} · teammates’ boundaries {show(rest["boundary_pct"])}%, dots {show(rest["dot_pct"])}% {warning}</td></tr>'
                            )
                if "effectiveness" in player:
                    parts.append(
                        f'<tr><td colspan="12">Change in weighted runs per six · opportunity {player["opportunity"]:+.2f} · rate {player["effectiveness"]:+.2f}</td></tr>'
                    )
            parts.append("</table></div></details>")
    return "".join(parts) + "</details>"
