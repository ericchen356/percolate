---
name: handoff
description: Rewrite docs/STATUS.md so a fresh session can continue the work. Use at the end of a slice or session, and before /clear.
---
Rewrite docs/STATUS.md with these sections, short and exact:

- **Milestone:** current milestone and track, and the plan file path.
- **Done:** slices finished, each with its commit hash.
- **In progress:** what is half done, which file, what is left.
- **Next:** the next 1–3 slices, in order.
- **How to verify:** the exact commands (usually /prove), and the last result (PASS/FAIL).
- **Open questions:** for Eric, each one with the options you see.
- **Contract requests:** changes a track needs in types.py or config.py (main session acts on these).
- **Known problems:** failing checks or known bugs, with the command that shows them.

Keep it under 60 lines. Remove anything that is no longer true. Then commit: `docs: <one line>`.
