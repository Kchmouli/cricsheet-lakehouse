"""Incremental IPL Gold. Publish immutable match facts, aggregate on read."""

import argparse
import uuid
from pathlib import Path

from . import bowling, fielding, gold, matchups, nrr, teams
from .incremental import current, delta, publish, read_table
from .phase_matchups import attach

FACTS = (
    "results",
    "batting",
    "bowling",
    "fielding",
    "matchups",
    "credits",
    "phase_batting",
    "phase_bowling",
)
KEY = ["match_id", "innings_number"]


def plan(previous, source, state):
    if not previous:
        return None
    n = previous["version"]
    if (
        previous["source"] != str(source.resolve())
        or n > state["version"]
        or previous["base"] != state["base"]
        or previous["history"] != state["batches"][:n]
    ):
        raise ValueError("Silver history changed. Use a fresh Gold root.")
    return sorted({mid for b in state["batches"][n:] for mid in b["ids"]})


def read(spark, snapshot, name):
    if name not in FACTS:
        raise KeyError(name)
    frame = None
    for batch in snapshot["layers"]:
        update = delta(spark, Path(batch["path"]) / name)
        if frame is None:
            frame = update
        else:
            frame = frame.where(~frame.match_id.isin(batch["ids"])).unionByName(update)
    return frame


def context(slots, matches):
    return (
        slots.where("not is_super_over")
        .join(matches, "match_id")
        .selectExpr(
            *KEY,
            "year",
            "venue_id",
            "batting_team as batting",
            "if(team_1=batting_team,team_2,team_1) as bowling",
        )
        .replace(teams.ALIASES, subset=["batting", "bowling"])
    )


def enrich(frame, ctx, batting):
    team, other = ("batting", "bowling") if batting else ("bowling", "batting")
    return (
        frame.join(ctx, KEY, "left")
        .selectExpr(
            "*",
            f"{team} as team",
            f"{other} as opponent",
            "if(innings_number=1,'first','chase') as innings_role",
        )
        .drop("batting", "bowling")
    )


def build_layer(spark, state, changed, dest):
    from pyspark import StorageLevel
    from pyspark.sql import functions as F

    matches = read_table(spark, state, "dim_match").where(
        "event_name='Indian Premier League' and match_id!='1473495'"
    )
    if changed is not None:
        matches = matches.where(matches.match_id.isin(changed))
    matches = matches.withColumn("year", F.year("start_date")).cache()
    cached = [matches]
    counts = {}

    def source(name):
        return read_table(spark, state, name).join(
            F.broadcast(matches.select("match_id")), "match_id", "left_semi"
        )

    def save(name, frame, invalid):
        uri = (dest / name).as_uri()
        frame.write.format("delta").save(uri)
        stored = delta(spark, dest / name)
        count, bad = stored.selectExpr("count(*)", f"count_if({invalid})").first()
        if bad:
            raise ValueError(f"{name}: {bad} invalid rows")
        counts[name] = count
        return stored

    try:
        raw = source("raw_matches").selectExpr(
            "match_id",
            "get_json_object(raw_json,'$.info.event.stage') as stage",
            "cast(get_json_object(raw_json,'$.info.event.match_number') as int) as num",
        )
        results = save(
            "results",
            teams.sides(matches.join(raw, "match_id", "left")),
            "outcome is null or team=opponent or (stage is null and num is null)",
        )
        if counts["results"] != 2 * matches.count():
            raise ValueError("Incomplete team results")
        slots = source("dim_innings")
        ctx = F.broadcast(context(slots, matches))
        wickets = source("wicket").cache()
        cached.append(wickets)
        balls = attach(source("deliveries"), F.broadcast(source("ball_phase"))).persist(
            StorageLevel.DISK_ONLY
        )
        cached.append(balls)
        n, unique, bad = balls.selectExpr(
            "count(*)",
            "count(distinct match_id,innings_number,over_position,ball_seq)",
            "count_if(over_phase is null or batter_id is null or bowler_id is null)",
        ).first()
        expected = (
            slots.where("not is_super_over")
            .selectExpr("coalesce(sum(delivery_entries),0)")
            .first()[0]
        )
        if n != unique or n != expected or bad:
            raise ValueError("Incomplete delivery coverage")
        for name, module in [("batting", gold), ("bowling", bowling)]:
            save(
                name,
                enrich(module.innings(balls, wickets), ctx, name == "batting"),
                "person_id is null or team is null or opponent is null",
            )
        save(
            "fielding",
            enrich(
                fielding.contributions(wickets, source("wicket_fielder")), ctx, False
            ),
            "team is null",
        )
        pairs = matchups.innings(
            balls.join(F.broadcast(matches.select("match_id", "year")), "match_id"),
            ["over_phase"],
        )
        save(
            "matchups",
            enrich(pairs.drop("year"), ctx, True),
            "dismissals>1 or team is null",
        )
        save(
            "phase_batting",
            balls.groupBy(*KEY, "over_phase", "batter_id").agg(
                F.sum("runs_batter").alias("runs"),
                F.expr("count_if(is_ball_faced) as balls"),
            ),
            "batter_id is null",
        )
        save(
            "phase_bowling",
            balls.groupBy(*KEY, "over_phase", "bowler_id").agg(
                F.expr("count_if(is_legal_ball) as legal_balls"),
                F.expr("""sum(runs_batter+coalesce(extras['wides'],0)
                       +coalesce(extras['noballs'],0)) as conceded"""),
            ),
            "bowler_id is null",
        )
        save(
            "credits",
            nrr.credits(results, slots, balls, wickets, matches),
            "credited_runs is null or credited_balls is null or credited_balls<=0 or method not in ('D/L','DLS')",
        )
        return counts
    finally:
        for frame in cached:
            frame.unpersist()


def update(spark, source, root):
    if source.resolve() == root.resolve():
        raise ValueError("Use separate Silver and Gold roots")
    state = current(source)
    previous = current(root) if any(root.glob("commit-*.json")) else None
    changed = plan(previous, source, state)
    if previous and previous["version"] == state["version"]:
        return previous
    layers = list(previous["layers"]) if previous else []
    if changed is None or changed:
        dest = (root / "layers" / uuid.uuid4().hex).resolve()
        counts = build_layer(spark, state, changed, dest)
        layers.append({"path": str(dest), "ids": changed, "counts": counts})
    snapshot = {
        "source": str(source.resolve()),
        "version": state["version"],
        "history": state["batches"],
        "base": state["base"],
        "layers": layers,
    }
    publish(root, snapshot)
    return snapshot


def players(spark, snapshot, discipline, by=()):
    """Group by person and optional context. Bowling/fielding roles describe the opponent."""
    allowed = {"team", "opponent", "venue_id", "innings_role", "year"}
    if not set(by) <= allowed:
        raise ValueError("Unsupported player breakdown")
    module = {"batting": gold, "bowling": bowling, "fielding": fielding}[discipline]
    return module.totals(read(spark, snapshot, discipline), ["person_id", *by])


def pairs(spark, snapshot, by=()):
    from pyspark.sql import functions as F

    if not set(by) <= {
        "over_phase",
        "team",
        "opponent",
        "year",
        "venue_id",
        "innings_role",
    }:
        raise ValueError("Unsupported matchup breakdown")
    keys = [*matchups.PAIR, *by]
    grouped = (
        read(spark, snapshot, "matchups")
        .groupBy(*KEY, *keys)
        .agg(*[F.sum(k).alias(k) for k in matchups.METRICS])
    )
    return matchups.totals(grouped, keys)


def standings(spark, snapshot):
    _, points = teams.league(spark, read(spark, snapshot, "results"))
    return nrr.standings(read(spark, snapshot, "credits"), points)


if __name__ == "__main__":
    from .spark import session

    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("data/incremental"))
    parser.add_argument("--root", type=Path, default=Path("data/gold/live"))
    args = parser.parse_args()
    spark = session()
    try:
        snapshot = update(spark, args.source, args.root)
        print(snapshot["version"], snapshot["layers"][-1])
    finally:
        spark.stop()
