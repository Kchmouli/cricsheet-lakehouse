"""Read-only source profiling. Counts are per match except event totals."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from time import monotonic
from zipfile import ZipFile


def profile(run):
    start = monotonic()
    dist = defaultdict(Counter)
    totals = Counter()
    examples = defaultdict(list)
    flags = Counter()
    players, venues = set(), set()
    dates = []
    with ZipFile(run if run.is_file() else run / "source.zip") as archive:
        for name in archive.namelist():
            if not name.endswith(".json"):
                continue
            doc = json.loads(archive.read(name))
            info, meta = doc["info"], doc["meta"]
            innings = doc.get("innings", [])
            registry = info.get("registry", {})
            players.update(registry.get("people", {}).values())
            venues.update(registry.get("venues", {}).values())
            day = info["dates"][0]
            dates.append(day)
            totals["matches"] += 1
            for field, value in {
                "version": meta["data_version"], "revision": meta["revision"],
                "year": day[:4], "competition": info.get("event", {}).get("name", "(none)"),
                "format": info.get("match_type"), "gender": info.get("gender"),
                "balls_per_over": info.get("balls_per_over"), "innings": len(innings),
            }.items():
                dist[field][str(value)] += 1
            dist["info_fields"].update(info.keys())
            issues = set()
            for key in ("people", "venues"):
                if not registry.get(key):
                    issues.add("missing_" + key + "_registry")
            if len(info["dates"]) > 1:
                issues.add("multi_day")
            if info.get("balls_per_over") == 5:
                issues.add("five_ball_over")
            if info.get("outcome", {}).get("method") in ("D/L", "DLS"):
                issues.add("dl_method")
            if not innings:
                issues.add("no_innings")
            for missing in info.get("missing", []):
                for key in ([missing] if isinstance(missing, str) else missing.keys()):
                    issues.add("source_missing_" + key)
            for inn in innings:
                for key in ("super_over", "forfeited", "miscounted_overs", "penalty_runs"):
                    if inn.get(key):
                        issues.add(key)
                if inn.get("target", {}).get("overs", 999) < info.get("overs", 0):
                    issues.add("reduced_target_overs")
                faced = set()
                for over in inn.get("overs", []):
                    for ball in over["deliveries"]:
                        totals["deliveries"] += 1
                        runs = ball["runs"]
                        totals["delivery_runs"] += runs["total"]
                        if runs["total"] != runs["batter"] + runs["extras"]:
                            issues.add("run_mismatch")
                        if runs.get("non_boundary") and runs["batter"] in (4, 6):
                            issues.add("non_boundary_" + str(runs["batter"]))
                        if "wides" not in ball.get("extras", {}):
                            faced.add(ball["batter"])
                        for key in ("replacements", "review"):
                            if key in ball:
                                issues.add(key)
                        wickets = ball.get("wickets", [])
                        totals["wicket_entries"] += len(wickets)
                        if len(wickets) > 1:
                            issues.add("multiple_wickets")
                        for wicket in wickets:
                            kind = wicket["kind"]
                            if kind == "retired hurt":
                                issues.add("retired_hurt")
                            elif kind != "retired not out" and wicket["player_out"] not in faced:
                                issues.add("out_before_facing")
            for issue in issues:
                flags[issue] += 1
                if len(examples[issue]) < 5:
                    examples[issue].append(name[:-5])
    return dict(totals=totals, distributions=dist, flags=flags, examples=examples,
                first_start=min(dates, default=None), last_start=max(dates, default=None),
                registered_people=len(players), registered_venues=len(venues),
                seconds=round(monotonic()-start, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(profile(args.run), indent=2, sort_keys=True))

