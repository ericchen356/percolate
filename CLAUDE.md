# Percolate

Push-based semantic monitoring for agents. Today's web monitors (for example Exa Monitors v2) are scheduled searches: cost grows with monitors × frequency, and most runs find nothing. Percolate **reverses the index**. It stores the standing monitor queries in a vector index, and each crawled change looks up the monitors it matters to: ANN → cross-encoder with a calibrated threshold → story dedup → sent-facts check → LLM judge → alert. Aggregate, negative and broad monitors stay on scheduled pull (the router). The project proves the trade-off against a **fair pull baseline**: cost, latency, recall, and the crossover point.

## Read first
- `docs/STATUS.md`: where the work stands (the SessionStart hook prints it).
- `docs/AGENT_WORKFLOW.md`: sessions, subagents, skills, checks, milestones, parallel tracks.
- `docs/PROJECT_CONTEXT.md`: the full design. Read it in full in the first session. After that, read the sections that `docs/plans/M<n>.md` names.
- `docs/DECISIONS.md` before you make a design choice. Do not contradict a logged decision without asking.

## Commands
- Install: `uv sync`
- All checks: `./scripts/check.sh` (format, lint, types, tests). Fast: `./scripts/check.sh --fast`
- One test file: `uv run pytest tests/path/test_x.py -q`
- End-to-end on the fixture: `uv run percolate replay --fixture tiny --path both --out runs/dev`
- Run checks on a run: `uv run percolate invariants runs/dev`
- Why did X match or miss: `uv run percolate explain <event_id|alert_id|monitor_id> --run runs/dev`
- Push vs pull table: `uv run percolate compare runs/dev`
- Environment check: `uv run percolate doctor`
- Diagram: `uv run python scripts/make_diagram.py`

## Done means evidence
Paste the output of `./scripts/check.sh` and `percolate invariants`, then get a clean report from the `verifier` and `reviewer` subagents. "Tests pass" without output does not count. Full standard: `docs/AGENT_WORKFLOW.md` §3.4.

## Enforced checks (do not work around them)
A hook or test fails when one of these breaks. If one blocks you, fix the code, not the check.
- Wall-clock time only in `src/percolate/clock.py`. Everything else takes a `Clock` (simulated event time).
- `sha256` IDs only from `src/percolate/ids.py`: `event_id = sha256(url + new_hash)`, `alert_id = sha256(monitor_id + story_id + facts_digest)`.
- `push/` and `pull/` do not import each other. Both use the same `Judge`, story dedup and `SentState`.
- Only `eval/` and `tests/` read `labels.jsonl` or `eval.pool`.
- No network in unit tests (`pytest-socket`). Use fakes from `src/percolate/fakes.py` or recorded fixtures.
- No Kafka, Redis, Kubernetes, Celery, or vector-DB servers. numpy or FAISS (D-022) + SQLite + asyncio.
- On a `track/*` branch, `src/percolate/types.py` and `src/percolate/config.py` must match `main`.

## Conventions not visible in the code
- All thresholds, model names, windows and paths go in `configs/default.yaml` (schema in `src/percolate/config.py`). No magic numbers in modules.
- Cache every LLM call on disk, keyed by (model, prompt version, input). No sampling parameters on the judge (D-014): the current models reject them, and the cache gives repeatability.
- Log every pipeline decision to the JSONL ledger with `event_id` / `story_id` / `monitor_id` keys. If `explain` cannot answer "why", a ledger event is missing.
- Report **source delay** and **pipeline latency** separately. Never sum them in a chart.
- Each stage runs alone (CLI entry point) and inside the async pipeline.
- Open design choice: pick one, stay consistent, do not stall. Log it with `/decision` only if a later session might undo it by mistake, or if it affects the fairness of the results.
- Repo docs use plain project voice, with no assistant narration. Credit accurately what Eric directed and what he approved.

## Gotchas
- `tests/fixtures/**/labels.jsonl` is ground truth. Do not edit it to make a test pass (edits ask Eric).
- `data/raw/` is read-only replay input. Slice CC-NEWS into small JSONL files; do not load a whole WARC month in tests.
- The first run downloads the embedding and cross-encoder models. Tests use fakes, so they do not need the models.
- Feed endpoints and formats (Wikimedia EventStreams, GDELT files, CC-NEWS paths) and the current best small models are not verified. Use the `source-checker` subagent before code depends on them.
- The LLM key is `ANTHROPIC_API_KEY` in `.env`. Never print or read `.env`; `percolate doctor` checks that it is set.

## Workflow
- Skills: `/milestone M<n> [track <name>]`, `/prove`, `/decision`, `/handoff`, `/garden`.
- Subagents: `reviewer` (diff vs plan, skips style), `verifier` (runs levers, tries to break it), `eval-auditor` (fairness of push vs pull), `source-checker` (outside facts, with URLs).
- One milestone slice per session. Plan in one context, build in a fresh one. After two failed corrections, `/clear` and write a better prompt.
- If you repeat a mistake that Eric corrects, log it in `docs/ANTIPATTERNS.md`.

## Do not
- Re-propose the rejected ideas in §8 of the context doc.
- Add infrastructure "for scale". Scaling is a discussion topic (§20), not MVP code.
- Push to a remote without asking.
