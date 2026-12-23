#!/usr/bin/env bash
# Prints the current status so each new session starts with it in context.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "no-git")
echo "== Percolate session start (branch: $branch) =="
if [ -f docs/STATUS.md ]; then cat docs/STATUS.md; else echo "docs/STATUS.md is missing. Create it with /handoff."; fi
exit 0
