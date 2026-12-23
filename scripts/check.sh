#!/usr/bin/env bash
# All repo checks. Usage: ./scripts/check.sh [--fast]
# --fast skips tests marked "slow". Exit 0 only if every step passes.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
fast=0; [ "${1:-}" = "--fast" ] && fast=1
fail=0
step() { echo "--- $1"; shift; if ! "$@"; then echo "FAILED: $*"; fail=1; fi; }

if [ ! -f pyproject.toml ]; then echo "No pyproject.toml yet (M0 not done)."; exit 0; fi

# Contract guard: track branches must not change the shared contracts.
branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")
if [[ "$branch" == track/* ]] && git rev-parse --verify -q main >/dev/null; then
  for f in src/percolate/types.py src/percolate/config.py; do
    if ! git diff --quiet main -- "$f" 2>/dev/null; then
      echo "FAILED: $f differs from main on $branch. Contract changes go through the main session (docs/AGENT_WORKFLOW.md §4)."
      fail=1
    fi
  done
fi

step "ruff format --check" uv run --quiet ruff format --check src tests
step "ruff check"          uv run --quiet ruff check src tests
step "pyright"             uv run --quiet pyright src

if [ "$fast" -eq 1 ]; then
  uv run --quiet pytest -q -m "not slow"; rc=$?
else
  uv run --quiet pytest -q; rc=$?
fi
# pytest exit 5 = no tests collected (early M0): not a failure.
if [ "$rc" -ne 0 ] && [ "$rc" -ne 5 ]; then echo "FAILED: pytest (exit $rc)"; fail=1; fi

if [ "$fail" -eq 0 ]; then echo "check.sh: ALL PASSED"; else echo "check.sh: FAILED"; fi
exit "$fail"
