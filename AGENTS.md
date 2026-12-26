# Working agreement

Default to **ECONOMY**. Read [project status](PROJECT_STATUS.md) and check
`git status --short --branch` before development. Follow the current user
request. Treat the roadmap as context, not permission to begin new work.

## Keep each session bounded

- Define the requested outcome and stopping point. For "continue", use the
  last explicitly active task. If work is paused, respect that checkpoint.
- Look up only the relevant files, tests and latest log entry. Trust verified
  evidence until the inputs, code or requirements change. Resolve differences
  against the current checkout before acting.
- Batch related edits and checks. Prefer existing scripts for calculations.
  Filter verbose logs locally and return only actionable findings.
- Use local sources first. Research externally when requested or necessary.
  Prefer a lighter model for routine work when selectable. Never assume a
  model switch occurred. Reserve deeper analysis for risk and uncertainty.
- Follow [test selection](CONTRIBUTING.md). For example, use
  `python -m unittest discover -s tests -p test_explorer.py` for Explorer API
  changes. Run affected integration checks too. Reserve full regression for
  releases, milestones and high-risk changes. Report skips and limitations.
- Preserve user changes, raw archives and validated snapshots. Keep personal
  usage readings, credentials, private paths and populated data out of Git.
- Keep updates concise. At a meaningful checkpoint refresh PROJECT_STATUS.md
  and prepend one short entry to [the log](SESSION_LOG.md). Update
  [the roadmap](ROADMAP.md) only when priorities or milestones change.
  End with results, checks and the next decision or blocker. Stop at scope.

## Working modes

| Request | Behavior |
| --- | --- |
| ECONOMY | Smallest sufficient investigation, implementation and validation. |
| STANDARD | Normal implementation with broader integration checks as needed. |
| DEEP REVIEW | Investigate thoroughly and report prioritized findings with evidence. |
| TEST ONLY | Run relevant checks and report results without editing source. |
| STATUS | Summarize the checkpoint and any drift without making changes. |
| CHECKPOINT | Record verified progress and outstanding work, then stop. |
| BUDGET CHECK | Report available readings, project estimate and uncertainty. No development. |

## Weekly resource guardrails

Use the user's weekly reset, not calendar Monday. When available, compare
weekly usage percentages before and after distinct project sessions. Sum
non-overlapping changes in percentage points within one cycle. Split at
resets. Concurrent work and rounding make these estimates. Never assign
account-wide usage to this project or count missing readings as zero.
If project usage is unknown, say so and keep the task bounded.

At 30 points prioritize essential work. At 45 finish checks and checkpoint.
At 50 pause development until reset unless the user revises the budget.
These are working rules, not a platform quota or background monitor.
Never trade correctness for savings. Keep account logs private.

## Social media approval

Read [DOT_INSTRUCTIONS.md](DOT_INSTRUCTIONS.md) before working on social
drafts. Only the owner may record decisions. Never act as the owner,
automate the confirmation prompt, edit the decision ledger, publish or
schedule posts. This applies to Dot, Codex and delegated tasks.
