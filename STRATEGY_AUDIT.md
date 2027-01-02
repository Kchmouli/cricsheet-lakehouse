# Strategy reporting audit before implementation

The benchmark is the local W5.1 campaign (ten decks, 22 images).
The working tree also contains the earlier uncommitted V4 and V5 work.

* strategic_projects orchestrates cross-league analytics but its report
  prose includes fixed IPL periods and example-specific numerical claims.
  gold_team_match_phase already stores legal balls, charged runs, team
  runs, wickets, boundary events, dots, actual phase intervals and completion.
  gold_team_match_outcome and mart_matches provide opponent and result context.
* wpl_cards.load checks catalog hashes, scheduled fixtures and completed
  editions. Those constraints belong to its WPL adapter. Its deck list,
  opener and profile subjects are selected in advance. story_findings and
  story_v5 derive rates, trends, title alignment and additive contributions.
  Hand-set weights and subject branches limit competition between angles.
* story_refinement selects on series length, signs, labels and specific
  metric strings. Some hooks and follow-ups assume fixed card positions.
  Its repetition check compares literal text after generation. Chart
  primitives, branded frames, media grouping, replay and decision hashing
  are reusable. Existing archive tests verify outcomes, phase runs, balls
  and dots but do not independently reconstruct every published comparison.

## Priorities

1. Separate team differential from charged economy, expose denominators,
   distinguish missing phases and refuse unsupported historical definitions.
2. Rank findings across each team's league evidence and retain alternatives,
   context and uncertainty. Keep descriptive observations separate from intent.
3. Add accessible league matrices, rank movement and paired-variable views,
   check the rendered output, and compare with the unchanged reviewed inputs.
4. Keep research reports separate from owner decisions. Do not silently
   replace an existing immutable export or infer player roles from names.
