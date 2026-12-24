#!/usr/bin/env bash
# All repo checks. Usage: ./scripts/check.sh [--fast]
# --fast skips tests marked "slow". Exit 0 only if every step passes.
# The steps do not depend on each other, so they run side by side and print in order.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
names=(); pids=()
step() { names+=("$1"); shift; "$@" >"$logs/${#names[@]}" 2>&1 & pids+=($!); }

step "contract guard"      ./scripts/contract_guard.sh
step "ruff format --check" uv run --quiet ruff format --check src tests
step "ruff check"          uv run --quiet ruff check src tests
step "pyright"             uv run --quiet pyright src
only=()
[ "${1:-}" = "--fast" ] && only=(-m "not slow and not live")
# The fixture replays take as long as all other tests together, so they get their own step.
step "pytest"              uv run --quiet pytest -q --ignore=tests/test_fixture.py ${only[@]+"${only[@]}"}
step "pytest (fixture)"    uv run --quiet pytest -q tests/test_fixture.py ${only[@]+"${only[@]}"}

fail=0
for i in "${!names[@]}"; do
  wait "${pids[$i]}"; rc=$?
  echo "--- ${names[$i]}"
  cat "$logs/$((i + 1))"
  if [ "$rc" -ne 0 ]; then echo "FAILED: ${names[$i]} (exit $rc)"; fail=1; fi
done

if [ "$fail" -eq 0 ]; then echo "check.sh: ALL PASSED"; else echo "check.sh: FAILED"; fi
exit "$fail"
