"""Create a short, score-blind follow-up from an audited benchmark and a prior export.

No holdout, owner ledger, feedback store or publication data is read or written.
Ratings identify previously seen evidence. Their values do not train the ranker.
"""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from cricsheet_lakehouse.editorial_rank import story_family
from examples.benchmark_plan import DEFAULT
from examples.benchmark_plan import digest as file_digest
from examples.blind_review import RATINGS, digest, present, project, write_deck


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_study(base):
    folder = base / "benchmark"
    trial = read_json(base / "locked.json")["plan"] + "benchmark"
    line = next(
        line
        for line in (folder / "review.html").read_text(encoding="utf8").splitlines()
        if line.startswith("const {deck,choices,study}=")
    )
    data = json.loads(line.partition("=")[2].removesuffix(";"))
    deck = data["deck"]
    key = read_json(folder / "key.json")
    if (
        data["study"] != digest([trial, deck])
        or set(key) != {c["id"] for c in deck}
        or len(deck) != len(key)
        or tuple(data["choices"]) != RATINGS
    ):
        raise ValueError("Review, choices and mapping must belong to the same study")
    return data, key


def prior_answers(study, export):
    if export.get("study") != study["study"] or not isinstance(
        export.get("answers"), dict
    ):
        raise ValueError("This export belongs to a different review")
    ids = {c["id"] for c in study["deck"]}
    seen = {}
    for token, response in export["answers"].items():
        if (
            token not in ids
            or not isinstance(response, dict)
            or response.get("rating") not in (*RATINGS, "")
            or not isinstance(response.get("note", ""), str)
        ):
            raise ValueError("Invalid card or rating")
        if response["rating"]:
            seen[token] = response["rating"]
    if not seen:
        raise ValueError("No rated stories in this export")
    return seen


def fingerprints(card):
    # A repeated date or a change of wording cannot give the same source a new identity.
    if not card.get("games"):
        raise ValueError("Missing evidence")
    return {
        ("games", tuple(sorted(set(card["games"])))),
        ("headline", " ".join(card["title"].casefold().split())),
    }


def sample(candidates, previous):
    """Prefer one fixture link and one archive story per family. Interleave families."""
    seen = set()
    for c in previous:
        seen.update(fingerprints(c))
    candidates = sorted(
        candidates, key=lambda x: (x[1]["relationship"] == "Archive", x[1]["id"])
    )
    by_family = defaultdict(list)
    reasons = Counter()
    for family, c, ref in candidates:
        ids = fingerprints(c)
        if ids & seen:
            reasons["already seen or duplicate"] += 1
            continue
        group = by_family[family]
        linked = c["relationship"] != "Archive"
        if any((other["relationship"] != "Archive") == linked for other, _ in group):
            reasons["same story type and context"] += 1
            continue
        group.append((c, ref))
        seen.update(ids)
    result = []
    mapping = {}
    last = None
    for index in range(2):
        families = sorted(
            (k for k in by_family if len(by_family[k]) > index),
            key=lambda k: (k == last, by_family[k][index][0]["id"]),
        )
        for family in families:
            c, ref = by_family[family][index]
            result.append(c)
            mapping[c["id"]] = [ref]
            last = family
    return result, mapping, reasons


def create(original, replay, ratings, out, root):
    old, old_key = read_study(original)
    answers = prior_answers(old, read_json(ratings))
    lock = read_json(replay / "locked.json")
    metrics = read_json(replay / "benchmark" / "metrics.json")
    if (
        read_json(original / "locked.json")["plan"] != lock["plan"]
        or metrics["lock"] != lock
        or file_digest(replay / "plan.json") != lock["plan"]
    ):
        raise ValueError(
            "The follow-up requires the same fixture plan and verified replay"
        )
    current = metrics["current"]
    if (
        current["pool_issues"]
        or current["pick_issues"]
        or current["core_verified"] != current["slots"]
    ):
        raise ValueError("Resolve the benchmark checks before creating a review")
    previous = [c for c in old["deck"] if c["id"] in answers]
    plan = read_json(replay / "plan.json")
    if (
        file_digest(replay / "inputs" / "analytics.sqlite")
        != plan["inputs"]["analytics.sqlite"]
    ):
        raise ValueError("The frozen catalog has changed")
    reports = []
    for f in plan["fixtures"]:
        if f["split"] != "benchmark":
            continue
        day = date.fromisoformat(f["date"]).isoformat()
        record = read_json(replay / "benchmark" / "current" / (day + ".json"))
        if (
            record["lock"] != lock
            or record["fixture"] != f
            or record["arm"] != "current"
        ):
            raise ValueError("Unexpected report")
        reports.append(record)
    present(reports, root, replay)

    def entry(ref):
        arm, dt, slot = ref
        if arm not in ("current", "baseline") or not isinstance(slot, int) or slot < 1:
            raise ValueError("Invalid source reference")
        day = date.fromisoformat(dt).isoformat()
        record = read_json(original / "benchmark" / arm / (day + ".json"))
        return record["picks"][slot - 1], record["fixture"]

    trial = lock["plan"] + "benchmark"
    candidates = []
    for record in reports:
        f = record["fixture"]
        for slot, item in enumerate(record["picks"], 1):
            view = project(item, f)
            c = {"id": digest([trial, view])[:20], **view}
            ref = ("current", f["date"], slot)
            candidates.append((story_family(item["topic"]), c, ref))
    if len(candidates) != current["slots"]:
        raise ValueError("Missing shortlisted cards")
    deck, mapping, reasons = sample(candidates, previous)
    out.mkdir(parents=True, exist_ok=True)
    write_deck(out, deck, mapping, trial + "-followup")
    # A separate read-only comparison. Never transfer an old judgment onto changed copy.
    changes = []
    for card in previous:
        if answers[card["id"]] != "Misleading":
            continue
        item, fixture = entry(old_key[card["id"]][0])
        if tuple(sorted(card["games"])) != tuple(
            sorted(project(item, fixture)["games"])
        ):
            raise ValueError("Reviewed match references have changed")
        changes.append(dict(fixture=fixture, picks=[item]))
    if changes:
        present(changes, root, replay)
        lines = [
            "# Cricket evidence for the flagged cards",
            "",
            "These revised previews are separate from the rating exercise. The original reviews remain unchanged.",
            "",
        ]
        for record in changes:
            c = project(record["picks"][0], record["fixture"])
            lines.extend(
                [
                    f"## {c['title']}",
                    "",
                    f"{c['fixture']} · {c['evidence']}",
                    "",
                    c["text"],
                    "",
                    "Source matches " + ", ".join(c["games"]),
                    "",
                ]
            )
        (out / "revisions.md").write_text("\n".join(lines), encoding="utf8")
    print(
        f"{len(answers)} rated previously, {len(candidates)} current slots, {len(deck)} fresh cards"
    )
    print(dict(reasons), dict(Counter(c["relationship"] for c in deck)))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--original", type=Path, default=DEFAULT)
    p.add_argument("--replay", type=Path, default=Path("data/editorial-diversity"))
    p.add_argument("--ratings", type=Path, required=True)
    p.add_argument("--out", type=Path, default=Path("data/editorial-followup"))
    p.add_argument("--root", type=Path, default=Path("data"))
    a = p.parse_args()
    create(a.original, a.replay, a.ratings, a.out, a.root)
