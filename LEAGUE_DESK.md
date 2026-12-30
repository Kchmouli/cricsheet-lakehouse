# Tournament desk

## Multi-league update

The local desk now tracks both New Zealand Super Smash competitions alongside
BBL and the SA20 preview. The [men's archive](https://archive.nzc.nz/Events/Super_Smash_2026-27.html)
and [women's archive](https://archive.nzc.nz/Events/Womens_Super_Smash_2026-27.html)
provided six results each and three fixtures each for 2 January. The 30 December
observations were transcribed manually. The men's ladder reconciled across all
six sides. The available women's table showed only round one. The desk
calculates provisional standings from six sets of match awards, including
three bonuses, and the [NZC tie-break rules](https://archive.nzc.nz/Events/Tables/Womens_Super_Smash_2026-27.html).
The [round-two report](https://www.nzc.nz/firebirds-go-to-mo-town/) corroborates
the leader. See data/tournaments/SuperSmash.md.

Place full authorized snapshots in an input-only directory. Use one JSON file
per provider revision. Write unfinished files with a .tmp extension, then
rename them when complete. The import runs in filename order in one SQLite
transaction. An invalid file rolls back the whole batch. Repeating the
same inputs leaves the evidence store unchanged.

```powershell
python -m cricsheet_lakehouse.league_desk --inbox data/tournaments/inbox
python -m cricsheet_lakehouse.league_desk --probe added-30
```

The optional probe runs after rendering. It compares known completed club
fixtures with public HTTPS result sources and winners against the local
catalog. It also checks the Cricsheet feed for changes. A successful probe
writes data/tournaments/probe.json. HOLD exits with code 1. A failed download
can leave an older report in place, so check the timestamp. On 30 December
eight results matched and 21 were missing across 29 fixtures. All 269 feed
records were unchanged. Follow [operations](OPERATIONS.md) for actual
ingestion. This command never schedules jobs or advances the catalog.

For an ordinary league with equal innings quotas and no bonus points, add
`"standard_table":{"legal_balls":120,"win_points":4}` beside the table.
The check expects standard decisions, six-ball overs and three-decimal NRR,
with ranking by points, wins and NRR. All-out sides use their full quota.
Exclude adjusted games and ties from this policy. The
dashboard scoring-rate comparisons still use legal balls actually faced.

For reconstructed standings omit table, set calculated_table to true,
and specify standard_table. For the NZC women's format add max_win_bonus
of 1 and head_to_head set to true inside standard_table. Supply an explicit
winner_bonus of 0 or 1 and card_source on every final. When points and
wins are level, head-to-head wins precede NRR if the tied sides have
played equal numbers of games within their group. Recheck against the
organizer before use. Other bonus structures require separate rules.

For partial observations put selected inside an innings and card_source
on the match. A synthetic example follows.

```json
{"selected":{"bat":{"label":"A Player","figures":[42,30]},
             "bowl":{"label":"B Player","figures":[24,17,2]}}}
```

Batting uses runs and balls faced. Bowling uses legal balls, runs charged
and credited wickets. Add a verified registry id to either entry when known.
Unresolved source labels remain local to that innings. Complete cards
supersede observations. The desk compares mapped runs and bowling figures
on replacement. Balls faced remain unverified by that comparison. Partial
figures never supply player rankings. Input preparation is manual. The inbox
handles validation, revision storage, comparison and rendering.

## 30 December 2026 audit

The [existing daily task](OPERATIONS.md) refreshed at 09:44 IST. A second
read-only added-2 probe found 23 unchanged matches and zero additions,
conflicts or revisions. The wider added-30 probe also returned 269 unchanged
files. The [published inventory](https://cricsheet.org/matches/)
showed 23,661 games including the known void fixture and 670 BBL matches,
consistent with the local totals. Latest locally verified start was 21 December.
The recent feed gives no evidence of a failed import. A matching inventory
does not independently verify every latest start or every source revision.

The club drill-down in data/tournaments/index.html uses all 57 club groups
from the existing strategic coverage export. The 2,553 season profiles across
all levels include 201 partial historical and six in progress. The 89 international
games with no competition name stay outside that export. An archive date alone
cannot establish a missing match. BBL has nine confirmed missing games.
The Super Smash update above adds twelve confirmed gaps. Other clubs
need independent schedules before making that claim. The
[SA20 announcement](https://betway-sa20-newsroom.prezly.com/sunrisers-eastern-cape-and-pretoria-capitals-set-for-season-4-final-rematch-as-betway-sa20-season-5-fixtures-are-announced)
confirms a 17 January opener. The pilot includes that fixture only.

## Provider decision

| Source | Evidence and coverage | Cost and limitations |
| --- | --- | --- |
| [Cricsheet](https://cricsheet.org/downloads/) | Tested ZIP downloads, archive revisions, player registry and deliveries. Historical authority. | Free, delayed. Observe attribution and source licence. No full future schedule or live ladder. |
| [Cricket Australia](https://www.cricket.com.au/matches/series/CA:4691/kfc-big-bash-league-2026-27) and league announcements | Manually checked fixtures and standings. Public match centres can carry squads, results and cards. Distinct cached views differed in freshness. | Free viewing. No automated extraction, bulk retention or redistribution grant assumed. |
| [CricketData](https://cricketdata.org/pricing/) | [Live scores](https://cricketdata.org/live-cricket-score-api/), match IDs and score objects. Provider reports manual input and minutes of delay. Verify player IDs, historical depth, fantasy/ball access, standings and squads per league. | Advertised 100 calls/day free, paid from $5.99/month. Adapter tested with a simulated response only. |
| [Sportmonks](https://www.sportmonks.com/cricket-api/plans-pricing/) | Advertises BBL fixtures, live results, standings, lineups, player statistics, full cards, deliveries and history back to 2005/06. Confirm squad coverage and stable IDs. | From €29/month, 2,000 calls/hour/endpoint. Paid option only after a measured trial. |
| [API Cricket](https://www.api-cricket.com/) | Advertises fixtures, live results, standings, teams and head-to-head. Verify card depth, squads, player IDs, delivery and archive coverage. | From $29/month. Check exact request quota and competition list before evaluation. |
| Local structured summaries | Exercised on BBL results and SA20 opener. Store independently transcribed facts and references only where allowed. | No API cost. Requires human checking and repeat updates. |

No commercial API account or purchase. Prices are advertised. Actual latency
from completion to first availability, revision rates, uptime and player-ID
accuracy are unmeasured. For a future trial, log completion times and first
successful observations across a full round, then compare cards to later
Cricsheet revisions. Start with one request after each match day. Confirm
local retention, derivative analytics, public social use, attribution and
redistribution separately in writing before using provider content externally.
Keep provider credentials, raw responses, mappings and populated exports private.

## Operation

Use the populated local catalog and existing strategic CSV exports. Run after
the normal daily refresh and strategic rebuild. The desk has no scheduler.
Use a separate input file per provider and season. Example synthetic input:

```json
{"provider":"manual","source":"example-season","revision":"1",
 "competition":"Example League","season":"2026","gender":"female","format":"T20",
 "retrieved":"2026-12-30T12:00:00Z","rights":"local-retention-confirmed",
 "matches":[{"id":"1","date":"2026-12-29","teams":["A","B"],"status":"final",
 "winner":"A","method":"standard","innings":[
 {"team":"A","runs":142,"balls":120,"wickets":6},
 {"team":"B","runs":139,"balls":120,"wickets":8}]}]}
```

```powershell
python -m cricsheet_lakehouse.freshness --probe added-2
python -m cricsheet_lakehouse.league_desk --import-file data/tournaments/bbl.json
python -m cricsheet_lakehouse.league_desk --import-file data/tournaments/sa.json
python -m cricsheet_lakehouse.league_desk --import-file data/tournaments/bbl-cards.json
python -m cricsheet_lakehouse.league_desk --as-of 2026-12-30T21:05:00+05:30
python -m unittest discover -s tests -p test_league_desk.py
```

Open data/tournaments/index.html locally. Explicit --as-of renders go to
a separate replay file named by UTC timestamp. They leave the live page
unchanged. The pilot inputs are private. The earlier example replay
precedes the supplemental player revision and should show eight cards.
For a new source supply your own permitted JSON using the example. The rights
field is an operator assertion for local retention, never a licence grant.
Optional CricketData retrieval uses --cricketdata with --import-file and
CRICKETDATA_KEY in the environment. Supply exact external match IDs, date,
team names and a new revision, omitting innings. Only page zero and final
results with explicit winners are supported. No polling or retries on failure.

* Supply full snapshots. A stable provider/source pair identifies one edition.
  Each unique revision preserves the input JSON and digest in evidence.sqlite.
  Repeating identical input is safe. Changed content requires a new revision.
  Timestamps require offsets. Optional completed is an instant, date is the
  fixture calendar date. Unknown completion time stays missing. Historical
  selection filters supplementary observations only. The current catalog and
  strategic exports are later revisions. Preserve copies for exact replay.
* Optional aliases maps each of competition, season, team, player, venue,
  match, innings and delivery to external-to-canonical dictionaries. No fuzzy
  matching. Scope includes competition, season, gender and format. Match date
  and unordered pair must resolve uniquely. Repeated same-day pairs need
  manual resolution. Innings order matters. Optional players maps registry ID
  to runs and requires extras. Bowling maps ID to legal balls, runs conceded
  and wickets as an array. Deliveries map zero-based over and one-based event
  ordinal (including illegals) to batter ID, bowler ID and total as an array.
  Matching aggregates alone cannot verify dismissal types or every ball field.
* Player revisions set retrieved to the new observation and results_observed
  to the original result timestamp. This preserves standings expiry. Include
  card_source and any card_note on the match. Use registry IDs. Verify the
  team, date and player manually before importing. Registry presence alone
  cannot confirm the correct namesake. Each bowling innings needs uncharged
  (runs outside bowler figures) and other_wickets (dismissals without bowler
  credit). Verify both independently. Retired out and run out count towards
  team wickets. Do not count retired hurt. A missing credited wicket needs
  a source check rather than an adjustment to other_wickets.
* The desk checks runs plus extras, legal balls, runs conceded, wickets and
  cross-team ID collisions. Combined player totals require both sides' entries
  in every supplied final. These are runs and bowling figures only. Batting
  averages, balls faced and dismissal analyses need additional evidence.
  Provisional player totals remain isolated from milestones and Gold.
* Optional private data/tournaments/provider-aliases.json maps exact provider
  labels to their canonical spelling before selecting revisions. Use only for
  verified duplicate labels with the same source, such as the pilot's encoding
  variant. Preserve that file alongside evidence.sqlite for replay.
* Scheduled rows omit winner and innings. Finals may omit innings. Table rows
  are ordered arrays of team, played, wins, points and official NRR. Set
  two_point_league only for two points per win without ties or deductions.
  Counts are checked against results. Official NRR is imported. Never use
  observed scoring rates as official NRR. Mark standard matches explicitly.
* Preview uses earlier meetings and prior records. Active mode adds form,
  standings, innings comparisons and sample-scoped strategic breakdowns.
  Finished snapshots use finished=true and final_id to identify a final and
  report the maximum supplied innings. Season completeness still requires
  external verification. Squad changes, player transformations and venue
  adjustments require separate verified inputs. No automatic selection of
  players, claims of records or promotions into daily picks.
* A refresh reads the catalog again. Cricsheet takes precedence once linked.
  Conflicts hold the source view for review. Providers have separate views,
  never summed. A missing result, stale scheduled row, contradiction or
  observation older than 24 hours can hold comparisons. An omitted fixture
  unknown to every input cannot be detected. Re-render to apply expiry.
  The desk verifies stored snapshot digests and holds comparisons if a
  later snapshot drops a previously observed final, even after another
  refresh. Resolve a corrected date or cancelled game with a reviewed
  replacement source history. Preserve earlier inputs. Disagreement over
  standings for the same set of finals also triggers a hold.
* The desk compares shared fields across every pair of sources. A result-only
  observation cannot verify innings. D/L and DLS both count as rain adjustments
  for standard-match exclusion. No equivalence of target calculations is assumed.
  Every render recomputes T20 phase, opening partnership and dependency rows
  from hash-matched raw files using the existing strategic extractor. Previous
  season wins and archive profiles still depend on the strategic CSV exports.
  The desk does not write back to Gold, change benchmarks, infer continuity,
  authorize milestones or interact with approvals. Only T20 raw verification
  is implemented. The desk expects two regulation innings.
