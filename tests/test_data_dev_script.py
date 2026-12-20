"""`scripts/data-dev.sh`: only the work folder runs code against staging (ADR 0133)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "data-dev.sh"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    """A secondary worktree of a repository that carries the script."""
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, work / "scripts" / "data-dev.sh")
    _git(work, "init", "-q", "-b", "main")
    _git(work, "add", ".")
    _git(work, "commit", "-qm", "script")
    second = tmp_path / "second"
    _git(work, "worktree", "add", "-q", "-b", "fix/1-other", str(second))
    return second


@pytest.mark.parametrize("command", [["sync"], ["run", "sigmarail.populate"]])
def test_a_secondary_worktree_is_refused_before_anything_runs(worktree: Path, command):
    result = subprocess.run(
        ["bash", str(worktree / "scripts" / "data-dev.sh"), *command],
        env={**os.environ, "SIGMARAIL_LEAD_DATA_STEP": "1", "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "secondary worktree" in result.stderr
    assert "Copied" not in result.stderr
