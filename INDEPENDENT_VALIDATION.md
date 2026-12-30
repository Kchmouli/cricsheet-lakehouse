# CricByNumbers independent validation

30 December 2026 · Local research only

## Editorial follow-up

Open `data/editorial-followup/review.html` for a shorter blind review.
Each card identifies the match or sample behind the story. The research
date is the morning for which the shortlist was reconstructed. The source
match can be years older. **Head-to-head** means both scheduled sides
appear together in the evidence. **Team history** links one side.
**Archive** stands alone. The filters separate fixture links from the archive.

The follow-up takes at most one fixture link and one archive story per
story type. It excludes previously rated or repeated sets of match IDs
and normalized headlines across research dates. Partial overlap between
multi-match samples remains possible. It interleaves types and keeps the
original deck, answers and new ratings separate. See `revisions.md` next
to the page for separate previews of any cards flagged as misleading.

The presentation uses verified local names where match identities resolve
unambiguously. Otherwise the source label stays. Name mappings reflect
the current file. They enter after selection. A recovery headline requires
a matching raw revision and a completed standard chase. The delivery walk
checks the target, wicket count, stand and elapsed legal balls. Adjusted
targets and ambiguous innings keep their original copy.

### Comparison on the 30 benchmark dates

Both runs used the same fixture plan and 185,380 eligible proposals.
The comparison is between the current arm at `70ef704` and the revised
selector. The ten holdout dates stayed out of this follow-up.

| Measure | Prior selector | Revised selector |
| --- | ---: | ---: |
| Selected stories | 150 | 150 |
| Repeated slots within a day, original narrative groups | 12 | 0 |
| Repeated slots within a day, broader story groups | 16 | 0 |
| Distinct subjects | 149 | 150 |
| Both scheduled teams | 31 | 31 |
| Dates without a story involving both sides | 8 | 9 |
| At least one scheduled team | 50 | 50 |
| Mean editorial score | 87.39 | 86.73 |

Count repeated slots by subtracting the number of distinct groups from
each day's selections and summing over dates. Apply
[`story_family`](cricsheet_lakehouse/editorial_rank.py) to each topic in
both runs for the broader measure. It also groups two-bowler stories and
asking-rate variants. The selector allows one story per group and can
return fewer than five. Other angles remain in the research library.
This rule explains the zero count. Similar wording and ideas can still
recur on different days.

All 150 revised factual cores passed the independent checks. Those checks
cover the underlying selections. Presentation changes have separate tests.
Of the revised selections, 100 were independent archive stories and all
21 advanced picks used one expected-runs approach. Keep fixture coverage
and model variety as open issues. The short review deliberately balances
types, so ratings from it cannot estimate daily quality or a paired win
rate. No rating values were used to tune scoring.

### Reproduce the follow-up

Use the original frozen inputs, matching landing archives and a fresh
output directory. Set `$ratings` to the private export from the original
benchmark deck. Keep all populated files under ignored local storage.

```powershell
$original = 'data/blind-benchmark-final'
$replay = 'data/new-replay'
New-Item -ItemType Directory -Path $replay -ErrorAction Stop
foreach ($name in 'inputs', 'baseline.zip', 'plan.json', 'sources.json') {
    Copy-Item -LiteralPath (Join-Path $original $name) -Destination $replay -Recurse
}
python -m examples.independent_benchmark --out $replay --workers 3
python -m examples.benchmark_results --out $replay
python -m examples.followup_review --original $original --replay $replay --ratings $ratings --out data/new-followup
python -m unittest discover -s tests -p test_followup_review.py
```

Keep the original study and key together. The follow-up checks the export,
plan, catalog and replay results. A changed deck requires a new directory.
Recreating the same display also requires the same local player-name file.

## Original blind comparison

Open `data/blind-benchmark-final/benchmark/review.html` and then the separate
`holdout/review.html`. Review the story in the context of the displayed date
and fixture. Expand the cricket evidence to see the match references. Skip
freely or choose one of eight ratings and optionally explain it. Export after
each session. Browser storage for local files can be unavailable or cleared.
Load an export into the same deck to fill missing responses. Existing entries
take precedence.

The page contains text and cricket evidence only. A hash of the display
and study determines order. Identical displays within a research date share
one card. Different copy for the same subject can appear separately. The
owner should finish before opening the separate `key.json`, metrics or
individual run files. The key maps each anonymous card to version, date and
slot. Style or phrasing could still suggest a version. Report unanswered
cards separately, pair by date and keep shared cards paired when comparing
ratings. The original report preceded owner review. This workflow has no connection to
approval, publishing or scheduling.

## Reproduction

From the project root with the populated local lakehouse and both Git
objects available, use a fresh ignored directory for a new experiment.
The recorded run used Python 3.13.14 on Windows. The commands below use
PowerShell. Three workers ran independent processes. Lower the count on a
memory-constrained machine.

```powershell
$out = 'data/independent-rerun'
python -m examples.benchmark_plan --out $out
python -m examples.validate_deliveries --out $out
python -m examples.independent_benchmark --out $out --workers 3
python -m examples.audit_rules --out $out
python -m examples.benchmark_results --out $out
python -m examples.independent_benchmark --out $out --workers 3 --split holdout
python -m examples.benchmark_results --out $out --split holdout
```

- The plan backs up the two SQLite inputs and fingerprints the original
  landing archives. The driver locks their hashes through the plan, the
  application sources, driver, interpreter version and earlier package.
  Existing results resume only with matching locks and pool hashes. Use
  a fresh directory after a source, code or configuration change. File
  hashes may vary with line endings or SQLite backup bytes. Keep the
  original data and plan for exact reproduction.
- `plan.json` records both sets of fixtures. The plan hash for this experiment
  is `247b2f3b5f33cadf01071f1b9e3d84c5df85b1372abbf5d1f75eded83853d273`.
  `sources.json` and `literals.json` document input and rule checks.
  Each arm has daily JSON with recommendations, exclusions and diagnostics,
  a gzip JSON Lines file with every eligible proposal before subject
  selection, and `checks.json` with one entry per selected slot.
  Each split has `metrics.json`, the review page and a separate key.
  A missing calculation check, failed scope check or failed calculation
  returns a nonzero report status. Keep all populated outputs private.
- Run `python -m unittest discover -s tests -p test_independent_benchmark.py`
  for synthetic regression cases. Set `CRICKET_RESEARCH_ROOT=data` and
  run `python -m unittest discover -s tests` for the broader suite.

## Design and boundaries

The [plan](examples/benchmark_plan.py) selected dates **before story
generation**, using fixture metadata alone. It excluded 212 distinct dates
identified from literal dates and catalogued match IDs in tests, examples and
Markdown at `1b740e0`. This reduces explicit example overlap. It cannot
exclude every game a developer might have seen. Each year used the same ten
strata, in fixed order. Within a stratum the smallest SHA-256 of seed
`cbn-independent-v1`, stratum, date and match ID won among unused dates.

| Fixture stratum | 2021 | 2022 | 2023 | 2024 holdout |
| --- | --- | --- | --- | --- |
| Test | Jan 15 | Jan 1 | Feb 17 | Oct 24 |
| Women's ODI | Mar 14 | Jul 18 | Sep 12 | Apr 11 |
| Men's ODI | May 25 | Jun 4 | Mar 3 | Nov 7 |
| Associate involvement | Oct 10 | Dec 14 | Nov 18 | Jun 16 |
| Women's T20I | Jun 11 | Dec 21 | Feb 15 | Sep 15 |
| Men's T20I | Oct 23 | Feb 13 | Jun 10 | Feb 4 |
| Domestic multi-day or one-day | Mar 4 | Jul 11 | Aug 17 | Feb 25 |
| Women's club T20 | Oct 30 | Nov 12 | Nov 22 | Jan 13 |
| Men's club T20 | Apr 13 | Dec 22 | May 24 | Jul 21 |
| One recorded start | Dec 4 | Jan 12 | Mar 28 | Mar 19 |

One fixture per date equalizes the input across arms. The associate stratum
uses a fixed nine-team sampling list. Sparse means one recorded start,
regardless of ongoing games. There are no zero-fixture days or women's Tests
in this draw. Subject matches can recur across dates and in both periods.
No sampling by story quality, scores or match outcomes was used. Avoid
interpreting differences in ten holdout dates as population estimates.

This is **date-filtered replay of later revisions**. The archive and the
retrospective schedule were captured in December 2026. They do not establish
which files, corrections, identities or fixtures were known on a past morning.
Only teams, competition, date, format, gender, level and balls per over enter
the fixture request. No result, scorecard or lineup from that fixture enters
the request. [Replay isolation](cricsheet_lakehouse/research_cutoff.py)
masks matches without a coherent end strictly before the research date,
their linked tables and the stored insight view, including matches still
in progress. Historical rank pools close before the subject game starts.
Current achievements, scheduled milestone lists, feedback, recap queues
and publication history are excluded. Consequently this experiment cannot
validate historical milestone alerts, repeat suppression by prior publication
or true point-in-time ingestion. The 2024 dates were sealed during scoring
work and opened only after both arms finished the 30 dates.

## Source and implementation audit

- The supported daily refresh and health checks passed. The two-day feed
  contained 23 unchanged games. The wider 30-day probe checked 269 with
  no additions, revisions, conflicts or older copies. The latest start
  remains 21 December, nine days behind the research date. Hold live
  milestone claims. Agreement with the feeds cannot prove fixture completeness.
- All 23,660 active games matched their archived SHA-256 in 18 landings.
  The remaining input was void fixture `1473495`. No conflicting hashes
  appeared. [Independent delivery aggregation](examples/validate_deliveries.py)
  matched 52,079 regulation innings, 757,231 player lines, 1,437,920
  batter-bowler lines, 396,241 stands and 1,953,256 over checkpoints.
  The checks distinguish 115 games decided by eliminator or bowl-out
  and exclude 248 super-over or forfeited innings. Two existing independent
  scorecard fixtures supplied four reference innings. Most checks reconcile
  different derivations of the same source. They cannot certify every
  scorecard against an external authority.
- [Ranking checks](examples/audit_pools.py) reconstruct eligible observations
  from reconciled tables with separate queries, compare ordered membership
  hashes, dates, ties, rank direction and denominators, and check limited
  samples. Team aliases are shared with production. [Core checks](examples/check_recommendations.py)
  also verify selected player, spell, phase, partnership, career or matchup
  facts as applicable. [Model replay](examples/audit_models.py) reuses the
  common estimator trained before 1 January of the subject year. It walks
  raw deliveries independently, recomputes expected runs and wicket credit,
  and reconstructs the earlier five-year percentile sample. The reference
  distribution uses a simpler approximation than the game-specific model.
  The checks do not establish predictive calibration or independently fit a
  competing model. The win-probability check covers game state and arithmetic.
- The release comparison uses `312a1ba` from a Git archive and the corrected
  working tree based on `1b740e0`. The latter has package fingerprint
  `5d3f2ee1a86ca82dcde2022d864dff8a83972a35dd27d55f487075845cfa71d5`.
  Both see identical database backups, source archives, fixture input,
  dates, default settings and empty feedback. The earlier version receives
  the same cutoff via a connection adapter. It shares the stored historical
  leads, so this compares the automatic research and ranking paths on fixed
  inputs, not independent rebuilds of the entire ingestion pipeline.

### Rule audit and verified fixes

The [literal scan](examples/audit_rules.py) compares parsed constants in
13 modules with the frozen catalogue. It found no exact player names,
player IDs or match IDs in that path. No date or team overrides turned up
in either ranker. Two model dates are standalone backtest defaults.
The eligibility and fixture hits are franchise continuity rules, fixed
international tiers and provider coverage including five-ball sets.
Franchise aliases are competition-scoped. The gender-specific tier lists
shape which opposition enters a model and are not historical rankings.
They warrant a separate sensitivity check. The legacy IPL-only discovery
tool and example draft comments are outside automatic scoring.
The scan is a screening aid. It cannot prove absence of indirect preferences.

Manual inspection of [selection](cricsheet_lakehouse/editorial_rank.py)
found an explicit ten-point advantage within a subject for records, linked
chases, droughts and strong multi-century games. It can change the lead
without appearing in the displayed eight-axis total. A 25-innings drought,
a 30-day pair of unbeaten losing centuries, strong duels with four games
and 48 other balls, and a 66% share for a haul contrast are examples of
discrete editorial thresholds. They have cricket interpretations but lack
independent audience calibration. No manual ordering of named stories was
found. The trial disables normal feedback preferences on both sides.

| Fault | Correction and evidence |
| --- | --- |
| Rotation data omitted a zero | Store zero boundary runs explicitly. Unmodified baseline copy failed on 23 Oct 2021 and 21 Dec 2022. Only this missing field was supplied on retry. The current version completed all 40 days natively. |
| Non-striker dismissal counted as unbeaten | Track the dismissed player for all dismissal types, independently of bowler credit. The raw run-out in game `1250242` leaves WG Jacks on 70 off 24, dismissed. |
| Relevance and recency depended on story type | Remove automatic full fixture credit for combinations and losing doubles, and special age credit for duels and combinations. Use actual scheduling, age and context. |
| A percent sign counted as a large share | Require at least 60% from runs and team total. A displayed 45.2% was previously enough. |
| Venue-sensitive percentile cache | Key by all distribution inputs, including wicket value. A check of game `1347630` found 291 of 29,000 earlier spells at or above the calculated impact. The corrected top fraction is 1.0% after rounding, previously 0.9%. |

The first 2024 run remains in `data/blind-benchmark`. After opening that
holdout, the deeper model check found the cache fault on the **2023
benchmark**. The only further application change was the cache correction.
No scoring weights, thresholds or order rules changed. Repeating the same
plan changed one benchmark display and no selected subjects or slot order.
On the holdout, three current pools each lost one eligible entry, and
three picks changed related evidence or lead diagnostics. All 50 displayed
stories and their order stayed identical. The corrected run is a
verification replay of the same holdout. Future tuning needs fresh dates.

## Paired results

The tables report the corrected run. Counts refer to slots or candidate
occurrences, so the same game may appear more than once. Each column has
five slots per day. The two assisted baseline days are included.

| Measure | Earlier 30 | Current 30 | Earlier 10 | Current 10 |
| --- | ---: | ---: | ---: | ---: |
| Recommendations | 150 | 150 | 50 | 50 |
| Factual cores verified | 150 | 150 | 50 | 50 |
| Cited evidence present and in bounds | 150 | 150 | 50 | 50 |
| Reconstructed historical ranks | 549 | 575 | 213 | 200 |
| Additional limited comparisons | 32 | 20 | 9 | 6 |
| Flagged archive records checked | 10 | 11 | 1 | 1 |
| Unsupported record flags found | 0 | 0 | 0 | 0 |
| Eligible entries with detected cutoff or arithmetic errors | 0 | 0 | 0 | 0 |
| Exact fixture pair | 23 | 31 | 6 | 7 |
| Fixture team link | 42 | 50 | 14 | 17 |
| Dates without an exact pair | 8 | 8 | 4 | 4 |
| Women's cricket | 53 | 48 | 17 | 14 |
| Men's cricket | 97 | 102 | 33 | 36 |
| T20 including internationals | 84 | 95 | 34 | 36 |
| Unique topics | 17 | 16 | 12 | 13 |
| Distinct subjects | 144 | 149 | 49 | 49 |
| Distinct headline or fallback text | 145 | 148 | 49 | 48 |
| Same-day repeated narratives | 8 | 12 | 1 | 1 |
| Same-day repeated subjects | 0 | 0 | 0 | 0 |
| Did You Know? | 88 | 83 | 26 | 26 |
| Behind the Numbers | 60 | 46 | 24 | 19 |
| Beyond the Scorecard | 2 | 21 | 0 | 5 |
| Advanced under one common topic definition | 2 | 21 | 1 | 5 |

Both versions shared 91 of 150 benchmark subjects on the same day and
35 of 50 holdout subjects. The blind decks contain 227 and 71 distinct
displays respectively. Restricting to the 28 fully native pairs preserves
the direction of the benchmark results. Exact fixture slots increase from
22 to 30, advanced slots from 2 to 21, women's slots fall from 49 to 44 and
same-day narrative repeats increase from 8 to 12.

An evidence pass requires dated summary text, resolvable match references
and eligible completion dates. The runner checks every eligible entry,
including nested match and comparison identifiers where supplied.
Detailed statistical reconciliation targets the selected core and ranks.
It does not certify every sentence, alternative angle, peer hidden behind
an aggregate, or a claim to world-record status. Record flags were backed
by reconstructed rank-one pools or an explicit checked model sample.
The wording screen also flagged the earlier model's “next largest swing”.
This is an in-match comparison, with no claim of an archive record. Treat
it as a wording review item. Absence of detected leakage is limited to the
checks described above.

### Concentration and relevance

Repeated narratives count extra daily slots after grouping individual
batting angles and partnership variants under common labels. This catches
some repetition across topic names, not semantic paraphrases. Concentration
uses the sum of squared shares (HHI, 0–1). Player counts cover only slots
with a primary identifier. Pairs and team headlines are underrepresented.
Competition labels may include individual tours.

| Measure | Earlier 30 | Current 30 | Earlier 10 | Current 10 |
| --- | ---: | ---: | ---: | ---: |
| Unique primary players / covered slots | 66/74 | 78/81 | 22/23 | 26/27 |
| Most slots for one primary player | 4 | 2 | 2 | 2 |
| Player HHI | .0179 | .0133 | .0473 | .0398 |
| Unique competition labels | 79 | 75 | 40 | 35 |
| Largest competition count | 10 | 10 | 3 | 3 |
| Competition HHI | .0212 | .0236 | .0288 | .0336 |

Fixture specificity improved within dates that already had suitable
history. The number of dates with no exact fixture story was unchanged.
All three benchmark domestic long-format dates missed the exact pairing.
The holdout misses included the associate, women's ODI and both T20I
strata. The four single-start dates all produced at least one current
exact-pair story. A full slate can mask thin relevant coverage. No selected
current slot was a standalone linked-story candidate. The benchmark pool
included four losing-century combinations and 34 haul contrasts. The
holdout included nine haul contrasts. These routes lack enough selected
examples for a claim about their editorial quality.

### Score saturation

| Editorial measure | Earlier 30 | Current 30 | Earlier 10 | Current 10 |
| --- | ---: | ---: | ---: | ---: |
| Eligible median / p95 | 64 / 70 | 64 / 70 | 64 / 69 | 64 / 70 |
| Selected min / mean / median / p95 / max | 66 / 85.33 / 87 / 96 / 100 | 69 / 87.39 / 88 / 96 / 100 | 69 / 85.80 / 86 / 96 / 98 | 71 / 87.30 / 88 / 95 / 96 |
| Maximum surprise | 70 | 72 | 22 | 20 |
| Maximum significance | 111 | 106 | 35 | 39 |
| Maximum storytelling | 113 | 112 | 35 | 39 |
| Maximum relevance | 23 | 31 | 6 | 7 |
| Maximum simplicity | 91 | 113 | 31 | 36 |
| Maximum on all five | 11 | 11 | 1 | 2 |
| At least 95 overall | 15 | 15 | 4 | 3 |
| Exactly 100 overall | 1 | 1 | 0 | 0 |
| Selection utility over 100 | 1 | 2 | 0 | 0 |

The five dimensions share triggers. A verified record or top 0.5% tail
in a sufficiently large pool can maximize both surprise and significance.
Certain combinations or strong duels also satisfy narrative criteria.
Storytelling reaches its ceiling on a binary trigger, and summaries of
24 words or fewer receive full simplicity. A scheduled pair completes
the five. Selection then concentrates these outcomes. Only 18 of 185,380
current benchmark candidates maxed all five, but 11 reached the 150 slots.
Seven were individual scores, two were matchups, one a losing score and
one a multi-century match. All had the matchup flag. Storytelling alone
maxed on 171,781 eligible entries. It has limited power to discriminate.
Reliability, timing and visual value still distinguish five-axis maxima.
Selection utility also includes mix bonuses and repeat costs and can
exceed 100. None of these scores estimates a human rating.

### Funnel and performance

| Measure | Earlier 30 | Current 30 | Earlier 10 | Current 10 |
| --- | ---: | ---: | ---: | ---: |
| Candidates offered | 817,613 | 818,400 | 351,810 | 352,050 |
| Below editorial floor | 499,663 | 632,630 | 216,923 | 273,205 |
| Missing or inconsistent evidence | 180 | 390 | 60 | 130 |
| Eligible | 317,770 | 185,380 | 134,827 | 78,715 |
| Eligible advanced, common topics | 373 | 1,128 | 132 | 368 |
| Seconds per date, median / p95 | 10.49 / 15.48 | 10.43 / 15.63 | 14.89 / 18.03 | 15.62 / 18.22 |
| Peak MiB per process, median / max | 231 / 277 | 275 / 328 | 268 / 311 | 343 / 367 |

The largest change is batting-share eligibility, down from 187,139 to
54,022 benchmark entries. Earlier copy containing any percentage could
earn high-share credit. The floor amplifies that shortcut. The largest
current benchmark rejection groups were partnerships (261,672), batting
share (171,271) and wicket clusters (170,070). Topic and reason counts
are separate marginals. Earlier generator filters are outside this funnel.

Of 1,128 current eligible advanced proposals, 879 lost to another angle,
223 appeared in the explorer, five missed capacity and 21 were picked.
The holdout split was 275, 84, four and five out of 368. Every current
advanced pick used impact above expected. No turning-point, phase-par or
repeat-pattern story won a current slot. The earlier version classified a
repeat pattern as a comparison, which explains the holdout difference
between series and common-topic counts. Timing covers the shortlist call,
including the pool capture, before gzip output. Memory is peak process
working set through that call. Concurrent jobs and file caching limit
precision. There is no clear speed advantage and memory rose in both sets.

## Next decisions

1. Complete the blind review before any calibration. Compare paired
   ratings by day, separately reporting missing answers, obvious stories,
   misleading claims and factual objections. Keep partial reviews separate.
2. Investigate why 12 dates lack exact-pair coverage, especially associate
   and women's fixtures. Test abstaining from thin recommendations and
   inspect the increased evidence holds before lowering any threshold.
3. Validate the lead-choice advantage and overlapping score triggers
   against the ratings. Examine competing advanced angles and narrative
   repetition on consecutive days. Use newly reserved dates for changes.
4. Preserve dated archive and schedule snapshots for prospective testing,
   extend independent scorecard coverage, and profile memory on growing
   historical pools. Continue holding current milestone claims until the
   data catches up.

Verification included 367 passing tests and 59 optional skips out of 426,
including disabled Spark and separate historical-data integrations among
the skips. Both offline decks loaded in desktop and mobile Edge with all
eight options, unmarked controls, usable navigation and no scores in the
card payload. No owner approval, rating, schedule or post was created.
