"""Phase 14 Editorial Integration for Strategic Cricket Findings.

Maps validated strategic findings and hypothesis verdicts onto CricByNumbers'
three editorial series (Did You Know?, Behind the Numbers, Beyond the Scorecard)
and nine strategic research categories. Generates human-reviewable editorial
briefs (X, Instagram carousel, YouTube analysis outlines) without ever recording
approvals, scheduling, or modifying existing blind benchmarks/holdouts.
"""

STRATEGIC_CATEGORIES = (
    "Player transformation",
    "Team evolution",
    "Tactical patterns",
    "Player dependency",
    "Team identity",
    "Statistical relationships",
    "Championship characteristics",
    "Historical evolution",
    "Cricket hypothesis testing",
)

CATEGORY_TO_SERIES = {
    "Player transformation": "Behind the Numbers",
    "Team evolution": "Behind the Numbers",
    "Tactical patterns": "Behind the Numbers",
    "Player dependency": "Behind the Numbers",
    "Team identity": "Behind the Numbers",
    "Statistical relationships": "Beyond the Scorecard",
    "Championship characteristics": "Did You Know?",
    "Historical evolution": "Did You Know?",
    "Cricket hypothesis testing": "Beyond the Scorecard",
}


def _trim_x(text, limit=275):
    credit = "\nData: Cricsheet (ODC-By 1.0)"
    full = text + credit
    if len(full) <= limit:
        return full
    budget = limit - len(credit) - 1
    trimmed = text[:budget].rsplit(" ", 1)[0].rstrip(",;:")
    return trimmed + "…" + credit


def brief_from_hypothesis(h, *, coverage_profile=None):
    """Convert one 12-step hypothesis result into a full CricByNumbers editorial brief."""
    from .coverage_guardrails import _qualify_text, build_coverage_metadata
    from .coverage_profile import STATUS_COMPLETE

    cat = h["category"] if h["category"] in STRATEGIC_CATEGORIES else "Cricket hypothesis testing"
    series = CATEGORY_TO_SERIES[cat]
    verdict = h["verdict"]
    q = h["research_question"]
    ans = h["short_answer"]
    comp = h["competition"]
    subj = h["subject"]

    if verdict in ("Strong supported association", "Moderate supported association"):
        headline = f"{subj}: what the numbers actually show"
    elif verdict == "Opposite relationship observed":
        headline = f"Myth check — {subj} flips the conventional wisdom"
    elif verdict in ("Weak association", "No clear association"):
        headline = f"Does it really matter? Testing {subj} in {comp}"
    else:
        headline = f"Early read: {subj} still needs a larger sample"

    qual_applied = False
    if coverage_profile and coverage_profile.get("coverage_status") != STATUS_COMPLETE:
        headline, h_chg = _qualify_text(headline)
        ans, a_chg = _qualify_text(ans)
        qual_applied = h_chg or a_chg or True
        if "recorded cricsheet" not in ans.casefold():
            ans = f"{ans} (Scope: recorded Cricsheet matches; {coverage_profile.get('coverage_status')}.)"

    cov_meta = (
        build_coverage_metadata(
            coverage_profile,
            tier=coverage_profile.get("competition_tier", "always_on_league"),
            qualification_applied=qual_applied,
        )
        if coverage_profile
        else None
    )

    return {
        "brand": "CricByNumbers",
        "series": series,
        "research_category": cat,
        "verdict": verdict,
        "headline": headline,
        "research_question": q,
        "short_answer": ans,
        "key_statistics": h["metrics"],
        "relevant_comparison": "; ".join(h["comparison_groups"]),
        "historical_context": h["qualifying_population"],
        "statistical_limitations": (
            f"Sample status: {h['sample_check']['status']} (n={h['sample_check']['n']}, "
            f"min={h['sample_check']['minimum_required']}). Observational data only; correlation does not establish causation."
        ),
        "supporting_evidence": h["evidence"],
        "alternative_explanations": h["competing_explanations"],
        "suggested_visual": h["suggested_visual"],
        "potential_x_post": _trim_x(f"{q} {ans}"),
        "potential_instagram_carousel": [
            {"slide": 1, "role": "Hook", "copy": f"{q} ({comp})"},
            {"slide": 2, "role": "Verdict & Key Numbers", "copy": f"Verdict: {verdict}. {ans}"},
            {"slide": 3, "role": "Comparison & Uncertainty", "copy": f"Benchmarks: {'; '.join(h['comparison_groups'])}."},
            {"slide": 4, "role": "Caveats & Source", "copy": f"Alternative explanations: {h['competing_explanations'][0]} Source: Cricsheet (ODC-By 1.0)."},
        ],
        "potential_youtube_analysis": {
            "title": f"{headline} | {series}",
            "chapters": [
                f"0:00 — The Question: {q}",
                f"1:15 — Data & Qualification ({h['qualifying_population']})",
                f"3:00 — Key Evidence & Benchmarks ({h['suggested_visual']})",
                "5:30 — Competing Explanations & Era Context",
                f"7:00 — Final Verdict: {verdict}",
            ],
        },
        "source_match_ids": h["evidence"].get("source_match_ids", []),
        "coverage": cov_meta,
        "human_approval_required": True,
        "status": "research_recommendation_only",
    }


def build_editorial_package(hypotheses, *, coverage_index=None):
    """Build a balanced CricByNumbers editorial package across all 3 series."""
    briefs = []
    for h in hypotheses:
        prof = (
            coverage_index.lookup(competition=h.get("competition"), season="__ALL__")
            if coverage_index is not None
            else None
        )
        briefs.append(brief_from_hypothesis(h, coverage_profile=prof))
    by_series = {"Did You Know?": 0, "Behind the Numbers": 0, "Beyond the Scorecard": 0}
    for b in briefs:
        by_series[b["series"]] = by_series.get(b["series"], 0) + 1
    return {
        "brand": "CricByNumbers",
        "tagline": "Every ball tells a story.",
        "series_counts": by_series,
        "briefs": briefs,
        "approval_policy": "Research recommendations only. Explicit human owner approval required per platform before any scheduling or publication.",
    }
