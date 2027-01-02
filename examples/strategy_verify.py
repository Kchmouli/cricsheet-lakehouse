"""Independent benchmark checks using archive-derived innings and phase rows."""

from math import isclose
from statistics import mean

from cricsheet_lakehouse.league_strategy import PHASES, group
from cricsheet_lakehouse.wpl_research import TEAM_SHORT


def verify(rows, decks, registry):
    checks = {}

    def check(key, actual, expected):
        if len(actual) != len(expected) or any(
            not isclose(x, y, abs_tol=1e-8) for x, y in zip(actual, expected)
        ):
            raise ValueError((key, actual, expected))
        checks[key] = actual

    def sums(g, k="runs"):
        return sum(r.get(k, 0) for r in g)

    def rate(g):
        return 6 * sums(g) / sums(g, "legal_balls")

    def rates(g, teams, phase):
        return [
            rate([r for r in g if r["phase"] == phase and r[key] in teams])
            for key in ("team", "opp")
        ]

    def net(g, teams, phase):
        x, y = rates(g, teams, phase)
        return x - y

    years = list(group(rows, "season").values())
    league = [[r for r in g if r["league"]] for g in years]
    winners = []
    seeds = []
    missed = []
    for g, h in zip(years, league):
        final = next(r for r in g if r["stage"] == "Final" and r["won"])
        winners.append(final["team"])
        teams = {r["team"] for r in h}
        missed.append(teams - {r["team"] for r in g if not r["league"]})

        def standing(t, h=h):
            def rr(k):
                balls = 0
                side = [r for r in h if r[k] == t]
                for innings in group(side, "mid").values():
                    exhausted = sums(innings, "wickets") == 10 or (
                        not innings[0]["first"]
                        and not innings[0]["won"]
                        and sums(innings)
                        < sums(
                            [
                                r
                                for r in h
                                if r["mid"] == innings[0]["mid"] and r["first"]
                            ]
                        )
                    )
                    balls += 120 if exhausted else sums(innings, "legal_balls")
                return 6 * sums(side) / balls

            return sum(
                r["won"] for r in h if r["team"] == t and r["phase"] == "powerplay"
            ), rr("team") - rr("opp")

        seeds.append(sorted(teams, key=standing, reverse=True).index(final["team"]) + 1)
    alias = {v: k for k, v in TEAM_SHORT.items()}
    for d in decks:
        team = d["topic"]
        facts = {f["metric"]: f for f in d["findings"]}
        for k, f in facts.items():
            p = k.lower()
            labels = f["comparison_group"]
            if k == "Titles":
                a = [winners.count(alias[x]) for x in labels]
            elif k == "Final defeats":
                a = [
                    sum(
                        r["stage"] == "Final"
                        and not r["won"]
                        and r["team"] == alias[f["subject"]]
                        and r["phase"] == "powerplay"
                        for r in rows
                    )
                ]
            elif k == "League finish":
                a = seeds
            elif k == "First innings":
                a = [
                    sums([r for r in g if r["first"]]) / len(group(g, "mid"))
                    for g in years
                ]
            elif k.startswith("Overs "):
                a = [rate([r for r in g if r["phase"] == "death"]) for g in years]
            elif k == "Dot balls":
                a = [100 * sums(g, "dots") / sums(g, "legal_balls") for g in years]
            elif k in ("Phase contributions", "Boundary contributions"):

                def contributions(g, k=k):
                    if k.startswith("Phase"):
                        return [
                            6
                            * sums([r for r in g if r["phase"] == phase])
                            / sums(g, "legal_balls")
                            for phase in PHASES
                        ]
                    b = 6 * sums(g, "boundary_runs") / sums(g, "legal_balls")
                    return [b, rate(g) - b]

                a = [
                    b - x
                    for x, b in zip(contributions(years[0]), contributions(years[-1]))
                ]
            elif k == "Archive":
                a = [
                    len({r["mid"] for r in rows if r["venue"].startswith(x)})
                    for x in labels
                ]
            elif k == "Chases":
                games = group(
                    [r for r in rows if r["venue"].startswith(f["subject"])], "mid"
                )
                gaps = [
                    sums([r for r in g if not r["first"]])
                    - sums([r for r in g if r["first"]])
                    for g in games.values()
                ]
                a = [sum(x > 0 for x in gaps), sum(x < 0 for x in gaps), gaps.count(0)]
            elif k == "Finals":
                finals = [
                    r
                    for r in rows
                    if r["team"] == team
                    and r["stage"] == "Final"
                    and r["phase"] == "powerplay"
                ]
                a = [len(finals), sum(r["won"] for r in finals)]
            elif k == "Squad":
                a = [
                    sum(
                        (x["status"] == "retained") == (state == "retained")
                        for x in registry["squads"][team]
                    )
                    for state in ("addition", "retained")
                ]
            elif k in ("Top scorer", "Top two"):
                n = 1 if k == "Top scorer" else 2
                a = [
                    mean(
                        100 * sum(g[0]["scores"][:n]) / sums(g)
                        for g in group(
                            [r for r in h if r["team"] == team], "mid"
                        ).values()
                    )
                    for h in league
                ]
            elif k == "League wins":
                a = [
                    100
                    * mean(
                        r["won"]
                        for r in g
                        if r["team"] == team and r["phase"] == "powerplay"
                    )
                    for g in league
                ]
            elif k == "Head to head":
                a = [
                    sum(
                        r["won"]
                        for r in rows
                        if r["team"] == alias[t]
                        and TEAM_SHORT[r["opp"]] in labels
                        and r["phase"] == "powerplay"
                    )
                    for t in labels
                ]
            elif p in PHASES:
                if team in TEAM_SHORT:
                    a = [net(g, [team], p) for g in league]
                elif "League finish" in facts:
                    a = []
                    for sets in ([[t] for t in winners], missed):
                        sides = list(zip(league, sets))
                        a.append(
                            rate(
                                [
                                    r
                                    for g, ts in sides
                                    for r in g
                                    if r["team"] in ts and r["phase"] == p
                                ]
                            )
                            - rate(
                                [
                                    r
                                    for g, ts in sides
                                    for r in g
                                    if r["opp"] in ts and r["phase"] == p
                                ]
                            )
                        )
                else:
                    a = [net(rows, [alias[t]], p) for t in labels]
            else:
                raise ValueError(("Unverified finding", k))
            check(f["id"], a, f["values"])
        for c in d["slides"]:
            if c["labels"] == ["Batting", "Defence"]:
                p = c["finding"].split("/")[-1].lower()
                if team in TEAM_SHORT:
                    x, y = [rates(g, [team], p) for g in (league[0], league[-1])]
                else:
                    x, y = sorted(
                        [
                            rates(rows, [alias[t]], p)
                            for t in facts[p.title()]["comparison_group"]
                        ],
                        key=lambda pair: pair[0] - pair[1],
                    )
                check(c["finding"] + "/parts", [y[0] - x[0], x[1] - y[1]], c["values"])
            if c["labels"] == ["Title seasons", "Other seasons"]:
                p = c["finding"].split("/")[-1].lower()
                check(
                    c["finding"] + "/split",
                    [
                        mean(
                            net(g, [team], p)
                            for g, t in zip(league, winners)
                            if (team == t) == won
                        )
                        for won in (True, False)
                    ],
                    c["values"],
                )
            if c["layout"] == "results":
                scores = [
                    f"{sums([r for r in g if r['stage'] == 'Final' and r['team'] == team])}–{sums([r for r in g if r['stage'] == 'Final' and r['opp'] == team])}"
                    for g in years
                    if any(r["stage"] == "Final" and r["team"] == team for r in g)
                ]
                if scores != c["display"]:
                    raise ValueError(scores)
                checks[team + "/scores"] = scores
    return checks
