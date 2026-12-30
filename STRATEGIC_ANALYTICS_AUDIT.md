# CricByNumbers Strategic Analytics Audit & Architecture

**Audit date:** 2026-12-30  
**Catalog inspected:** `data/analytics.sqlite` (Schema 9, `23,660` matches from `2001-12-19` to `2026-12-21`; `1,242` IPL matches across all 19 seasons `2007/08`–`2026`, `670` BBL matches `2011/12`–`2026/27`, `88` WPL matches `2022/23`–`2025/26`; `1,242/1,242` IPL raw archives verified under `data/landing/*/source.zip`).

---

## 1. Phase 1 — Existing Capability & Data Audit

| Strategic Capability | Status | Existing Implementation / Evidence | Gap & Integration Plan |
| --- | --- | --- | --- |
| **Catalog & match metadata** (`matches`, `innings`, `figures`, `match_context`, `chase_targets`, `lineups`, `boundaries`, `match_dates`) | **Fully implemented** | `catalog.py` (Schema 9), `eligibility.py` (`IPL_ALIASES`, `WPL_ALIASES`, `canonical_venue`, `canonical_format`), `discover.py` (`sources()` SHA-256 verification). | Keep Schema 9 untouched for `regression --check` & benchmark stability. Build incremental `research_mart.sqlite` keyed by `(match_id, sha256)`. |
| **Team batting phase totals** (powerplay / middle / death) | **Partially implemented** | `team_phases` table stores `powerplay (1–6)`, `post_powerplay (7–9)`, `middle_late (10–15)`, `death (16–20)` runs, wickets, legal balls, dots, fours, sixes, complete flag. | Missing strike-rotation (non-boundary runs/balls), extras breakdown, acceleration deltas, season leaderboards, competition baselines, and completed-vs-all bias diagnostics. Add in `strategic_mart.py` + `strategic_analytics.py`. |
| **Team bowling phase analysis** (bowler-charged vs team runs, wides/no-balls, boundary-free & multi-wicket overs) | **Available through existing data but not exposed** | Raw deliveries in `landing/*/source.zip` contain exact extras (`wides`, `noballs`, `byes`, `legbyes`), wicket kinds (`wickets.py`), and over-level ball counts; `insight_rank.phase_angles` only covers partial T20 windows. | Extract full additive bowling phase metrics in `strategic_mart.py`, strictly separating bowler-charged runs/wickets from team runs/wickets. |
| **Phase differentials & team advantage** (batting minus bowling, phase wins vs match win) | **Missing** | `critical_insights.py` does single-match state-par phases, not cross-innings team batting-vs-bowling phase differentials or season net-phase advantage. | Implement in `gold_phase_differential` and `strategic_analytics.phase_differentials()`, explicitly handling incomplete chases, all-outs, DLS/shortened games, and selection bias. |
| **Player batting & bowling phase splits** | **Partially implemented** | `phases` table stores `(match_id, number, phase 1/2/3, player_id)` runs, balls, legal_balls, conceded, wickets; `acceleration` stores balls 1–5/6–10/11–20/21–30/31+; `batter_pressure` stores RRR bands. | Missing phase dots, fours, sixes, strike rotation, entry batting position join, contemporary league-average adjustment, and milestone acceleration. Materialize in `gold_player_match_phase` & `gold_player_season_phase`. |
| **Player evolution & transformation** (season vs prior career, rolling windows, league-adjusted trends, change points) | **Partially implemented** | `descriptive_analytics.form_cycles` computes rolling 5/10/20-innings batting/bowling windows vs prior self & peer baselines. | Missing multi-season evolution curves, contemporary league-inflation adjustments, phase-approach shifts (PP vs middle vs death), balls 1–10/11–20/21–30/31+ trajectory, team scoring while at crease, and automated change-point detection. Add in `strategic_analytics.player_evolution()`. |
| **Opening-pair dependency & configurable scenario engine** (survival through over 2/3/6/10, stand thresholds, recovery rates, Wilson CIs) | **Available through existing data but not exposed** | `partnerships` stores stand runs/balls and batter names; `recap_insights` has single-innings batting share; `descriptive_analytics.wilson95` computes 95% Wilson CIs. | Missing exact over/ball of each opener's dismissal, survival scenarios (1–10), remaining batting contribution, recovery run rates, and team-vs-league dependency benchmarking. Build `gold_opening_pair_performance` + `strategic_analytics.opening_pair_scenarios()` + `player_scenarios()`. |
| **Statistical relationship & correlation engine** (Pearson, Spearman, RR, OR, bootstrap CIs, multivariable logistic/OLS, FDR, split-period validation) | **Missing** | `win_model.py` has pure-stdlib IRLS `fit_logistic` and `_solve_linear`, but no general relationship/hypothesis testing engine or FDR control. | Build `strategic_analytics.relationship_engine()` reusing `_solve_linear` / `fit_logistic`, enforcing one-side-per-match (clustered) match-level inference, Benjamini–Hochberg FDR, and split-era confirmatory validation. |
| **Team identity & playing style** (transparent multi-label seasonal & franchise profiles) | **Missing** | No team-style taxonomy exists. | Implement `strategic_analytics.team_identities()` with transparent, overlapping z-score/percentile definitions and minimum-sample gates. |
| **Championship & tournament characteristics** (verified Finals/playoffs, league-stage-only features) | **Partially implemented** | `match_context.stage` verifies all 19 IPL Finals and playoff rounds (`Qualifier 1/2`, `Eliminator`, `Semi Final`); `descriptive_analytics.knockout_performance` compares knockout vs group win rates; `nrr.py` computes NRR. | Missing league-stage-only champion vs runner-up vs playoff vs eliminated profiling (strictly excluding knockout games from predictors). Build `gold_championship_characteristics` + `strategic_analytics.championship_analysis()`. |
| **Historical strategy evolution** (2008–2026 trends, rule-change eras, cross-competition comparison) | **Available through existing data but not exposed** | Complete 2008–2026 IPL, 2011/12–2026/27 BBL, and 2022/23–2025/26 WPL archives exist locally. | Build `strategic_analytics.historical_evolution()` with verified rule-change markers (e.g., IPL Impact Player from 2023 season, descriptive only). |
| **Automatic hypothesis discovery & 6-tier verdicts** | **Missing** | Existing generators (`record_research`, `situations`, `critical_insights`) surface match/series anomalies rather than structured falsifiable hypotheses with negative/inconclusive reporting. | Build `strategic_hypotheses.py` implementing the 12-step investigation protocol and 6-tier verdict taxonomy. |
| **Interactive Research Explorer & CSV/JSON exports** | **Partially implemented** | `api.py` serves `/v1/*` Explorer JSON endpoints; `review.py` renders editorial review desk. | Add `/v1/strategic/*` read-only API routes in `api.py`, `on_demand strategic` CLI, and an offline interactive `dashboard.html` with SVG charts and CSV/JSON exports. |
| **Editorial integration (3 series + 9 strategic categories)** | **Partially implemented** | `editorial_rank.py` maps to `Did You Know?`, `Behind the Numbers`, `Beyond the Scorecard`; `daily.py` & `review.py` render Ideas; human approval in `approval.py`. | Add `strategic_editorial.py` producing full editorial briefs (headline, question, short answer, stats, comparison, limitations, alternatives, X/IG/YouTube outlines, match IDs) without altering the pinned 30-date blind benchmark or 2024 holdout. |
| **Pace vs spin bowling classification** | **Blocked by unavailable source data** | Cricsheet JSON delivery records do not include bowler style (pace vs spin) or delivery speed/type. | Report honestly as blocked whenever requested; never guess or infer bowler style from name or economy. |
| **Official franchise home/away venue designation** | **Blocked by unavailable source data** | Cricsheet records `venue` and `city`, not official home-team franchise allocation (which varies across neutral venues, COVID bubbles in UAE/Mumbai, and secondary home grounds). | Use verified `venue` / `city` (and `locations.py` verified international host country where applicable); do not fabricate club home/away flags. |
| **Official points deductions / abandoned-match table adjustments** | **Blocked by unavailable source data** | Cricsheet does not include official league points tables or administrative penalties. | Compute league-stage wins/losses/ties/NR/NRR transparently from recorded matches, verify playoffs & champions strictly from recorded playoff/Final stages, and state standings caveats clearly. |

---

## 2. Technical Architecture & Dataset Mapping

```mermaid
flowchart LR
    A["Verified Source Archives<br/>data/landing/*/source.zip"] --> M["strategic_mart.py<br/>Incremental Mart Builder"]
    B["SQLite Catalog (RO)<br/>data/analytics.sqlite (Schema 9)"] --> M
    M --> DB["data/strategic/research_mart.sqlite<br/>15 Logical Gold Tables"]
    DB --> SA["strategic_analytics.py<br/>Phases 3–11 Engines"]
    SA --> SH["strategic_hypotheses.py<br/>Phase 12 Hypothesis Engine"]
    SH --> SE["strategic_editorial.py<br/>Phase 14 Editorial Briefs"]
    SA --> SP["strategic_projects.py<br/>5 Flagship Reports + CSV/JSON + SVG"]
    SA --> SD["strategic_dashboard.py<br/>Phase 13 Interactive Explorer"]
    DB --> API["api.py (/v1/strategic/*)<br/>& on_demand.py strategic"]
```

### Logical-to-Physical Gold Datasets (`research_mart.sqlite` + `datasets/*.csv,*.json`)

1. `gold_team_match_phase` — `(match_id, innings, team, phase)` additive batting & bowling phase facts (`runs`, `bowler_charged_runs`, `legal_balls`, `wickets`, `bowler_wickets`, `dots`, `fours`, `sixes`, `non_boundary_runs`, `non_boundary_balls`, `wides`, `noballs`, `byes`, `legbyes`, `boundary_free_overs`, `multi_wicket_overs`, `complete_phase`, `all_out_in_phase`, `early_chase_end`).
2. `gold_team_season_phase` — `(competition, season, team, phase, stage_group, batting_first_flag)` additive rollups + ratio recalculations from summed numerators/denominators + league-season baseline deltas.
3. `gold_player_match_phase` — `(match_id, innings, player_id, phase)` batting/bowling phase metrics + reconstructed entry batting position + ball-band acceleration (`1–10`, `11–20`, `21–30`, `31+`) + team runs/balls while batter is at the crease.
4. `gold_player_season_phase` — `(competition, season, player_id, phase)` additive seasonal totals + contemporary league-average SR/economy adjustment.
5. `gold_team_match_outcome` — `(match_id, team)` match-level outcome, innings role, stage (`group`/`knockout`/`Final`), toss, target, standard-match flag, phase scores, and net phase differentials.
6. `gold_team_season_performance` — `(competition, season, team)` verified league-stage record, NRR, verified playoff qualification, Finalist, and Champion flags.
7. `gold_opening_pair_performance` — `(match_id, innings, team, pair_key)` opening batters, exact over/ball of dismissal for each opener, survival milestones (2/3/6/10 overs), stand runs/balls, remaining batting contribution, phase run rates, and outcome.
8. `gold_batting_partnerships` — `(match_id, innings, stand)` every recorded partnership with entry over/wickets, runs, legal balls, boundary runs, innings share, and outcome.
9. `gold_player_dependency` — `(competition, season, team)` top-1/top-2/top-3 batting & bowling concentration plus per-player win-rate splits (`30+`, `50+`, cheap dismissal, `2+` wickets, wicketless).
10. `gold_player_evolution` — `(competition, player_id, season)` season-over-season, vs prior career, rolling 5/10/20-innings, league-adjusted SR/avg, phase shifts, and change-point detection.
11. `gold_phase_differential` — `(match_id, team, phase)` & seasonal batting-minus-bowling phase differentials, phases won (`0–3`), and completed-only vs all-standard selection-bias comparisons.
12. `gold_scenario_outcomes` — materialized scenario counts, win rates, Wilson 95% CIs, win-rate deltas, phase scoring, recovery metrics, and baseline comparisons.
13. `gold_team_identity` — transparent, overlapping playing-style tags per `(competition, season, team)` and multi-season franchise profile.
14. `gold_metric_relationships` — match-level (one-side-per-match clustered) & season-level Pearson `r`, Spearman `rho`, RR, OR, win-rate diff, bootstrap 95% CI, multivariable standardized effects, BH-FDR `q`, and split-era stability.
15. `gold_championship_characteristics` — league-stage-only profiles of Champions vs Runners-Up vs Playoff qualifiers vs Eliminated teams.

---

## 3. Statistical & Integrity Guardrails

- **No average-of-averages**: Every rate (`run_rate`, `strike_rate`, `economy`, `dot_pct`, `boundary_pct`, `batting_avg`, `bowling_avg`) is computed strictly from aggregated `SUM(numerator) / SUM(denominator)` with zero-denominator protection.
- **Bowler vs team separation**: Bowler economy and average use bowler-charged runs (excluding byes and leg-byes) and bowler-credited wickets (excluding run-outs, retired hurt/out, obstructing the field, timed out, hit the ball twice).
- **Incomplete phases & selection bias**: Missing overs from all-outs, shortened games, or early successful chases are never filled with zeros; every phase comparison reports both all-standard innings (rate-normalized by legal balls) and completed-phase-only subsets alongside the selection-bias gap.
- **Clustered / non-duplicate match inference**: Match-level outcome correlations select one deterministic side per match (batting-first side, or match-level differential of Team 1 minus Team 2) so the two sides of one match are never treated as independent samples; bootstrap CIs resample at the match (or team-season) cluster level.
- **Multiple testing & out-of-sample stability**: Automatic relationship sweeps apply Benjamini–Hochberg FDR correction (`q`-values) and split-era validation (exploratory `2008–2017` vs confirmatory `2018–2026`), leaving the `2024` daily-editorial blind holdout untouched.
- **Zero knockout leakage**: Championship & playoff analyses use league-stage matches exclusively as predictors; knockout matches only supply verified stage outcomes (`playoff_qualified`, `finalist`, `champion`).
- **Human editorial control**: Strategic findings generate research recommendations and drafts pending manual owner review; no approvals, scheduling, or publishing actions are automated.

---

## 4. Reproducible Commands

```powershell
# Build/incrementally refresh the Strategic Research Mart (default: IPL; supports --competition for BBL, WPL, etc.)
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.strategic_projects --root data --out data/strategic

# Run a single competition mart refresh (e.g. Big Bash League or Women's Premier League)
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.strategic_mart --root data --out data/strategic/bbl_mart.sqlite --competition "Big Bash League"

# Query via on-demand CLI
.\.venv\Scripts\python.exe -m cricsheet_lakehouse.on_demand strategic --help

# Run automated validation and edge-case tests
.\.venv\Scripts\python.exe -m unittest tests.test_strategic_analytics -v
```
