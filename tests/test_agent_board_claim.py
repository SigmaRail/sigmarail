"""Where `scripts/agent-board.py claim` cuts a new branch from (ADR 0163).

Builders' branches start from `staging`: the local branch if there is one, else
`origin/staging`, and `origin/main` only when neither exists. Each test builds a real
origin and a clone in a temporary folder, so no call leaves the machine.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BRANCH = "fix/88-claim-base"
IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *IDENTITY, *args], cwd=cwd, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(cwd: Path, text: str) -> str:
    (cwd / "file.txt").write_text(text)
    git(cwd, "add", "file.txt")
    git(cwd, "commit", "--quiet", "-m", text)
    return git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """An origin holding `main`, and a clone of it that the board runs in."""
    origin = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(seed)], check=True)
    git(seed, "remote", "add", "origin", str(origin))
    main = commit(seed, "main")
    git(seed, "push", "--quiet", "origin", "main")
    subprocess.run(["git", "clone", "--quiet", str(origin), str(work)], check=True)
    monkeypatch.chdir(work)
    return {"origin": origin, "seed": seed, "work": work, "main": main}


@pytest.fixture
def board():
    spec = importlib.util.spec_from_file_location("agent_board", ROOT / "scripts" / "agent-board.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def claim(board) -> int:
    return board.claim(88, BRANCH, "Lead: test", "ci", None)


def test_claim_cuts_from_the_local_staging_branch(repos, board, capsys):
    """Local `staging` is ahead of `origin/staging`: the new branch starts at the local tip."""
    git(repos["seed"], "checkout", "--quiet", "-b", "staging")
    pushed = commit(repos["seed"], "staging on origin")
    git(repos["seed"], "push", "--quiet", "origin", "staging")
    git(repos["work"], "fetch", "--quiet", "origin")
    git(repos["work"], "checkout", "--quiet", "-b", "staging", "origin/staging")
    local = commit(repos["work"], "staging, local only")
    git(repos["work"], "checkout", "--quiet", "main")

    assert claim(board) == 0

    assert git(repos["origin"], "rev-parse", f"refs/heads/{BRANCH}") == local
    assert local not in (pushed, repos["main"])
    worktree = repos["work"].parent / ".worktrees" / "work-fix-88-claim-base"
    assert git(worktree, "rev-parse", "HEAD") == local
    assert capsys.readouterr().out.splitlines()[2:] == [f"cut from staging at {local[:8]}"]


def test_claim_cuts_from_origin_staging_without_a_local_branch(repos, board, capsys):
    """No local `staging`, and `origin/staging` not fetched yet: the claim fetches and uses it."""
    git(repos["seed"], "checkout", "--quiet", "-b", "staging")
    pushed = commit(repos["seed"], "staging on origin")
    git(repos["seed"], "push", "--quiet", "origin", "staging")

    assert claim(board) == 0

    assert git(repos["origin"], "rev-parse", f"refs/heads/{BRANCH}") == pushed
    assert pushed != repos["main"]
    assert capsys.readouterr().out.splitlines()[2:] == [f"cut from origin/staging at {pushed[:8]}"]


def test_claim_falls_back_to_origin_main_and_says_so(repos, board, capsys):
    """Neither `staging` exists: the branch starts at `origin/main` and the output says why."""
    assert claim(board) == 0

    assert git(repos["origin"], "rev-parse", f"refs/heads/{BRANCH}") == repos["main"]
    assert capsys.readouterr().out.splitlines()[2:] == [
        f"cut from origin/main at {repos['main'][:8]}",
        "note: there is no staging branch here or on origin, so the branch starts from origin/main.",
    ]


def test_release_deletes_an_unused_branch_cut_from_staging(repos, board, capsys, monkeypatch):
    """A branch at the tip of `staging`, which is ahead of `main`, holds no work of its own."""
    git(repos["work"], "checkout", "--quiet", "-b", "staging")
    tip = commit(repos["work"], "staging, ahead of main")
    git(repos["work"], "checkout", "--quiet", "main")
    git(repos["work"], "push", "--quiet", "origin", f"{tip}:refs/heads/{BRANCH}")
    git(repos["work"], "config", "--local", "claim.88.session", "Lead: test")
    monkeypatch.setattr(board, "rest", lambda path: [])  # GitHub: no pull request for the branch
    capsys.readouterr()

    assert board.release(88, "Lead: test", False) == 0

    assert git(repos["origin"], "for-each-ref", "--format=%(refname)", "refs/heads") == "refs/heads/main"
    assert capsys.readouterr().out.splitlines() == [
        f"#88: deleted the unused branch {BRANCH} and its worktree",
        "#88: released",
    ]
