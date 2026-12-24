# Status

- **Milestone:** M0 Harness, plan written, waiting for Eric's approval: `docs/plans/M0.md`.
- **Done:** design docs, CLAUDE.md, .claude/ setup (agents, skills, rules, hooks), scripts/check.sh.
- **In progress:** nothing.
- **Next:** Eric approves the plan, then build slice 1 in a fresh session with `/milestone M0`. Scope and exit check: `docs/AGENT_WORKFLOW.md` §3 and §5. Also in M0: pytest `addopts = "--disable-socket -m 'not live'"` with markers `slow` and `live`; console script `percolate` → `percolate.cli:app`; show Eric `labels.jsonl` before committing it; no real embedding, retrieval or judge logic.
- **How to verify:** `./scripts/check.sh` (passes trivially until pyproject.toml exists).
- **Open questions:** the three under "For Eric to confirm" in `docs/plans/M0.md`.
- **Contract requests:** none.
- **Known problems:** `check.sh --fast` would run `live` tests, because its `-m` replaces the one in `addopts` (fix in M0 slice 1). CC-NEWS access and the judge models are verified; the other feeds and the embedding models are not.
