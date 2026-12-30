"""Find literals matching catalog identities in automatic research and ranking."""

import argparse
import ast
import json
import re
from contextlib import closing
from pathlib import Path

from examples.benchmark_plan import DEFAULT, database
from examples.independent_benchmark import PACKAGE, package_digest

MODULES = (
    "insight_rank",
    "editorial_rank",
    "insight_store",
    "record_research",
    "critical_insights",
    "flagship_insights",
    "storycraft",
    "story_links",
    "situations",
    "win_model",
    "descriptive_analytics",
    "eligibility",
    "fixtures",
)


def inspect_literals(source, groups):
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, (str, int)):
            continue
        value = str(node.value).strip()
        for label, values in groups.items():
            if value.casefold() in values:
                yield (node.lineno, label, value)
        for key in re.findall(r"\b(?:\d{6,7}|20\d\d-\d\d-\d\d)\b", value):
            if "-" in key or key in groups["match_id"]:
                yield (node.lineno, "date or match", key)


def audit(out):
    lock = json.loads((out / "locked.json").read_text())
    if package_digest() != lock["current"]:
        raise ValueError("Changed application code")
    with closing(database(out / "inputs" / "analytics.sqlite")) as db:
        groups = {
            field: {
                s.casefold()
                for (s,) in db.execute(f"SELECT DISTINCT {field} FROM {table}")
                if s
            }
            for field, table in (
                ("player", "figures"),
                ("player_id", "figures"),
                ("competition", "matches"),
                ("match_id", "matches"),
                ("team1", "matches"),
                ("team2", "matches"),
            )
        }
        groups["team"] = groups.pop("team1") | groups.pop("team2")
    result = {}
    for name in MODULES:
        text = (PACKAGE / (name + ".py")).read_text(encoding="utf8")
        result[name] = sorted(set(inspect_literals(text, groups)))
        print(name, len(result[name]))
    (out / "literals.json").write_text(json.dumps(result, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    audit(parser.parse_args().out)
