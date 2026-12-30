"""Generate objective audit results and a separate blind review. No owner data is read."""

import argparse
import gzip
import json
import math
import statistics
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

from cricsheet_lakehouse.editorial_rank import MODELS, narrative
from examples.benchmark_plan import DEFAULT, digest
from examples.blind_review import build, present
from examples.check_recommendations import Audit, check_scope
from examples.independent_benchmark import complete

AXES = ("surprise", "significance", "storytelling", "relevance", "simplicity")


def distribution(values):
    seq = sorted(values)
    if not seq:
        return {}
    return dict(
        n=len(seq),
        min=seq[0],
        median=round(statistics.median(seq), 2),
        mean=round(statistics.mean(seq), 2),
        p95=seq[math.ceil(0.95 * len(seq)) - 1],
        max=seq[-1],
    )


def concentration(values):
    counts = Counter(v for v in values if v)
    count = counts.total()
    return dict(
        covered=count,
        unique=len(counts),
        top=counts.most_common(5),
        hhi=round(sum((v / count) ** 2 for v in counts.values()), 4),
    )


def player(c):
    return c.get("player_id") or (c.get("calculation") or {}).get("player_id")


def group(c):
    return (
        "match"
        if c["kind"] in ("match", "critical", "archive", "discovery")
        else c["kind"]
    )


def identity(c):
    return (c["kind"], c["subject"], c["topic"], c["rank"], c["score"], c["date"])


def maxima(c, weights):
    axes = [
        axis for axis in AXES if weights[axis] and c["points"][axis] == weights[axis]
    ]
    if len(axes) == len(AXES):
        axes.append("all_five")
    if c["score"] == 100:
        axes.append("full_score")
    if c["score"] >= 95:
        axes.append("95_plus")
    return axes


def report_arm(folder, reports, audit):
    findings = []
    cards = []
    pool_scores = Counter()
    pool_issues = Counter()
    pool_caps = Counter()
    selected_caps = Counter()
    rejected = Counter()
    holds = Counter()
    routes = {}
    pool_topics = Counter()
    pool_advanced = 0
    per_day = []
    audit.pools.baseline = reports[0]["arm"] == "baseline"
    audit.pools.observations.cache_clear()
    for r in reports:
        day = r["fixture"]["date"]
        weights = r["ranking_policy"]["weights"]
        count = 0
        identities = set()
        path = folder / (day + ".jsonl.gz")
        with gzip.open(path, "rt", encoding="utf8") as f:
            for line in f:
                c = json.loads(line)
                count += 1
                identities.add(identity(c))
                pool_scores[c["score"]] += 1
                pool_advanced += c["series"] == "Beyond the Scorecard"
                pool_issues.update(check_scope(c, day, audit.ends))
                pool_caps.update(maxima(c, weights))
                pool_topics[c["topic"]] += 1
        if (
            count != r["eligible"]
            or len(r["picks"]) > 5
            or r["candidates"] - count != sum(r["editorial_holds"].values())
        ):
            raise ValueError("Slot or pool mismatch")
        leads = r["picks"]
        for c in leads:
            result = audit.check(c, day)
            if identity(c) not in identities:
                result["issues"].append("absent from eligible pool")
            findings.append(result)
            selected_caps.update(maxima(c, weights))
        cards.extend(leads)
        rejected.update(r["rejected_by_topic"])
        holds.update(r["editorial_holds"])
        for route, stats in r.get("advanced_diagnostics", {}).get("routes", {}).items():
            routes.setdefault(route, Counter()).update(stats)
        per_day.append(
            {
                "date": day,
                "stratum": r["fixture"]["stratum"],
                "picks": len(leads),
                "eligible": count,
                "seconds": r["seconds"],
                "peak_mib": r["peak_mib"],
                "exact_fixture": sum(bool(c.get("matchup")) for c in leads),
                "fixture_team": sum(bool(c.get("fixture_link")) for c in leads),
                "female": sum(c.get("gender") == "female" for c in leads),
                "advanced_common": sum(c["topic"] in MODELS for c in leads),
                "advanced": sum(c["series"] == "Beyond the Scorecard" for c in leads),
                "repeated_narratives": len(leads) - len({narrative(c) for c in leads}),
                "repeated_subjects": len(leads)
                - len({(group(c), c["subject"]) for c in leads}),
            }
        )
    (folder / "checks.json").write_text(json.dumps(findings, indent=2), encoding="utf8")
    outcomes = [s for row in findings for s in row["issues"]]
    return dict(
        dates=len(per_day),
        slots=len(cards),
        full_days=sum(d["picks"] == 5 for d in per_day),
        native_errors=[r["fixture"]["date"] for r in reports if r.get("compatibility")],
        exact_fixture=sum(d["exact_fixture"] for d in per_day),
        fixture_team=sum(d["fixture_team"] for d in per_day),
        no_exact_fixture=sum(d["exact_fixture"] == 0 for d in per_day),
        eligible=pool_scores.total(),
        offered=sum(r["candidates"] for r in reports),
        selected_scores=distribution([c["score"] for c in cards]),
        selection_scores=distribution([c["selection_score"] for c in cards]),
        above_100=sum(c["selection_score"] > 100 for c in cards),
        pool_scores=distribution(list(pool_scores.elements())),
        pool_histogram=pool_scores,
        selected_maxima=selected_caps,
        pool_maxima=pool_caps,
        all_five_topics=Counter(
            c["topic"] for c in cards if "all_five" in maxima(c, weights)
        ),
        pool_issues=pool_issues,
        pick_issues=Counter(outcomes),
        core_verified=sum(x["core"] is True for x in findings),
        core_uncovered=Counter(x["topic"] for x in findings if x["core"] is None),
        complete_evidence=sum(
            x["sources"] > 0
            and not (
                {"missing evidence", "unknown cited game", "cutoff"} & set(x["issues"])
            )
            for x in findings
        ),
        claims=Counter(x["claim"] for x in findings),
        record_flags=sum(x["record_flag"] for x in findings),
        rank_checks=sum(x["ranks"] for x in findings),
        comparison_checks=sum(x["limited_comparison"] for x in findings),
        rank_errors=sum(len(x["rank_errors"]) for x in findings),
        topics=Counter(c["topic"] for c in cards),
        eligible_topics=pool_topics,
        series=Counter(c["series"] for c in cards),
        narratives=Counter(narrative(c) for c in cards),
        gender=Counter(c.get("gender") for c in cards),
        formats=Counter(c.get("format") for c in cards),
        unique_subjects=len({(group(c), c["subject"]) for c in cards}),
        unique_headlines=len({c.get("headline") or c["summary"] for c in cards}),
        same_day_narrative_repeats=sum(d["repeated_narratives"] for d in per_day),
        same_day_subject_repeats=sum(d["repeated_subjects"] for d in per_day),
        players=concentration(player(c) for c in cards),
        competitions=concentration(c.get("competition") for c in cards),
        advanced_days=sum(d["advanced"] > 0 for d in per_day),
        advanced_common=sum(d["advanced_common"] for d in per_day),
        pool_advanced_common=sum(pool_topics[k] for k in MODELS),
        pool_advanced=pool_advanced,
        routes=routes,
        rejected_by_topic=rejected,
        holds=holds,
        seconds=distribution([r["seconds"] for r in reports]),
        peak_mib=distribution([r["peak_mib"] for r in reports]),
        per_day=per_day,
    )


def summarize(out, root, split):
    lock = json.loads((out / "locked.json").read_text())
    if digest(out / "plan.json") != lock["plan"]:
        raise ValueError("Changed fixture plan")
    plan = json.loads((out / "plan.json").read_text())
    for name, sha in plan["inputs"].items():
        if digest(out / "inputs" / name) != sha:
            raise ValueError("Changed replay database")
    for name, sha in plan["archives"].items():
        if digest(root / "landing" / name / "source.zip") != sha:
            raise ValueError("Changed raw archive")
    folder = out / split
    results = {}
    paired = {}
    with ExitStack() as stack:
        audit = Audit(out, root, stack)
        for arm in ("current", "baseline"):
            fixtures = [f for f in plan["fixtures"] if f["split"] == split]
            if not all(complete(out, f, arm, lock) for f in fixtures):
                raise ValueError(f"Unfinished {split} run")
            reports = [
                json.loads((folder / arm / (f["date"] + ".json")).read_text())
                for f in fixtures
            ]
            paired[arm] = reports
            results[arm] = report_arm(folder / arm, reports, audit)
            summary = results[arm]
            print(
                split,
                arm,
                summary["slots"],
                summary["pick_issues"],
                summary["pool_issues"],
                summary["core_uncovered"],
                flush=True,
            )

    def ids(row):
        return {(group(c), c["subject"]) for c in row["picks"]}

    results["shared_subject_slots"] = sum(
        len(ids(a) & ids(b)) for a, b in zip(*paired.values(), strict=True)
    )
    results["native_pairs"] = {}
    assisted = set(results["baseline"]["native_errors"])
    for arm in paired:
        days = [d for d in results[arm]["per_day"] if d["date"] not in assisted]
        results["native_pairs"][arm] = {
            k: sum(d[k] for d in days)
            for k in (
                "picks",
                "exact_fixture",
                "fixture_team",
                "advanced_common",
                "female",
                "repeated_narratives",
            )
        }
    reports = [r for runs in paired.values() for r in runs]
    # Pre-existing study tokens refer to the exact displays the reviewer saw.
    page = folder / "review.html"
    if not page.exists() or '"relationship":' in page.read_text(encoding="utf8"):
        present(reports, root, out)
    results["deck"] = build(folder, reports, lock["plan"] + split)
    results["lock"] = lock
    (folder / "metrics.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, default=DEFAULT)
    parser.add_argument(
        "--split", choices=["benchmark", "holdout"], default="benchmark"
    )
    args = parser.parse_args()
    report = summarize(args.out, args.root, args.split)
    if any(
        report[a]["pool_issues"]
        or report[a]["pick_issues"]
        or report[a]["core_uncovered"]
        for a in ("current", "baseline")
    ):
        raise SystemExit(1)
