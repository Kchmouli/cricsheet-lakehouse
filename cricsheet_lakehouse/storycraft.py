"""Editorial decisions for local research. No approval or publication authority."""

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

from .discover import review_key

# Caps total 75. The daily ranker adds fixture relevance and diversity.
WEIGHTS = {
    "duel": (13, 12, 11), "rivalry": (14, 13, 12), "rebuild": (11, 11, 12),
    "squeeze": (12, 11, 11), "counterattack": (12, 12, 12), "last_ball": (9, 12, 11),
    "release": (6, 6, 6), "rotation": (11, 8, 10), "era": (10, 10, 11),
    "dot_risk": (11, 9, 10), "rescue": (10, 12, 11), "breaker": (12, 11, 10),
    "contrast": (12, 10, 12), "bowler_profiles": (14, 11, 11),
}
MARKS = ("interesting", "explore", "obvious", "repetitive", "unclear", "irrelevant",
         "misleading", "incorrect", "clear")


def tell(f, variant=0):
    """Return headline, story, supporting context and the plain before-copy."""
    ref = f["ref"]
    team, rival = ref["team"], ref["opponent"]
    topic = f["topic"]
    player, bowler = f.get("player"), f.get("bowler")
    if variant:
        if topic == "rivalry":
            return (
                f"How did {bowler} compare with the rest of the attack?",
                f"{player} scored at {100*f['runs']/f['n']:.1f} per 100 balls against {bowler} "
                f"and {100*f['other_runs']/f['other_n']:.1f} against the other bowlers in the same innings.",
                f"Across {f['games']} recorded meetings that works out to {f['runs']} off {f['n']} "
                f"and {f['other_runs']} off {f['other_n']}. The phases can differ.",
                f"{player} made {f['runs']} off {f['n']} against {bowler}.")
        if topic == "era":
            diff = f["runs"] - f["mean"]
            return (
                f"How unusual was that stretch for {team}?",
                f"The last {len(f['peers'])} comparable innings in the competition averaged "
                f"{f['mean']:.1f} in overs {f['start']}-{f['end']}. "
                f"{team} made {f['runs']} against {rival}, {abs(diff):.1f} "
                f"{'above' if diff > 0 else 'below'} that mark.",
                "The comparison uses the same innings number and similar wickets in hand.",
                f"{team} scored {f['runs']} in overs {f['start']}-{f['end']}.")
        if topic == "breaker":
            delivery = ("first", "second", "third")[f["event"]-1]
            return (f"A bowling change for {rival}",
                    f"Replacing {f['previous']} at that end, {bowler} dismissed "
                    f"{f['dismissed']} on the {delivery} delivery of over {f['over']} to end a {f['runs']}-run stand.",
                    f"{player} and {f['partner']} had added those runs in {f['balls']} legal balls.",
                    f"{bowler} dismissed {f['dismissed']}.")
        if topic == "duel" and f["dots"] * 2 >= f["n"]:
            return (f"{bowler} against {player}",
                    f"Of the {f['n']} balls {player} faced from {bowler}, {f['dots']} were dots.",
                    f"{player} made {f['runs']} against {bowler} and {f['other_runs']} off "
                    f"{f['other_n']} against the rest of the attack."
                    + (f" {bowler} also took the wicket." if f["dismissed"] else ""),
                    f"{player} scored {f['runs']} off {f['n']} against {bowler}.")
        if topic == "squeeze":
            return (f"The cost of a quiet over",
                    f"With {bowler} on, the asking rate climbed from {f['before']:.2f} "
                    f"to {f['after']:.2f} in over {f['over']}.",
                    f"{team} scored {f['made']} and still needed {f['need']-f['made']} "
                    f"off {f['left']-6}.", f"{bowler} bowled over {f['over']}.")
        if topic == "counterattack":
            return (f"Six balls changed the equation for {team}",
                    f"{team} needed {f['need']} off {f['left']}. By the end of "
                    f"over {f['over']}, only {f['need']-f['made']} were left to get.",
                    f"The {f['made']} runs in the over from {bowler} cut the required rate "
                    f"from {f['before']:.2f} to {f['after']:.2f}.",
                    f"{team} scored {f['made']} in over {f['over']}.")
        if topic == "release":
            return (f"{f['dots']} dots before the next boundary",
                    f"{player} found {f['runs']} runs in {f['n']} balls without a boundary "
                    f"before hitting {bowler} for {'six' if f['hit']==6 else 'four'}.",
                    f"{f['dots']} of those {f['n']} deliveries added nothing to the team score.",
                    f"{player} hit a boundary in over {f['over']}.")
        if topic == "rotation":
            return (f"{team} kept changing ends",
                    f"Against {rival}, the strike changed on {f['rotations']} of "
                    f"{f['opportunities']} eligible non-boundary balls within overs {f['start']}-{f['end']}.",
                    f"Of the {f['runs']} runs off the bat, {f['runs']-f['boundary_runs']} came without a boundary.",
                    f"{team} made {f['runs']} off the bat in this phase.")
        if topic == "rebuild":
            return (f"{player} went from {f['early']} off {f['n']} to {f['late']} off the next {f['n']}",
                    f"From {f['early']} in the first {f['n']} balls to {f['late']} in the next "
                    f"{f['n']}, {player} changed pace against {rival}.",
                    f"{team} were {f['start']}/{f['down']} at the first delivery to {player}.",
                    f"{player} made {f['early']+f['late']} from the first {2*f['n']} balls.")
        if topic == "rescue":
            return (f"How {team} recovered against {rival}",
                    f"From {f['start']}/{f['down']}, {player} and {f['partner']} lifted "
                    f"{team} to {f['start']+f['runs']} with a stand of {f['runs']}.",
                    f"The stand lasted {f['balls']} legal balls.",
                    f"{player} and {f['partner']} added {f['runs']}.")
    if topic == "contrast":
        return ("Similar starts, different routes",
                f"After {f['n']} balls apiece against {rival}, {player} had {f['runs']} and "
                f"{f['partner']} had {f['other_runs']}.",
                f"Boundaries accounted for {f['boundary_runs']} runs for {player} "
                f"and {f['other_boundaries']} for {f['partner']}.",
                f"{player} made {f['runs']} off the first {f['n']} balls.")
    if topic in ("breaker", "rescue"):
        base = f"{player} and {f['partner']} put on {f['runs']} for {team}."
        if topic == "breaker":
            return (f"Who broke the {f['runs']}-run stand?",
                    f"{player} and {f['partner']} added {f['runs']} against {rival} before "
                    f"{bowler} dismissed {f['dismissed']} in over {f['over']}.",
                    f"{bowler} took over from {f['previous']} at that end and struck within three deliveries.", base)
        return (f"A recovery from {f['start']}/{f['down']}",
                f"{team} had lost {f['down']} for {f['start']} against {rival} when "
                f"{player} and {f['partner']} came together.",
                f"The pair added {f['runs']} in {f['balls']} legal balls, taking the score "
                f"to {f['start']+f['runs']}.", base)
    if topic in ("duel", "rivalry"):
        base = f"{player} scored {f['runs']} off {f['n']} against {bowler}."
        comparison = f"{f['other_runs']} off {f['other_n']}"
        if topic == "rivalry":
            return (
                f"{player} against {bowler}",
                f"In {f['games']} recorded meetings, {player} made {f['runs']} off {f['n']} "
                f"against {bowler} and {comparison} against everyone else in those innings.",
                "The scoring-rate contrast survives removing any one meeting. "
                "The samples can differ by phase and match situation.", base)
        slow = f["runs"] * f["other_n"] < f["other_runs"] * f["n"]
        extra = " and dismissed the batter" if f["dismissed"] else ""
        if slow:
            story = (f"{bowler} held {player} to {f['runs']} off {f['n']}. "
                     f"The same batter took {comparison} from the other {rival} bowlers.")
        else:
            story = (f"{player} scored {f['runs']} off {f['n']} against {bowler} "
                     f"and {comparison} against the rest of the attack.")
        why = (f"{bowler} delivered {f['dots']} dots{extra}." if slow else
               f"{f['boundaries']} boundaries came in the matchup." if f["boundaries"] != 1 else
               "One boundary came in the matchup.")
        if f["splits"]:
            phase = max(f["splits"], key=lambda p: p["balls"])
            if phase["balls"] >= 8 and phase["balls"] < f["n"]:
                why += (f" In overs {phase['start']}-{phase['end']}, {player} made "
                        f"{phase['runs']} off {phase['balls']} in this matchup.")
        return f"Where did {player} find the runs?", story, why, base
    if topic == "rebuild":
        return (
            f"Two gears against {rival}",
            f"{team} were {f['start']}/{f['down']} when {player} first faced a delivery. "
            f"The first {f['n']} balls brought {f['early']} runs. The next {f['n']} brought {f['late']}.",
            f"An extra {f['late'] - f['early']} runs from the same number of balls.",
            f"{player} scored {f['early'] + f['late']} off the first {2*f['n']} balls.")
    if topic in ("squeeze", "counterattack"):
        quiet = topic == "squeeze"
        over = f"over {f['over']}"
        after = f"{f['need']-f['made']} off {f['left']-6}"
        if quiet:
            copy = (f"{team} needed {f['need']} off {f['left']}. Only {f['made']} runs came "
                    f"from {over}, bowled by {bowler}, leaving {after}.")
        else:
            copy = (f"{team} needed {f['need']} off {f['left']}. "
                    f"Then {f['made']} came from {over}, bowled by {bowler}, leaving {after}.")
        return (
            f"How {over} changed the chase" if quiet else f"{team} cut the asking rate",
            copy, f"The required rate moved from {f['before']:.2f} to {f['after']:.2f} runs per over.",
            f"{team} scored {f['made']} runs in {over}.")
    if topic == "last_ball":
        finish = (f"{player} hit {bowler} for " + ("six." if f["off_bat"] == 6 else "four.")
                  if f["boundary"] and f["made"] == f["off_bat"] else
                  f"With {player} facing {bowler}, the final delivery brought {f['made']} in total.")
        return (
            f"One ball left against {rival}",
            f"{team} needed {f['need']} to win. {finish}",
            (f"That took {team} past the target of {f['target']}." if f["made"] > f["need"] else
             f"The scores were level." if f["made"] == f["need"]-1 else
             f"The target of {f['target']} was reached on the last ball." if f["made"] == f["need"]
             else f"The chase ended {f['need']-f['made']} runs short of the target."),
            f"{team} scored {f['start']+f['made']}.")
    if topic == "release":
        shot = "six" if f["hit"] == 6 else "four"
        return (
            f"{player} breaks the boundary drought",
            f"After {f['n']} balls without a boundary, {player} hit {bowler} for {shot} in over {f['over']}.",
            f"That stretch yielded {f['runs']} runs off the bat and included {f['dots']} dots.",
            f"{player} hit a {shot} in over {f['over']}.")
    if topic == "rotation":
        return (
            f"{team} scored {f['runs']-f['boundary_runs']} runs off the bat without boundaries in overs {f['start']}-{f['end']}",
            f"In overs {f['start']}-{f['end']} against {rival}, only {f['boundary_runs']} of "
            f"{f['runs']} runs off the bat came in boundaries.",
            f"{team} switched ends on {f['rotations']} of {f['opportunities']} eligible "
            "non-boundary deliveries within overs.",
            f"{team} scored {f['runs']} off the bat in the middle overs.")
    if topic == "era":
        high = f["runs"] > f["mean"]
        period = f"overs {f['start']}-{f['end']}"
        return (
            f"{team} scored {f['runs']} in {period} against {rival}",
            f"{team} scored {f['runs']} in {period} against {rival}. In {len(f['peers'])} earlier "
            f"innings in the same competition, that window averaged {f['mean']:.1f} runs.",
            f"{f['hits'] or 'None'} of those innings produced {'as many runs or more' if high else 'as few runs or fewer'} "
            "in that window. Only completed windows qualify.",
            f"{team} scored {f['runs']} in {period}.")
    if topic == "bowler_profiles":
        return (
            f"Who scored faster off {bowler}?",
            f"In overs {f['start']}-{f['end']}, batters who had scored at least 60% of their "
            f"runs in boundaries made {f['high_runs']} off {f['high']} against {bowler}. "
            f"Those at 40% or below made {f['low_runs']} off {f['low']}.",
            f"Groups use earlier competition innings only. The contrast across {f['games']} games "
            "can also reflect different conditions and roles.",
            f"The two groups made {f['high_runs']+f['low_runs']} runs off {bowler}.")
    if topic == "dot_risk":
        return (
            f"What followed three dots for {team}?",
            f"Against {rival}, the striker fell to the bowler on {f['three_out']} of {f['three']} "
            f"eligible balls after three dots, compared with {f['one_out']} of {f['one']} after one.",
            f"Same batter and bowler within an over across {f['games']} recorded games. "
            "An association only. The situations may differ.",
            f"{team} faced {f['three']} eligible deliveries after three dots.")
    raise ValueError(f"Unknown story topic {topic}")


def score(f):
    topic = f["topic"]
    tactical, interest, narrative = WEIGHTS[topic]
    sample = f.get("games", 1)
    historical = 0
    contrast = 0
    if topic == "era":
        sample = len(f["peers"])
        historical = round(12 * (1 - f["hits"] / sample))
    elif topic in ("rivalry", "dot_risk", "bowler_profiles"):
        sample *= 4
        historical = 8
    elif topic == "duel":
        sample = min(f["n"], f["other_n"]) // 2
        gap = abs(f["runs"]/f["n"] - f["other_runs"]/f["other_n"])
        contrast = min(12, round(10 * gap)) + (5 if f["dismissed"] and f["dots"] * 2 >= f["n"] else 0)
    elif topic in ("breaker", "rescue"):
        sample = f["balls"] // 5
    elif topic in ("rebuild", "rotation", "contrast"):
        sample = f.get("opportunities", 2 * f.get("n", 0)) // 4
    elif topic in ("squeeze", "counterattack"):
        tactical = min(14, tactical + int(abs(f["before"] - f["after"]) >= 4) * 2)
        sample = 6  # One complete over, no player-level inference.
        contrast = min(14, round(2 * abs(f["before"] - f["after"])))
    points = {"replay": 10, "sample": min(14, sample), "history": historical,
              "tactics": tactical, "audience proxy": interest, "narrative": narrative}
    if contrast:
        points["contrast"] = min(contrast, 75 - sum(points.values()))
    return points


def assess(f):
    """Reject inconsistent denominators, horizons and reconstructed comparisons."""
    topic = f["topic"]
    if topic in ("squeeze", "counterattack", "last_ball"):
        if f["start"] + f["need"] != f["target"] or f["need"] <= 0:
            return "Reconcile the pre-delivery score and target."
        if topic != "last_ball" and (f["left"] <= 6
                or f["before"] != 6*f["need"]/f["left"]
                or f["after"] != 6*(f["need"]-f["made"])/(f["left"]-6)
                or (f["after"] > f["before"]) != (topic == "squeeze")):
            return "Recompute the required rate from legal balls and team runs."
    if topic == "era":
        values = [p["runs"] for p in f["peers"]]
        if (not values or any(p["date"] >= f["ref"]["date"] for p in f["peers"])
                or len(set(p["match_id"] for p in f["peers"])) != len(values)
                or sum(values) / len(values) != f["mean"]
                or f["hits"] != sum(v >= f["runs"] if f["runs"] > f["mean"]
                                    else v <= f["runs"] for v in values)):
            return "Rebuild the strictly earlier comparison group."
    if topic == "duel" and (not f["n"] or not f["other_n"] or f["dots"] > f["n"]):
        return "Check balls faced against the individual and the other bowlers."
    if topic == "release" and (f["dots"] < 5 or f["runs"] >= f["n"]
            or (f["ref"]["format"] in ("Test", "MDM") and f["n"] < 36)):
        return "Omit a boundary gap without sustained dots."
    if topic == "squeeze" and (f["before"] > 15 or f["made"] > 6):
        return "Avoid describing an already remote chase as a turning point."
    if topic == "bowler_profiles":
        for row in f["sample"]:
            if any(p["date"] >= row["ref"]["date"] for p in row["prior"]):
                return "Use only earlier matches to classify batters."
        for band in ("high", "low"):
            rows = [r for r in f["sample"] if r["band"] == band]
            if sum(r["n"] for r in rows) != f[band] or sum(r["runs"] for r in rows) != f[band + "_runs"]:
                return "Recheck profile denominators."
    if topic in ("dot_risk", "rivalry"):
        keys = ("one", "three", "one_out", "three_out") if topic == "dot_risk" else (
            "n", "other_n", "runs", "other_runs")
        if any(sum(row[k] for row in f["sample"]) != f[k] for k in keys):
            return "Reconcile the pooled totals and innings evidence."
    return None


def compose(f, pair):
    ref = f["ref"]
    variant = int(hashlib.sha256(ref["match_id"].encode()).hexdigest()[:2], 16) % 2
    title, summary, why, plain = tell(f, variant)
    evidence = [s["ref"] for s in f["sample"]] if "sample" in f else [ref]
    evidence = evidence + f.get("peers", [])
    points = score(f)
    association = f["topic"] in ("rivalry", "dot_risk", "era", "bowler_profiles")
    return dict(kind="discovery", topic=f["topic"], subject=ref["match_id"],
                team=ref["opponent"] if f["topic"] == "bowler_profiles" else ref["team"],
                competition=ref["competition"], date=ref["date"],
                gender=ref["gender"], format=ref["format"], matchup=pair,
                category="Historical comparison" if association else "Match analysis",
                fixture_link=bool(pair), competition_link=False, rank=1, research_only=True,
                headline=title, summary=summary, angle=why, before_copy=plain, variant=variant,
                basis="Observed association" if association else "Observed sequence",
                calculation=f, evidence=evidence, points=points, score=sum(points.values()))


def evaluate(facts, pairs):
    accepted = []
    rejected = Counter()
    for f in facts:
        issue = assess(f)
        if issue:
            rejected[issue] += 1
            continue
        item = compose(f, pairs.get(f["ref"]["match_id"]))
        accepted.append(item)
    return accepted, dict(rejected)


def fingerprint(item):
    identity = [item.get(k) for k in ("kind", "subject", "topic", "summary", "date", "revision")]
    if item["kind"] == "discovery":
        # Feedback stays attached to the finding across different phrasings.
        identity[3] = item["calculation"]
        identity.append(review_key(dict(id=item["topic"], evidence=item["evidence"])))
    return hashlib.sha256(json.dumps(identity, ensure_ascii=True, sort_keys=True).encode()).hexdigest()[:20]


def feedback(root):
    path = root / "editorial-feedback.jsonl"
    latest = {}
    if path.exists():
        for line in path.read_text(encoding="utf8").splitlines():
            row = json.loads(line)
            if row["mark"] not in MARKS:
                raise ValueError("Unknown editorial feedback")
            latest[row["key"]] = row
    return latest


def record(root, item, mark, note=""):
    if (mark not in MARKS or item["editorial"]["key"] != fingerprint(item)
            or item["kind"] == "discovery" and tell(item["calculation"], item["variant"]) != (
                item["headline"], item["summary"], item["angle"], item["before_copy"])):
        raise ValueError("Use an unchanged idea from the daily JSON report and a valid mark")
    entry = dict(key=fingerprint(item), topic=item["topic"], mark=mark, note=note,
                 at=datetime.now(timezone.utc).isoformat())
    path = root / "editorial-feedback.jsonl"
    if path.is_symlink():
        raise ValueError("Refusing to follow an editorial feedback symlink")
    with path.open("a", encoding="utf8") as out:
        out.write(json.dumps(entry) + "\n")


def preferences(rows):
    by_topic = Counter()
    for row in rows.values():
        if row["mark"] in ("repetitive", "obvious", "irrelevant", "unclear"):
            by_topic[row["topic"]] += 1
    return {t: -min(12, 3*n) for t, n in by_topic.items() if n >= 2}


def review_mark(item, reviews):
    if not reviews:
        return None
    row = reviews.get(fingerprint(item)) or reviews.get(item.get("previous_key"), {})
    return row.get("mark")


def critique(item, selected, reviews):
    """A conservative copy lint pass, separate from statistical gates."""
    key = fingerprint(item)
    mark = review_mark(item, reviews)
    text = item["summary"]
    reject, advice = [], []
    if mark in ("misleading", "incorrect", "irrelevant", "repetitive", "obvious"):
        reject.append("Held by editor. Correct the evidence or choose another angle.")
    if mark == "unclear":
        advice.append("Editor requested clearer wording. Explain the contrast in plain language.")
    if not text.strip() or re.search(
            r"\b(all[- ]time|best ever|worst ever|proves?|caused|guarantees?|first ever|"
            r"world record|choked|panicked|intentionally|due to pressure)\b",
            " ".join((item.get("headline") or "", text, item.get("why_selected") or "")), re.I):
        reject.append("Remove unsupported record, intent or causality claims.")
    if item["kind"] == "discovery":
        if item["angle"] != item.get("why_selected"):
            reject.append("Restore the supporting explanation from the evidence.")
        if assess(item["calculation"]) or tell(item["calculation"], item["variant"]) != (
                item["headline"], text, item["angle"], item["before_copy"]):
            reject.append("Recalculate the copy from the underlying facts.")
    if any(text.casefold() == c["summary"].casefold() for c in selected):
        reject.append(
            "Choose a different story. This wording already appears in the shortlist."
        )
    thread = item.get("deep_thread") or {}
    cards = thread.get("cards") or []
    if thread.get("eligible") and (
        not cards
        or len(cards) != thread.get("card_count")
        or any(
            not isinstance(card, dict)
            or any(
                not isinstance(card.get(key), str) or not card[key].strip()
                for key in ("role", "title", "body")
            )
            for card in cards
        )
    ):
        reject.append("Complete or remove blank deep-research thread cards.")
    if any(len(s.split()) > 28 for s in re.split(r"[.!?]\s", text)):
        advice.append("Split the longest sentence before drafting.")
    if any(text.split()[:4] == c["summary"].split()[:4] for c in selected):
        advice.append("Vary the opening. Another pick uses the same lead.")
    if not item.get("competition") or not item.get("date"):
        advice.append("Add the event and evidence date.")
    if not item.get("why_selected"):
        advice.append("Explain what makes this performance worth revisiting.")
    if item.get("recent_publication_penalty"):
        advice.append("Check the earlier post for overlap.")
    if item.get("basis") == "Observed association":
        advice.append("Keep the sample scope. Avoid claims about cause or future performance.")
    if item["topic"] == "duel":
        advice.append("Limit the conclusion to this innings. Avoid inferring a lasting weakness.")
    return dict(key=key, decision="hold" if reject else "revise" if advice else "review",
                feedback=mark, actions=reject + advice)


def remember(root, report):
    from .insight_rank import story_subject
    from .timing import india_today

    day = report["as_of"]
    if day != report["posting_day"] or day > india_today().isoformat():
        raise ValueError("Choose a same-day daily report from today or earlier")
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("Expected an ISO date")
    subjects = set()
    for item in report["picks"]:
        if item["editorial"]["key"] != fingerprint(item):
            raise ValueError("Use an unchanged daily report")
        subjects.add(story_subject(item))
    if not subjects:
        raise ValueError("Nothing to remember")
    folder = root / "idea-history"
    folder.mkdir(exist_ok=True)
    with (folder / (day + ".json")).open("x", encoding="utf8") as out:
        json.dump({"subjects": sorted(subjects),
                   "topics": sorted({item["topic"] for item in report["picks"]})}, out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--report", type=Path, help="Local daily JSON report")
    p.add_argument("--remember", type=Path, help="Remember a reviewed daily JSON shortlist for seven days")
    p.add_argument("--pick", type=int)
    p.add_argument("--mark", choices=MARKS)
    p.add_argument("--note", default="")
    args = p.parse_args()
    if args.remember:
        if args.report or args.mark or args.pick is not None or args.note:
            p.error("Remember a shortlist separately from marking a pick")
        remember(args.root, json.loads(args.remember.read_text(encoding="utf-8-sig")))
        return
    if args.report or args.mark or args.pick is not None or args.note:
        if not args.report or not args.mark or not args.pick or args.pick < 1:
            p.error("Provide --report, --pick (1-based) and --mark")
        report = json.loads(args.report.read_text(encoding="utf-8-sig"))
        picks = report["picks"] + report.get("research_library", [])
        if args.pick > len(picks):
            p.error("No such pick")
        record(args.root, picks[args.pick-1], args.mark, args.note)
    rows = feedback(args.root)
    print(json.dumps(dict(marks=Counter(r["mark"] for r in rows.values()),
                          issues=Counter(r["topic"] + " / " + r["mark"] for r in rows.values()),
                          topic_adjustments=preferences(rows)), indent=2))


if __name__ == "__main__":
    main()
