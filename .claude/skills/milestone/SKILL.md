---
name: milestone
description: Plan and build one Percolate milestone (M0–M4) or one track of it, in slices, with evidence. Run as /milestone M<n> [track <name>].
disable-model-invocation: true
---
Arguments: the milestone (M0–M4) and, for a track session, the track name. Scope for each milestone and track is in docs/AGENT_WORKFLOW.md §5.

1. Orient
   - Read docs/STATUS.md, docs/AGENT_WORKFLOW.md §3–§7, docs/DECISIONS.md.
   - If docs/plans/M<n>.md (or M<n>-<track>.md) exists and is approved, skip to step 4.
   - Read the sections of docs/PROJECT_CONTEXT.md that this milestone depends on (§11–§16 and §19 at least). In the first session of the project, read the whole file.
   - In a track session: run `git fetch && git rebase main` first. Stay inside the track's module set.
2. Resolve open points
   - If a requirement is unclear and a wrong guess is expensive, ask Eric multiple-choice questions. Otherwise pick the option most consistent with the context doc and note it in the plan. Use /decision if it meets that skill's rule.
   - Use the source-checker subagent for any outside fact the plan depends on.
3. Plan
   - Write docs/plans/M<n>[-<track>].md with: goal; context doc sections it depends on; files to create or change; slices in order (one module or one lever each); the check for each slice; risks; decisions made.
   - Stop. Show Eric the plan and wait for approval.
4. Build each slice
   - Write a failing test first where the behavior is clear (for example, IDs, dedup, invariants, metrics).
   - Implement. Keep thresholds and model names in configs/default.yaml.
   - Run `./scripts/check.sh --fast` and the lever that covers the slice.
   - Update the component's entry in docs/COMPONENT_MAP.md.
   - Commit with a Conventional Commits message, for example `feat: <slice> (M<n>)`.
5. Prove
   - Run /prove.
   - Send the plan path and the changed files to the verifier subagent, then to the reviewer subagent. For eval/ work or any chart, also run the eval-auditor subagent.
   - Fix BLOCKING findings only. Re-run the subagent that failed.
6. Record and hand off
   - Log decisions that meet the rule in /decision. Log repeated mistakes in docs/ANTIPATTERNS.md.
   - Run /handoff.
   - Tell Eric: what is done, the evidence (check.sh tail, invariants output, subagent verdicts), what is next, and any contract request for the main session.
