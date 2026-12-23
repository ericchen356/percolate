# Design decisions

Format: `- **D-NNN** (date, milestone) <choice>. Why: <reason>. Rejected: <alternative> because <reason>.`
Use the `/decision` skill to add one. Keep them consistent with docs/PROJECT_CONTEXT.md.

- **D-001** (2026-12-23, setup) The judge and monitor generator use the Anthropic SDK: a small fast model for the judge and a larger model for escalation, names set in `configs/default.yaml`, key in `ANTHROPIC_API_KEY`. Why: one SDK, structured output, cheap batch calls. Rejected: several SDKs because results would not be comparable across runs.
- **D-002** (2026-12-23, setup) Default embedder `intfloat/e5-small-v2` (384-d, query/passage prefixes) and cross-encoder `cross-encoder/ms-marco-MiniLM-L-6-v2`, both set in config. Why: small, CPU-friendly, asymmetric. The source-checker confirms there is no clearly better small model in M2. Rejected: API embeddings because cost and latency would hide the mechanism.
- **D-003** (2026-12-23, setup) Add `clock.py`, `ids.py`, `types.py` and `fakes.py` to the §13 layout. Why: one place each for time, IDs, contracts and fakes, so checks can enforce them and tracks can work in parallel. Rejected: putting types in each module because tracks would drift apart.
- **D-004** (2026-12-23, setup) Parallel work uses manual git worktrees on `track/<name>` branches; only the main session edits `types.py` and `config.py`. Why: the branch name lets `check.sh` guard the contracts. Rejected: parallel sessions from M0 because there are no contracts or checks yet.
- **D-005** (2026-12-23, setup) A tiny hand-labelled fixture (~300 events, 60 monitors) is the default verification target; the 2k-monitor CC-NEWS slice is for experiments. Why: a full replay in < 30 s keeps the agent loop fast. Rejected: verifying on the full slice because each check would take minutes.
- **D-006** (2026-12-23, setup) Tooling: `uv`, `ruff` (format + lint), `pyright` (basic mode), `pytest` with `pytest-socket` and a `slow` marker, `typer` for the `percolate` CLI. Why: fast, standard, easy for hooks to run. Rejected: mypy because pyright is faster for the Stop hook.
