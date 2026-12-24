---
name: decision
description: Record a design decision in docs/DECISIONS.md with an id, the choice, the reason and the rejected alternative. Use only for a choice that a later session might undo by mistake, or that affects the fairness of the results.
---
0. Check that the choice belongs in the log. Log a choice only if a later session might undo it by mistake, or if it affects the fairness of the results. Everything else goes in the code, a config comment or the milestone plan. If a test already enforces the choice, it needs no entry.
1. Read docs/DECISIONS.md. Find the highest id (D-NNN). Check that the new decision does not contradict an existing one. If it does, ask Eric before going on.
2. Append one entry in this format:

   `- **D-NNN** (YYYY-MM-DD, M<n>) <choice>. Why: <one line>. Rejected: <alternative> because <one line>.`

3. Write in plain project voice. State accurately whether Eric directed the choice or approved a proposal.
4. If the decision changes a config default, a contract in src/percolate/types.py, or a section of docs/PROJECT_CONTEXT.md, say so in the entry and update that place too (contract changes: main session only).
