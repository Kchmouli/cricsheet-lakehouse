"""Competition scope registry and on-demand bilateral allowlist policy.

Separates every match/competition in Cricsheet into three explicit tiers:
- ``always_on_league``: All Cricsheet-available franchise and domestic club
  leagues (``level == 'club'``), even when historical or current-season
  coverage is partial or in progress.
- ``always_on_icc_tournament``: Marquee ICC global tournaments (Men's & Women's
  T20 World Cup, Men's & Women's ODI Cricket World Cup, ICC World Test
  Championship) across their known Cricsheet event-name variants, excluding
  qualifiers and pathway leagues.
- ``on_demand_bilateral``: International bilateral series and non-marquee
  international events, disabled by default and activated only via an explicit
  allowlist (by series name, team pair, or date window).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .eligibility import team_key

TIER_LEAGUE = "always_on_league"
TIER_ICC = "always_on_icc_tournament"
TIER_BILATERAL = "on_demand_bilateral"

DEFAULT_POLICY_FILE = Path(__file__).resolve().parent.parent / "competition_policy.json"


def _norm(value: str | None) -> str:
    return " ".join((value or "").replace("’", "'").strip().casefold().split())


@dataclass(frozen=True)
class BilateralAllowlist:
    """Explicit opt-in activation rules for international bilateral matches."""

    series: tuple[str, ...] = ()
    team_pairs: tuple[tuple[str, str], ...] = ()
    date_windows: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_mapping(cls, raw: dict | None) -> "BilateralAllowlist":
        if not raw:
            return cls()
        series = tuple(s.strip() for s in (raw.get("series") or ()) if str(s).strip())
        pairs = []
        for pair in raw.get("team_pairs") or ():
            if isinstance(pair, str) and "," in pair:
                a, b = pair.split(",", 1)
                pairs.append(tuple(sorted((team_key("", a), team_key("", b)))))
            elif isinstance(pair, (list, tuple)) and len(pair) == 2:
                pairs.append(tuple(sorted((team_key("", str(pair[0])), team_key("", str(pair[1]))))))
        windows = []
        for win in raw.get("date_windows") or ():
            if isinstance(win, dict) and win.get("start") and win.get("end"):
                windows.append((str(win["start"]), str(win["end"])))
            elif isinstance(win, (list, tuple)) and len(win) == 2:
                windows.append((str(win[0]), str(win[1])))
            elif isinstance(win, str) and ".." in win:
                a, b = win.split("..", 1)
                windows.append((a.strip(), b.strip()))
        return cls(series=series, team_pairs=tuple(pairs), date_windows=tuple(windows))

    @property
    def is_empty(self) -> bool:
        return not (self.series or self.team_pairs or self.date_windows)

    def matches(
        self,
        *,
        competition: str | None = None,
        team1: str | None = None,
        team2: str | None = None,
        match_date: str | None = None,
    ) -> tuple[bool, str]:
        if self.is_empty:
            return False, ""
        comp_n = _norm(competition)
        if comp_n and self.series:
            for s in self.series:
                sn = _norm(s)
                if sn and (comp_n == sn or sn in comp_n):
                    return True, f"allowlist:series:{s}"
        if team1 and team2 and self.team_pairs:
            pair = tuple(sorted((team_key("", team1), team_key("", team2))))
            if pair in self.team_pairs:
                return True, f"allowlist:team_pair:{pair[0]} vs {pair[1]}"
        if match_date and self.date_windows:
            for start, end in self.date_windows:
                if start <= match_date <= end:
                    return True, f"allowlist:date_window:{start}..{end}"
        return False, ""

    def to_dict(self) -> dict:
        return {
            "series": list(self.series),
            "team_pairs": [list(p) for p in self.team_pairs],
            "date_windows": [{"start": a, "end": b} for a, b in self.date_windows],
        }


@dataclass(frozen=True)
class CompetitionPolicy:
    """Loaded competition scope and coverage guardrail configuration."""

    include_all_club_level: bool = True
    known_leagues: dict = field(default_factory=dict)
    icc_tournaments: tuple[dict, ...] = ()
    bilaterals_enabled_by_default: bool = False
    bilateral_allowlist: BilateralAllowlist = field(default_factory=BilateralAllowlist)
    guardrails: dict = field(default_factory=dict)

    def with_allowlist(self, allowlist: BilateralAllowlist | dict | None) -> "CompetitionPolicy":
        if allowlist is None:
            return self
        al = allowlist if isinstance(allowlist, BilateralAllowlist) else BilateralAllowlist.from_mapping(allowlist)
        merged = BilateralAllowlist(
            series=tuple(dict.fromkeys((*self.bilateral_allowlist.series, *al.series))),
            team_pairs=tuple(dict.fromkeys((*self.bilateral_allowlist.team_pairs, *al.team_pairs))),
            date_windows=tuple(dict.fromkeys((*self.bilateral_allowlist.date_windows, *al.date_windows))),
        )
        return CompetitionPolicy(
            include_all_club_level=self.include_all_club_level,
            known_leagues=self.known_leagues,
            icc_tournaments=self.icc_tournaments,
            bilaterals_enabled_by_default=self.bilaterals_enabled_by_default,
            bilateral_allowlist=merged,
            guardrails=self.guardrails,
        )

    def icc_spec(self, competition: str | None, gender: str | None = None, fmt: str | None = None) -> dict | None:
        comp_n = _norm(competition)
        if not comp_n:
            return None
        for spec in self.icc_tournaments:
            names = {_norm(n) for n in spec.get("event_names", ())}
            if comp_n not in names:
                continue
            if gender and spec.get("gender") and _norm(gender) != _norm(spec["gender"]):
                continue
            if fmt and spec.get("formats") and fmt.upper() not in {f.upper() for f in spec["formats"]}:
                continue
            return spec
        return None

    def league_spec(self, competition: str | None) -> dict | None:
        comp_n = _norm(competition)
        if not comp_n:
            return None
        for name, spec in self.known_leagues.items():
            if _norm(name) == comp_n:
                return spec
        return None

    def classify(
        self,
        *,
        competition: str | None,
        level: str | None,
        gender: str | None = None,
        fmt: str | None = None,
    ) -> tuple[str, dict | None]:
        """Classify a competition into always_on_league, always_on_icc_tournament, or on_demand_bilateral."""
        if _norm(level) == "club":
            return TIER_LEAGUE, self.league_spec(competition)
        icc = self.icc_spec(competition, gender=gender, fmt=fmt)
        if icc is not None:
            return TIER_ICC, icc
        if not level and self.league_spec(competition) is not None:
            return TIER_LEAGUE, self.league_spec(competition)
        return TIER_BILATERAL, None

    def is_allowed(
        self,
        *,
        competition: str | None,
        level: str | None,
        gender: str | None = None,
        fmt: str | None = None,
        team1: str | None = None,
        team2: str | None = None,
        match_date: str | None = None,
    ) -> tuple[bool, str, str]:
        """Return ``(allowed, competition_tier, reason)`` for a match or candidate."""
        tier, spec = self.classify(competition=competition, level=level, gender=gender, fmt=fmt)
        if tier == TIER_LEAGUE:
            if self.include_all_club_level or spec is not None:
                return True, tier, "always_on_league"
            return False, tier, "club_league_not_in_registry"
        if tier == TIER_ICC:
            return True, tier, f"always_on_icc:{spec['id']}"
        if self.bilaterals_enabled_by_default:
            return True, tier, "bilaterals_enabled"
        matched, reason = self.bilateral_allowlist.matches(
            competition=competition,
            team1=team1,
            team2=team2,
            match_date=match_date,
        )
        if matched:
            return True, tier, reason
        return False, tier, "excluded_on_demand_bilateral"

    def to_summary(self) -> dict:
        return {
            "always_on_leagues": {
                "include_all_club_level": self.include_all_club_level,
                "known_league_count": len(self.known_leagues),
            },
            "always_on_icc_tournaments": [t["display_name"] for t in self.icc_tournaments],
            "on_demand_bilaterals": {
                "enabled_by_default": self.bilaterals_enabled_by_default,
                "allowlist": self.bilateral_allowlist.to_dict(),
            },
            "guardrails": dict(self.guardrails),
        }


def load_policy(
    root: Path | None = None,
    *,
    policy_path: Path | None = None,
    bilateral_allowlist: BilateralAllowlist | dict | None = None,
) -> CompetitionPolicy:
    """Load default repository competition policy plus optional local data/ override."""
    raw = json.loads(DEFAULT_POLICY_FILE.read_text(encoding="utf-8-sig"))
    override = policy_path
    if override is None and root is not None:
        candidate = Path(root) / "competition-policy.json"
        if candidate.is_file():
            override = candidate
    if override is not None and Path(override).is_file():
        custom = json.loads(Path(override).read_text(encoding="utf-8-sig"))
        for key in ("always_on_leagues", "always_on_icc_tournaments", "on_demand_bilaterals", "guardrails"):
            if key in custom:
                if isinstance(raw.get(key), dict) and isinstance(custom[key], dict):
                    raw[key] = {**raw[key], **custom[key]}
                else:
                    raw[key] = custom[key]

    leagues_cfg = raw.get("always_on_leagues") or {}
    bilat_cfg = raw.get("on_demand_bilaterals") or {}
    policy = CompetitionPolicy(
        include_all_club_level=bool(leagues_cfg.get("include_all_club_level", True)),
        known_leagues=dict(leagues_cfg.get("known_leagues") or {}),
        icc_tournaments=tuple(raw.get("always_on_icc_tournaments") or ()),
        bilaterals_enabled_by_default=bool(bilat_cfg.get("enabled_by_default", False)),
        bilateral_allowlist=BilateralAllowlist.from_mapping(bilat_cfg.get("allowlist")),
        guardrails=dict(raw.get("guardrails") or {}),
    )
    return policy.with_allowlist(bilateral_allowlist)


def allowlist_from_cli(
    *,
    series: list[str] | None = None,
    teams: list[str] | None = None,
    windows: list[str] | None = None,
) -> BilateralAllowlist:
    """Build a BilateralAllowlist from repeatable CLI flags."""
    return BilateralAllowlist.from_mapping(
        {
            "series": series or [],
            "team_pairs": teams or [],
            "date_windows": windows or [],
        }
    )
