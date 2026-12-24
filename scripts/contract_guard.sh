#!/usr/bin/env bash
# On a track/* branch, the shared contracts must match main (docs/AGENT_WORKFLOW.md §4).
set -uo pipefail
branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")
[[ "$branch" == track/* ]] || exit 0
if ! git rev-parse --verify -q main >/dev/null; then
  echo "FAILED: no local main branch to compare the contracts with."
  exit 1
fi
fail=0
for f in src/percolate/types.py src/percolate/config.py; do
  if ! git diff --quiet main -- "$f"; then
    echo "FAILED: $f differs from main on $branch. Contract changes go through the main session (docs/AGENT_WORKFLOW.md §4)."
    fail=1
  fi
done
exit "$fail"
