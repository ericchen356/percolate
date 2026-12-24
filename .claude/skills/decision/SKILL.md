---
name: decision
description: Record a design decision in docs/DECISIONS.md with an id, the choice, the reason and the rejected alternative. Use whenever an open design choice is made.
---
1. Read docs/DECISIONS.md. Find the highest id (D-NNN). Check that the new decision does not contradict an existing one. If it does, ask Eric before going on.
2. Append one entry in this format:

   `- **D-NNN** (YYYY-MM-DD, M<n>) <choice>. Why: <one line>. Rejected: <alternative> because <one line>.`

3. Write in plain project voice. State accurately whether Eric directed the choice or approved a proposal.
4. If the decision changes a config default, a contract in src/percolate/types.py, or a section of docs/PROJECT_CONTEXT.md, say so in the entry and update that place too (contract changes: main session only).
