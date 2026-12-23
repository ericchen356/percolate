#!/usr/bin/env bash
# PostToolUse: format and auto-fix the Python file that Claude just edited.
# Never blocks: formatting problems that remain are caught by the Stop hook.
f=$(jq -r '.tool_input.file_path // empty' 2>/dev/null)
case "$f" in
  *.py) ;;
  *) exit 0 ;;
esac
[ -f "$f" ] || exit 0
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
[ -f pyproject.toml ] || exit 0
uv run --quiet ruff format --quiet "$f" >/dev/null 2>&1
uv run --quiet ruff check --fix --quiet "$f" >/dev/null 2>&1
exit 0
