# Agent workflow: how Claude Code builds Percolate

This file says how to run Claude Code on this repo: which sessions to open, which subagents and skills to use, which checks are enforced, and when to work in parallel. `CLAUDE.md` is the short version. This file is the full design.

The design follows one order, taken from how experienced agent users work (Lauren Tan's pstack, Boris Cherny's setup, Anthropic's Claude Code best practices):

1. **Reliable operation first.** The pipeline runs end to end on a tiny fixture in seconds.
2. **Then context.** Short CLAUDE.md, path-scoped rules, a component map, a status file.
3. **Then evidence.** Every claim of "done" comes with command output from a check that passes or fails.
4. **Parallelism last.** Several sessions only after the checks are reliable and the interfaces are frozen.

---

## 1. The roles

| Role | What it is | Who runs it | Can edit? |
|---|---|---|---|
| **Eric** | Owner. Approves plans, contract changes, merges, anything public. | — | yes |
| **Main session ("chief of staff")** | One Claude Code session on `main`. Owns the contracts, integrates tracks, runs milestones M0–M2 alone. | Eric starts it in the repo root | yes |
| **Track sessions** | One Claude Code session per git worktree on a `track/<name>` branch. Builds one module set against frozen contracts. | Eric starts them from M2 on | yes, inside their module set only |
| **`reviewer` subagent** | Reads the diff against the plan and the context doc. Reports gaps that affect correctness. Skips style. | Any session, at the end of a slice | no (Read, Grep, Glob) |
| **`verifier` subagent** | Runs the levers and the fixture. Tries to break the change. Reports evidence. Did not write the code. | Any session, before "done" | no (adds Bash, still no Edit) |
| **`eval-auditor` subagent** | Checks that the push-vs-pull comparison is fair (§15–16 of the context doc). | Main session, before any number goes into a chart or the README | no |
| **`source-checker` subagent** | Checks external facts at build time: feed endpoints, file formats, library APIs, model names. Returns facts with URLs. | Any session, before code depends on an outside fact | no (Read, WebFetch, WebSearch; Haiku) |

The implementer never grades its own work. The verifier and the reviewer start with a fresh context and see only the diff, the plan and the spec.

---

## 2. Context: what each session reads

| File | Purpose | Loaded |
|---|---|---|
| `CLAUDE.md` | Commands, gotchas, decisions that are not in the code. Under 120 lines. | every session (automatic) |
| `docs/STATUS.md` | Where the work stands: done, in progress, next, open questions. | every session (SessionStart hook prints it) |
| `.claude/rules/*.md` | Rules for one part of the code (eval, judge, pipeline, dashboard). | only when Claude works on matching paths |
| `docs/PROJECT_CONTEXT.md` | The full design. ~8k words. | in full in the first session; after that, only the sections that the plan file names |
| `docs/plans/M<n>.md` | The approved plan for the current milestone, with the sections of the context doc it depends on. | when working on that milestone |
| `docs/COMPONENT_MAP.md` | One entry per component: entry point, how to run it alone, config keys, ledger events, tests, traps. Lauren Tan calls this "materialized memory". | when touching a component |
| `docs/DECISIONS.md` | Numbered design decisions with one-line reasons. | when a design question comes up |
| `docs/ANTIPATTERNS.md` | A log of mistakes that agents repeat. `/garden` turns them into checks. | by `/garden` |

**Session hygiene**

- One milestone slice per session. Run `/handoff`, then `/clear`, between unrelated slices.
- After two failed corrections, stop. Run `/clear` and write one better prompt. Do not try a third correction in the same context.
- Plan in one context, build in a fresh one. The plan file carries the decisions over.

---

## 3. Evidence: the levers and the checks

### 3.1 Levers (CLI commands the agent runs instead of writing ad hoc scripts)

M0 builds these as stubs. Each later milestone makes them real. They are the main way an agent checks its own work.

| Command | What it does | Exit code |
|---|---|---|
| `uv run percolate replay --fixture tiny [--path push\|pull\|pull_gated\|both] [--out runs/<id>]` | Runs the full pipeline on the tiny fixture with the simulated clock. `both` runs all three paths (D-013). Writes `alerts.jsonl`, `ledger.jsonl`, `summary.json`. Finishes in < 30 s on a laptop. | 0 on success |
| `uv run percolate explain <event_id\|alert_id\|monitor_id> [--monitor <id>] --run runs/<id>` | Prints the ledger trace for that key: each stage, score, threshold and verdict. Answers "why did this match?" and "why did this miss?". | 0, or 1 if the key is unknown |
| `uv run percolate compare runs/<a> [runs/<b>] [--search-price X] [--misses]` | Prints the push-vs-pull table: alerts, recall against fixture labels, precision, p50/p95 pipeline latency, source delay, cost per operation. | 0 |
| `uv run percolate invariants runs/<id>` | Checks the run: no duplicate `alert_id`, every alert has a ledger trace, push and pull used the same judge config hash, no alert time earlier than its event time, latency and source delay are both present. | 0 only if all pass |
| `uv run percolate doctor` | Checks the environment: Python version, `ANTHROPIC_API_KEY` present (does not print it), model caches, fixture files, disk cache directory. | 0 if ready |
| `./scripts/check.sh [--fast]` | Format check, lint, type check, tests. `--fast` skips tests marked `slow`. | 0 only if all pass |

### 3.2 The tiny fixture

`tests/fixtures/tiny/` holds about 300 change events (CC-NEWS slices plus a few hand-written edits), 60 monitors of all four types, and `labels.jsonl` with hand-checked (monitor, event) positives. It also holds a few traps: a paraphrase that must match, a typo-only edit that must not alert, two articles about the same story that must give one alert.

The labels are ground truth. Agents must not edit them to make a test pass. Edits to `tests/fixtures/**/labels.jsonl` need Eric's approval (an `ask` permission rule).

### 3.3 What is enforced, and how

Lauren Tan's rule: when an agent makes the same mistake twice, do not add a line to `CLAUDE.md`. Make the mistake impossible or make a check fail. This repo starts with these:

| Rule | Enforced by |
|---|---|
| Code is formatted | `PostToolUse` hook runs `ruff format` + `ruff check --fix` on each edited `.py` file |
| No turn ends with broken code | `Stop` hook runs `scripts/check.sh --fast` if `src/` or `tests/` changed; exit 2 sends Claude back to work |
| No network in unit tests | `pytest-socket` (`--disable-socket` in `addopts`) |
| No wall-clock time in the pipeline | `tests/test_architecture.py`: AST scan fails on `datetime.now`, `datetime.utcnow`, `time.time`, `time.monotonic` outside `src/percolate/clock.py` |
| IDs come from one place | AST test: `hashlib.sha256` is used only in `src/percolate/ids.py` |
| Push and pull share the judge, dedup and state | AST test: `push/` and `pull/` must not import each other, and must not define their own judge. `percolate invariants` checks the judge config hash per run |
| Evaluation cannot leak into the pipeline | AST test: nothing outside `eval/` and `tests/` imports `eval.pool` or reads `labels.jsonl` |
| No banned infrastructure | AST test plus `pyproject.toml` check: no `kafka`, `redis`, `kubernetes`, `celery`, `pinecone`, `qdrant_client`, `weaviate` imports or dependencies |
| Track sessions do not change contracts | `scripts/check.sh` fails on a `track/*` branch if `src/percolate/types.py` or `src/percolate/config.py` differs from `main` |
| Secrets are not read | `deny` rules on `.env` and `.env.*` |
| Raw replay data is not changed | `deny` rules on edits under `data/raw/` |
| Pushes and force pushes | `ask` on `git push`, `deny` on `git push --force` |

Keep this set small. A rule that is only a preference goes back to `CLAUDE.md` or a path rule.

### 3.4 The "done" standard

A slice is done when all of these are true:

1. `./scripts/check.sh` passes (full, not `--fast`). Paste the last lines of the output.
2. `uv run percolate replay --fixture tiny` and `uv run percolate invariants` pass. Paste the summary.
3. The `verifier` subagent reports no blocking problem.
4. The `reviewer` subagent reports no correctness gap against the plan.
5. `docs/STATUS.md`, `docs/COMPONENT_MAP.md` and (if a choice was made) `docs/DECISIONS.md` are updated.

"All tests pass" without the output does not count.

---

## 4. Contracts: what lets tracks work in parallel

Parallel tracks are safe only when they code against fixed interfaces. M0 creates them:

- `src/percolate/types.py`: the dataclasses from §12 of the context doc (`ChangeEvent`, `Monitor`, `Candidate`, `Story`, `Verdict`, `Alert`) and one `Protocol` per stage: `Embedder`, `MonitorIndex`, `Reranker`, `Calibrator`, `StoryClusterer`, `SentState`, `Judge`, `DocIndex`, `Scheduler`, `Ledger`, `Clock`.
- `src/percolate/fakes.py`: a deterministic fake for each protocol (for example a hash-based embedder and a keyword judge), so every module can be tested before the real ones exist.
- `src/percolate/config.py`: the pydantic model of `configs/default.yaml`.
- The ledger event schema: one pydantic model per event type in `src/percolate/ledger.py`.

**Contract changes.** Only the main session edits these files. A track that needs a change writes a short request under "Contract requests" in `docs/STATUS.md` on `main` (through Eric) and keeps working with a local adapter. The main session makes the change, Eric approves it, and the tracks rebase.

---

## 5. Milestones and who runs them

| Milestone | Sessions | Scope (context doc §13, §19) | Exit check |
|---|---|---|---|
| **M0 Harness** | main only | `pyproject.toml`, package skeleton, `clock.py`, `ids.py`, `types.py`, `fakes.py`, config + schema, ledger, tiny fixture, CLI levers (working on fakes), `check.sh`, architecture tests, `COMPONENT_MAP.md` stubs | `percolate replay --fixture tiny --path both` runs end to end on fakes; `check.sh` passes; each enforced rule has a test that fails when the rule breaks |
| **M1 Pull path** | main only | `stream/replay`, `stream/diff`, `monitors/generate`, `push/embed` (shared embedder, D-017), `pull/doc_index`, `pull/cron`, `judge/judge` with disk cache, `monitors/state` | Pull alerts on the tiny fixture, with traces in `explain`; judge cache hit rate 100% on a second run |
| **M2 Push path + E1** | main + 2 tracks | Track `push`: `push/monitor_index`, `rerank`, `calibrate`. Track `eval`: `eval/metrics`, `cost_model`, `report` (E1 table and chart on fixture runs). Main: `push/pipeline` integration, CC-NEWS slice of 2k monitors | `percolate compare` shows push vs pull on the tiny fixture and on the 2k-monitor slice; `eval-auditor` passes; **E1 chart** |
| **M3 Full** | main + up to 3 tracks | Track `stories`: `push/stories`, `push/router`, novelty in `monitors/state`. Track `live`: `stream/adapters/*` (Wikipedia SSE, GDELT, RSS, HN, test site). Track `eval`: `eval/pool`, `sweep`, E2–E6 | Pooled ground truth; crossover chart; one live adapter running for 10 min without errors |
| **M4 Demo** | main + 1 track | Track `dash`: `dashboard/` (Next.js). Main: demo scenes (§18), README, GIF | The Scene 1 script runs from a clean clone with one command |

M0 and M1 stay serial on purpose. Before them, there are no contracts and no checks, so parallel sessions would only produce conflicting guesses.

---

## 6. How one milestone runs (the `/milestone` skill)

1. **Orient.** Read `docs/STATUS.md`, `CLAUDE.md` and the context doc sections for this milestone.
2. **Interview if unclear.** If a requirement is open, ask Eric multiple-choice questions until the plan is complete. Otherwise decide, note it in the plan, and use `/decision` if it meets that skill's rule.
3. **Plan.** Write `docs/plans/M<n>.md`: goal, the context doc sections it depends on, files to create, slices in order, the check for each slice, risks, decisions made. Stop and ask Eric to approve. (Eric can also start the session in Plan mode with Shift+Tab.)
4. **Build in slices.** One slice = one module or one lever. For each slice: write a failing test first where it makes sense, implement, run the check, commit with a message that names the slice.
5. **Prove.** Run `/prove`. Then send the diff to the `verifier` and the `reviewer` subagents, with the plan file path. Fix correctness gaps only. Ignore style findings.
6. **Record.** Update `COMPONENT_MAP.md`, `STATUS.md`, `DECISIONS.md`. Log any repeated mistake in `ANTIPATTERNS.md`.
7. **Hand off.** Run `/handoff`. Tell Eric what is done, with the evidence, and what is next.

Effort: use `/effort high` for `calibrate`, `stories`, `eval/*` and anything about fairness. These are the parts where a quiet mistake changes the result. Use the default effort for adapters, CLI and plumbing.

---

## 7. Running tracks in parallel (M2 on)

```bash
# from the repo root, on main, with check.sh green
git worktree add ../percolate-push  -b track/push
git worktree add ../percolate-eval  -b track/eval
# one terminal tab per worktree, numbered
cd ../percolate-push && claude      # first prompt: "/milestone M2 track push"
cd ../percolate-eval && claude      # first prompt: "/milestone M2 track eval"
```

Rules for tracks:

- A track edits only its module set and its tests (listed in the plan file). It codes against `types.py` and `fakes.py`.
- A track rebases on `main` at the start of each session: `git fetch && git rebase main`.
- A track opens a PR (or asks the main session to merge) only when its `check.sh` passes and its verifier report is clean.
- **Merge order:** contracts first (main), then tracks in the order of the data flow (`push` before `eval`), then integration (main). The main session runs the full `replay` + `invariants` + `compare` after each merge.
- At most 3 tracks at a time. More sessions cost more tokens and more of Eric's review time than they save on a project of this size.
- Gitignored files that a worktree needs (`.env`, model caches) are listed in `.worktreeinclude`. Claude Code copies them into the worktrees that it creates itself; after a manual `git worktree add`, copy `.env` over yourself.

---

## 8. Unattended runs

Use them only after M1, and only for bounded jobs: a parameter sweep, a long replay, a batch of fixture checks. Before a run, answer the five questions from Anthropic's guide:

1. **What does done look like?** A goal (`/goal ...`), a plan file or a failing test.
2. **Can it check itself?** `check.sh`, `invariants`, the `Stop` hook.
3. **What may it touch?** One worktree, one branch, no `git push`.
4. **What stops it?** `--max-turns` or `--max-budget-usd` with `claude -p`.
5. **Who signs off?** Eric reviews the branch before merge.

Example:

```bash
claude -p "Run the E2 sweep in configs/sweeps/e2.yaml, write results to runs/e2/, then run percolate invariants on each run. Reply OK or FAIL with the failing run ids." \
  --allowedTools "Read,Bash(uv run percolate *),Bash(./scripts/check.sh*)" \
  --permission-mode dontAsk --max-turns 40
```

---

## 9. Gardening (the `/garden` skill)

Every few days, or at the end of each milestone:

1. Read `docs/ANTIPATTERNS.md`.
2. For each mistake seen two or more times, propose the smallest deterministic fix: a test, a lint rule, a type, a hook, or a code change that removes the wrong option.
3. Implement the fixes that Eric approves. Delete the matching lines from `CLAUDE.md` and the rules files, because the check now carries them.
4. Remove the fixed entries from the log.

---

## 10. Model and cost settings

- Default model and effort for building. `/effort high` for the parts listed in §6.
- `source-checker` runs on Haiku. Reviewer, verifier and auditor run on the default model.
- The Percolate judge itself (product code, not dev workflow) uses the Anthropic SDK. Models and thresholds live in `configs/default.yaml` (see D-001 in `DECISIONS.md`).
- `/clear` between unrelated tasks. Check `/usage` if a session feels expensive.
