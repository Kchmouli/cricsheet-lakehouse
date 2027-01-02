# Daily launch checklist

## WPL 2027 campaign

Use the [production review](CAMPAIGN_LIBRARY.md) and the ZIP's
`proposed-calendar.json` for the 1–13 January proposal. Check the IST
date and the owner's existing decisions before considering a post.
Leave elapsed dates for owner review. Do not backfill automatically.
Only one primary is proposed per day. The seven 3–9 January entries in
`data/social/launch-plan.json` are displaced alternatives. Its readiness
panel still describes the original inventory.

The offline campaign is a prepared review snapshot. Recheck the exact local
draft, evidence and current dependencies before use. The following daily
generation guidance applies to new daily drafts.

## Optional local A2 graphics

Append `--brand-dir "<path to extracted A2.2 pack>"` to a local `social`,
`context`, `preview`, `calendar` (with `--cards`), `series`, `turning_point` or
`on_demand critical` (`critical_draft`) export.
Use a new output directory. For turning_point, omit the custom `--brand`
label when selecting the pack. For a persistent default, put the absolute pack path on
one line in the ignored file `data/brand-dir.txt` and run from the project root.
An explicit directory takes precedence. With neither setting the original style applies.

Keep the local `.a2-images` file with its PNGs. Review uses matching image
hashes to identify branded exports. The artwork date says when the image
changed. Check the evidence separately for match coverage.

To request a revision, choose X or Instagram and open the draft. Expand
**Request a change or a new post**, choose a revision or a new post, describe
the change, then **Copy request** and paste it into chat or Dot. This step
does not start generation, record approval or publish anything.

Use only trusted local packs. Keep brand-tokens.json, brand.css, fonts and
logos together outside Git. The browser loads embedded assets and checks
layout before each screenshot. Discard partial output after a failed run.
Review each PNG, caption and evidence together. Regenerated graphics require
fresh owner review before use.

## Identity and access

- Choose a name and check availability directly with Gmail, X and Instagram.
  Keep the login mailbox private. Use a separate public contact if needed.
- The owner creates the accounts, confirms recovery methods, enables
  two-step verification and stores backup codes privately. Keep credentials
  and account recovery outside the repository and assistant conversations.
- Use the same display name and recognizable avatar on both platforms.
  Suggested bio follows.

> Cricket stories from ball-by-ball data. Men's and women's cricket, from
> international matches to domestic leagues. Independent analysis.

## Historical evidence before approval

Run the read-only check on an existing local export for each platform.

    python -m cricsheet_lakehouse.approval data/social/kohli-carousel x check

The read-only check reports the platform decision and export version.
Exit code 2 means validation failed, the export changed since review,
or the same export was already recorded as published on this platform.
Read all JSON blockers together. Missing or unreadable draft files and
unreadable logs may produce a command error instead. A missing log
means pending. A successful check never grants permission to post.
Only the owner can approve a version or publish it.

When the owner records publication, the local log also stores a fingerprint
per structured claim. Check and approval warn about matching claims on the
same platform even after caption or graphic changes. A thread counts once
if any slide overlaps. Match cards compare match, mode and player. Recaps
compare leads. This is advisory. Changed statistics or rewritten evidence
may escape detection. Earlier publications without fingerprints require
manual comparison. Exact duplicate exports remain blocked.

Use instagram for the other caption. Cricsheet remains the delivery
source. If publication lags, use only a dated historical snapshot that
passes replay. The latest catalog date is informational. A global HOLD
still applies to current claims. A fixture preview needs a separate
fixture and lineup check. Never imply a dated sample includes delayed games.

The owner workflow replays archived match cards or scheduled preview
evidence before approval and when logging publication. It checks captions,
image structure and the evidence date against local archives and the catalog.
Unsupported exports, missing sources, changed statistics and undated claims
stop the check. Review wording warnings, chart contents and any external
scorecard discrepancies manually. Repeat the check before posting.
Only the owner can decide on each platform. No command posts anything.

## Proposed launch gate

- The original launch rehearsal targeted 3 January 2027. Do not
  announce a daily cadence until both accounts and the owner review flow
  have been tested. No automatic posting is configured.
- Plan fixture dates and topics ahead. Generate insights, captions and
  graphics only on the intended posting day or the day before, in IST.
  Only prepare earlier when the owner explicitly identifies an absence.
  Pass --away-date YYYY-MM-DD once per unavailable posting date.
  Intervening dates stay deferred. No standing reserve quota applies.
- Before generation refresh the local catalog and archives, run the
  [freshness check](OPERATIONS.md#editorial-freshness), check the
  latest available match date, and confirm official fixtures and squads.
  The historical cutoff excludes the generation day. Label the data
  cutoff and avoid live claims. Recheck changing details before posting.
  If the data is stale or the fixture changes, hold or regenerate.
- Review the final image and platform text. Require separate owner decisions
  for X and Instagram. The owner posts manually and records the reference.
  Never treat a missed approval deadline as approval.
- Treat previous rehearsal exports as examples. Regenerate when due.

## Rehearsal on 26 December 2026

The 30-day fixture-only simulation starting 27 December produced a
candidate on 29 dates. January 25 had no request. The rehearsal used
a fixed historical cutoff. Fixtures can change. These are candidate
counts, not verified or approved publication plans. The generated
reserve pack includes seven backup examples of one type. Rotate them
with other subjects rather than running that template every day.

## Optional weekly inventory

Create a local `data/social/launch-plan.json` with a start date, a map
of dates to draft folders, and an ordered reserve list. Paths are relative
to the review root. This abbreviated example leaves six dates unassigned.

```json
{
  "start": "2027-01-03",
  "days": {"2027-01-03": "launch-week/2027-01-03-1"},
  "reserves": ["launch-kit/1415755", "launch-kit/1442673", "launch-kit/1473490"]
}
```

Run **Open Review.cmd** after changes (it runs `cricsheet_lakehouse.review --check --ideas data/fixture-week.json`
and automatically advances the Ideas date to tomorrow once today's shortlist is saved in `data/idea-history/`).
Click any listed draft to inspect its captions and images. The launch table always covers the entire plan.
Only current per-platform approvals count. Repeated story IDs or reserve
match IDs count once in plan order. Missing, date-mismatched, published
or over-budget drafts do not count. The text check is conservative and
cannot replace the platform composer. Review source coverage, account
access and actual fixtures separately. No publication is authorized
by inventory counts.

## Player archive cards

Use the local catalog and a matching ZIP. Supply one exact Cricsheet
player name per distinct match ID in order. Choose a new output directory.

    python -m cricsheet_lakehouse.turning_point 656475 885959 --players "bat:BRM Taylor" "dots:CJ Chibhabha" --archive path/to/source.zip --out data/social/example-moments

Requires Playwright and Edge. Batting compares the first and last 20
balls faced in ODIs or 10 in T20s, excluding wides and counting only
runs off the bat. Overlapping windows are rejected. Bowling takes the
earliest longest sequence of that bowler's deliveries with zero team
runs, including across spells. Extras break the sequence. Super overs
are excluded. Evidence positions are one-based over and delivery
indices including extras. Review the gallery and obtain separate
platform approvals before posting.

### Ten balls without a four or six

Use the running:name selector with an exact source name for ODIs or T20s.
The value is the highest total in ten consecutive balls faced by one
batter with only 0, 1, 2 or 3 runs off the bat on each ball. A batter
score of four or more breaks the sequence, even if it was all run.
Wides are omitted. No-balls count as balls faced and extras add nothing.
The ten balls can span overs and changes of strike. Ties use the earliest
stretch. The graphic highlights twos and threes.

Each qualifying innings contributes one maximum to the comparison pool,
including zero. Innings without a qualifying stretch are excluded.
Longer innings offer more chances to find a stretch. This measure describes
scoring patterns and cannot establish running speed or who called a run.

## Rank matchup performances

    python -m cricsheet_lakehouse.scout India Zimbabwe --format ODI --gender male --archive path/to/source.zip

Repeat --archive as needed. Use --player "BRM Taylor" to filter by exact
source name after calculating the full comparison pool. Use --limit
to change the default five results. Pass a result's match_id and pick
to the player archive card command above.

The read-only report counts catalog matches and the subset with batter
pressure records. It checks archive hashes and skips super overs.
For each batting innings with two complete windows, value is last-window
runs minus first-window runs. Each bowler contributes their longest
scoreless sequence per innings, including zero. Within each metric,
equal_or_higher divided by eligible_innings measures how often a result
at least that large occurred. Only positive values at or below a 10%
frequency qualify. Rarest first, then match ID, mode and name, with
one result per match. Small pools may return nothing. This is an
editorial filter within the available sample, not an all-time record
or a prediction. Check coverage and repeat topics before drafting.

## Weekly recommendations

    python -m cricsheet_lakehouse.story_week data/launch-week-requests.json data/social/launch-plan.json --archive path/to/source.zip

Repeat --archive for additional ZIPs. The JSON report uses seven days
from the plan start. Scouting runs only for today, tomorrow and explicit
away dates within that plan. Later dates are deferred without analysis.
Historical comparisons include only matches before the generation day. It reads local fixture
requests for six-ball ODI and T20 matchups, separating gender, level
and club competition. International fixtures use all head-to-head events.
Check fixture dates independently before using a recommendation.

Each day's suggestion favors fresh results within a matchup, rotating
the three metrics when possible, then rarity. Exact player names and
match IDs cannot recur among suggestions. Numeric match folders in the
plan, reserves or any owner decision on either platform are excluded.
Other folder names cannot identify a historical match. The ledger_present
flag indicates whether the local history file exists. Existing drafts are
shown as fallbacks without checking approval. No scheduling or publishing.

## Validate weekly cards

    python -m cricsheet_lakehouse.validate_week data/social/weekly-suggestions.json --archive path/to/source.zip

Repeat --archive for all relevant sources. Render player picks under
weekly-alternates/<match_id> beside the JSON or supply --alternates.
Fallbacks must be single-card T20 reversals in their numeric match folders.

The read-only command skips deferred and past slots, replays evidence
against catalog hashes, independently counts player windows, scoreless
sequences, rarity ties and T20 score changes, and checks exported captions
and portrait PNG integrity. Exact template changes require new exports.
Each passing or warning result identifies the checked version. Rerun after edits.

The exit code is the highest severity. PASS (0) means ready for review.
WARNING (1) flags specific wording patterns for manual review. FAIL (2)
means hold the affected card. Invalid command inputs also exit 2. A fully skipped plan exits 1.
The weekly report is informational. The owner workflow checks each export separately. Confirm fixtures,
external scorecards, wording, image content and layout manually before
separate owner decisions for X and Instagram.
