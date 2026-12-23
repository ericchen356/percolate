# Status

- **Milestone:** M0 Harness, not started. Plan file: none yet (`docs/plans/M0.md`).
- **Done:** design docs, CLAUDE.md, .claude/ setup (agents, skills, rules, hooks), scripts/check.sh.
- **In progress:** nothing.
- **Next:** run `/milestone M0`. Scope and exit check: `docs/AGENT_WORKFLOW.md` §3 and §5. Also in M0: pytest `addopts = "--disable-socket -m 'not live'"` with markers `slow` and `live`; console script `percolate` → `percolate.cli:app`; show Eric `labels.jsonl` before committing it; no real embedding, retrieval or judge logic.
- **How to verify:** `./scripts/check.sh` (passes trivially until pyproject.toml exists).
- **Open questions:** none.
- **Contract requests:** none.
- **Known problems:** feed endpoints and model names in the context doc are not verified yet.
