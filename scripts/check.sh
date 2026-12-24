#!/usr/bin/env bash
# All repo checks. Usage: ./scripts/check.sh [--fast]
# --fast skips tests marked "slow". Exit 0 only if every step passes.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
fast=0; [ "${1:-}" = "--fast" ] && fast=1
fail=0
step() { echo "--- $1"; shift; if ! "$@"; then echo "FAILED: $*"; fail=1; fi; }

step "contract guard"      ./scripts/contract_guard.sh
step "ruff format --check" uv run --quiet ruff format --check src tests
step "ruff check"          uv run --quiet ruff check src tests
step "pyright"             uv run --quiet pyright src

if [ "$fast" -eq 1 ]; then
  uv run --quiet pytest -q -m "not slow and not live"; rc=$?
else
  uv run --quiet pytest -q; rc=$?
fi
if [ "$rc" -ne 0 ]; then echo "FAILED: pytest (exit $rc)"; fail=1; fi

if [ "$fail" -eq 0 ]; then echo "check.sh: ALL PASSED"; else echo "check.sh: FAILED"; fi
exit "$fail"
