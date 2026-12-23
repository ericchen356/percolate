---
name: garden
description: Turn repeated agent mistakes from docs/ANTIPATTERNS.md into deterministic checks, and remove instructions that the checks now enforce. Run as /garden at the end of a milestone or every few days.
disable-model-invocation: true
---
1. Read docs/ANTIPATTERNS.md, CLAUDE.md and .claude/rules/*.md.
2. Group the log entries by mistake. For each mistake seen 2 or more times, propose the smallest deterministic fix, in this order of preference:
   a. change the code so the wrong option does not exist (one helper, one entry point, a narrower type);
   b. a test in tests/test_architecture.py (AST or import check);
   c. a ruff rule or pyright setting;
   d. a hook or permission rule in .claude/settings.json.
3. Show Eric the list (mistake → fix → which CLAUDE.md or rules line it replaces). Wait for approval.
4. Implement the approved fixes. Confirm each new check fails on the bad pattern and passes on the current code.
5. Delete the CLAUDE.md or rules lines that the new checks replace. Remove the fixed entries from the log. Commit: `chore: garden <fixes>`.
