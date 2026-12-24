"""The checks themselves: marker selection, the socket block and the contract guard."""

import asyncio
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from pytest_socket import SocketBlockedError

ROOT = Path(__file__).parent.parent


@pytest.mark.live
def test_live_tests_are_never_selected_by_check_sh():
    pytest.fail("a live test ran without being asked for")


def test_internet_sockets_are_blocked():
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


@pytest.mark.skipif(
    sys.platform == "win32", reason="asyncio uses a localhost socket on Windows, which is blocked"
)
def test_asyncio_works_with_sockets_blocked():
    async def one() -> int:
        return 1

    assert asyncio.run(one()) == 1


def test_fast_check_excludes_live_tests():
    # A second -m replaces the one in addopts, so --fast must repeat "not live".
    assert '-m "not slow and not live"' in (ROOT / "scripts/check.sh").read_text(encoding="utf-8")


def git(repo: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True)


def guard(repo: Path) -> subprocess.CompletedProcess[str]:
    script = str(ROOT / "scripts/contract_guard.sh")
    bash = shutil.which("bash")
    assert bash, "the repo scripts need bash (Git Bash on Windows)"
    return subprocess.run([bash, script], cwd=repo, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-b", "main")
    (tmp_path / "src/percolate").mkdir(parents=True)
    for name in ("types.py", "config.py"):
        (tmp_path / "src/percolate" / name).write_text("x = 1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "init")
    return tmp_path


@pytest.mark.parametrize("name", ["types.py", "config.py"])
def test_contract_guard_fails_on_a_track_branch(repo: Path, name: str):
    git(repo, "checkout", "-b", "track/push")
    assert guard(repo).returncode == 0
    (repo / "src/percolate" / name).write_text("x = 2\n")
    result = guard(repo)
    assert result.returncode == 1
    assert name in result.stdout


def test_contract_guard_allows_changes_on_main(repo: Path):
    (repo / "src/percolate/types.py").write_text("x = 2\n")
    assert guard(repo).returncode == 0


def test_permission_rules_are_present():
    rules = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]
    assert {"Read(./.env)", "Edit(./data/raw/**)", "Bash(git push --force*)"} <= set(rules["deny"])
    assert "Write(./tests/fixtures/**/labels.jsonl)" in rules["ask"]
