"""The Python check on changed lines (#1688), on temporary repositories: what it reports, and that
it never stops a merge or fails CI."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check_changed_lines.py"
VERSION = "0.17.0"
SUMMARY = "Python check on changed lines: {} to look at. It only warns.\n"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()


def _commit(repo: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "files")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch) -> Path:
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.invalid")
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "staging")
    return work


@pytest.fixture
def ruff():
    """The pinned ruff, installed or fetched as the check itself does."""
    for command in (["ruff"], ["uv", "tool", "run", "--from", f"ruff=={VERSION}", "ruff"],
                    ["pipx", "run", "--spec", f"ruff=={VERSION}", "ruff"]):
        if shutil.which(command[0]):
            done = subprocess.run([*command, "--version"], capture_output=True, text=True)
            if done.stdout.split()[1:2] == [VERSION]:
                return
    pytest.skip(f"ruff {VERSION} is not installed and could not be fetched")


def _tools(folder: Path, *names: str) -> str:
    """A PATH that holds only these programs."""
    folder.mkdir()
    for name in names:
        program = folder / name
        program.write_text(f'#!/bin/sh\nexec "{shutil.which(name)}" "$@"\n')
        program.chmod(0o755)
    return str(folder)


def _check(repo: Path, *args: str, path: str | None = None) -> str:
    done = subprocess.run([sys.executable, str(CHECK), *args], cwd=repo, capture_output=True, text=True,
                          env={**os.environ, "PATH": path or os.environ["PATH"]})
    assert (done.returncode, done.stderr) == (0, "")
    return done.stdout


def test_a_new_unused_import_is_reported_and_an_old_one_is_not(repo, ruff):
    _commit(repo, {"pkg/mod.py": "import os\n\nX = 1\n"})
    _git(repo, "switch", "-qc", "work")
    _commit(repo, {"pkg/mod.py": "import os\n\nX = 1\nimport json\n"})
    # What staging gains after the branch was cut is not the branch's change.
    _git(repo, "switch", "-q", "staging")
    _commit(repo, {"pkg/other.py": "import sys\n"})

    assert _check(repo, "staging", "work") == (
        "pkg/mod.py:4: F401 `json` imported but unused\n" + SUMMARY.format(1))
    assert _check(repo, "staging", "work", "--github") == (
        "::warning file=pkg/mod.py,line=4::pkg/mod.py:4: F401 `json` imported but unused\n"
        + SUMMARY.format(1))


def test_edited_lines_count_and_hunk_text_that_looks_like_a_header_does_not(repo, ruff):
    _commit(repo, {"a.py": 'T = """\n-- a/x.py\n"""\nimport os\nY = 2\n'})
    _git(repo, "switch", "-qc", "work")
    _commit(repo, {"a.py": 'T = """\n++ b/x.py\n"""\nimport os\nY = missing\n'})

    assert _check(repo, "staging", "work") == (
        "a.py:5: F821 Undefined name `missing`\n" + SUMMARY.format(1))


def test_fixtures_lean_names_and_generated_files_are_skipped_by_rule_and_path(repo, ruff):
    fixture = "from shared import world  # noqa: F401\n\n\ndef test_it(world):\n    assert world\n"
    star = "from AlgorithmImports import *\n\nX = QCAlgorithm\n"
    _commit(repo, {"README": "x\n"})
    _git(repo, "switch", "-qc", "work")
    _commit(repo, {
        "tests/test_a.py": fixture + "\n\nimport json\n",
        "src/a.py": fixture,
        "src/sigmarail_lab/v3/lean_algorithm.py": star,
        "trading_lab/sigmarail_spec/a.py": "import os\n",
        "packages/backend/apps/x/migrations/0001_initial.py": "import os\n",
    })

    assert _check(repo, "staging", "work") == (
        "src/a.py:4: F811 Redefinition of unused `world` from line 1: `world` redefined here\n"
        "tests/test_a.py:8: F401 `json` imported but unused\n" + SUMMARY.format(2))


def test_without_ruff_or_a_merge_base_it_says_so_and_passes(repo, tmp_path):
    _commit(repo, {"a.py": "X = 1\n"})
    _git(repo, "switch", "-qc", "work")
    _commit(repo, {"a.py": "import os\n"})

    assert _check(repo, "staging", "work", path=_tools(tmp_path / "bin", "git")) == (
        "Python check on changed lines did not run: "
        "ruff 0.17.0 is not installed, and neither uv nor pipx is here to fetch it\n")
    assert _check(repo, "gone", "work").startswith(
        "Python check on changed lines did not run: git merge-base failed: ")


def test_a_failed_download_is_printed_and_passes(repo, tmp_path):
    _commit(repo, {"a.py": "X = 1\n"})
    _git(repo, "switch", "-qc", "work")
    _commit(repo, {"a.py": "import os\n"})
    path = _tools(tmp_path / "bin", "git")
    (tmp_path / "bin" / "uv").write_text("#!/bin/sh\necho 'no network' >&2\nexit 2\n")
    (tmp_path / "bin" / "uv").chmod(0o755)

    assert _check(repo, "staging", "work", "--github", path=path) == (
        "::warning::Python check on changed lines did not run: ruff did not run: no network\n")


def _merge(repo: Path, tmp_path: Path, check: str, path: str | None = None):
    """Run merge-to-staging.sh on a branch that adds an unused import, with this check script."""
    (repo / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "merge-to-staging.sh", repo / "scripts")
    _commit(repo, {"a.py": "X = 1\n", "scripts/check_changed_lines.py": check})
    _git(repo, "init", "-q", "--bare", str(tmp_path / "origin.git"))
    _git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(repo, "switch", "-qc", "work")
    _commit(repo, {"a.py": "X = 1\nimport os\n"})
    _git(repo, "switch", "-q", "staging")

    done = subprocess.run(["bash", str(repo / "scripts" / "merge-to-staging.sh"), "work"],
                          capture_output=True, text=True,
                          env={**os.environ, "PATH": path or os.environ["PATH"]})

    assert done.returncode == 0, done.stderr
    assert (repo / "a.py").read_text() == "X = 1\nimport os\n"
    assert _git(repo, "branch", "--format=%(refname:short)") == "staging"
    assert _git(tmp_path / "origin.git", "rev-parse", "staging") == _git(repo, "rev-parse", "HEAD")
    return done


def test_a_merge_with_a_finding_prints_it_and_completes(repo, tmp_path, ruff):
    done = _merge(repo, tmp_path, CHECK.read_text())

    assert done.stdout.startswith(
        "a.py:2: F401 `os` imported but unused\n" + SUMMARY.format(1) + "Merged work.\n")


def test_a_merge_without_ruff_completes(repo, tmp_path):
    path = _tools(tmp_path / "bin", "git", "python3", "bash", "dirname", "awk", "cut")

    done = _merge(repo, tmp_path, CHECK.read_text(), path)

    assert done.stdout.startswith("Python check on changed lines did not run: ruff 0.17.0 is not installed")
    assert "\nMerged work.\n" in done.stdout


def test_a_merge_completes_when_the_check_itself_crashes(repo, tmp_path):
    done = _merge(repo, tmp_path, "raise SystemExit(3)\n")

    assert "The Python check on work did not run; merging without it.\n" in done.stderr
    assert done.stdout.startswith("Merged work.\n")


def test_ci_runs_it_as_a_step_that_cannot_fail_its_job():
    job = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]["changes"]
    [step] = [step for step in job["steps"] if "check_changed_lines" in step.get("run", "")]

    assert step["run"] == "python3 scripts/check_changed_lines.py HEAD^1 HEAD --github"
    assert step["continue-on-error"] is True
    # Its own limit ends it before the job's limit, which would fail the job.
    assert step["timeout-minutes"] < job["timeout-minutes"]
    assert job["steps"][0]["with"]["fetch-depth"] == 0
