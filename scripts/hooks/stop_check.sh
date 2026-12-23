#!/usr/bin/env bash
# Stop hook: when src/ or tests/ changed, run the fast checks.
# Exit 2 sends Claude back to work with the failure output (on stderr).
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
[ -f pyproject.toml ] || exit 0          # before M0 creates the package, nothing to check
git rev-parse --git-dir >/dev/null 2>&1 || exit 0
changed=$(git status --porcelain -- src tests configs 2>/dev/null)
[ -z "$changed" ] && exit 0              # nothing changed since the last commit: no check
if ! out=$(./scripts/check.sh --fast 2>&1); then
  echo "$out" | tail -n 60 1>&2
  echo "Stop hook: ./scripts/check.sh --fast failed. Fix the code (not the check), then finish." 1>&2
  exit 2
fi
exit 0
