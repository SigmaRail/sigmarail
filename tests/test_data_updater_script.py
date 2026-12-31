"""scripts/data-updater.sh builds only from a clean export of origin/main (#708).

The script runs in a throwaway git repository whose checked-out branch differs from
origin/main and holds uncommitted and untracked files. Stub ``docker`` and credential
``python`` executables record what Compose was given, so no Docker or Keychain is used.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

DOCKER_STUB = r"""#!/usr/bin/env bash
# Records each compose call and the build context it was given. STUB_BUSY reports a running
# populate; STUB_BUSY_AFTER_BUILD does so only once a compose build has run; STUB_FAIL_BUILD
# makes compose build fail; STUB_RUNNING_REV is the scheduled container's revision label;
# STUB_REBUILD is a running rebuild container (scripts/data-rebuild.sh).
# `compose config` names the ClickHouse address in STUB_ADDRESS and is not recorded, because it
# only reads; STUB_ROUTE_DOWN stops clickhouse-route.
log="$STUB_LOG"
built="$STUB_LOG.built"
busy() { [[ -n "${STUB_BUSY:-}" ]] || { [[ -n "${STUB_BUSY_AFTER_BUILD:-}" ]] && [[ -e "$built" ]]; }; }
case "$1" in
  ps)
    if [[ "$*" == *service=clickhouse-route* ]]; then
      [[ -n "${STUB_ROUTE_DOWN:-}" ]] || echo routecontainer
    elif [[ "$*" == *service=data-rebuild* ]]; then
      [[ -n "${STUB_REBUILD:-}" ]] && echo rebuildcontainer
    elif busy || [[ -n "${STUB_RUNNING_REV:-}" ]]; then echo stubcontainer; fi
    exit 0 ;;
  exec)
    busy && echo "4242 python -m sigmarail.populate --metrics relative-strength"
    exit 0 ;;
  inspect)
    echo "${STUB_RUNNING_REV:-}"
    exit 0 ;;
  compose)
    shift
    if [[ "$*" == *" config data-updater" ]]; then
      echo "      SIGMARAIL_DATABASE_HOST: ${STUB_ADDRESS:-clickhouse-route}"
      exit 0
    fi
    file=""; prev=""
    for a in "$@"; do [[ "$prev" == "-f" && -z "$file" ]] && file="$a"; prev="$a"; done  # the first -f: the Compose file
    ctx="$(cd "$(dirname "$file")/.." && pwd)"
    {
      echo "compose $*"
      echo "revision=${SIGMARAIL_BUILD_REVISION:-}"
      echo "file=$file"
      echo "marker=$(cat "$ctx/MARKER" 2>/dev/null)"
      echo "untracked=$([[ -e "$ctx/untracked.txt" ]] && echo yes || echo no)"
    } >> "$log"
    if [[ " $* " == *" build data-updater"* ]]; then
      [[ -n "${STUB_FAIL_BUILD:-}" ]] && exit 17
      touch "$built"
    fi
    exit 0 ;;
esac
echo "docker $*" >> "$log"
"""

PYTHON_STUB = r"""#!/usr/bin/env bash
case "$*" in
  *get_clickhouse_credentials*) echo '{"user": "u", "password": "p"}' ;;
  *'value.get("user"'*) echo u ;;
  *'value.get("password"'*) echo p ;;
  *get_sharadar_api_key*) echo k ;;
  *) echo '{}' ;;
esac
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path):
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    _git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "init", "-b", "main", str(work))
    (work / "scripts").mkdir()
    for name in ("data-updater.sh", "data-secrets.sh"):
        shutil.copy2(ROOT / "scripts" / name, work / "scripts" / name)
    (work / "deploy").mkdir()
    (work / "deploy" / "compose.primary.yml").write_text("name: sigmarail\n")
    (work / "MARKER").write_text("main\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "main")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "-q", "origin", "main")

    # A newer main pushed from elsewhere: the script must fetch it.
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(origin), str(other))
    (other / "MARKER").write_text("main-newer\n")
    _git(other, "commit", "-qam", "newer main")
    _git(other, "push", "-q", "origin", "main")
    newest = _git(other, "rev-parse", "--short=7", "HEAD")
    newest_full = _git(other, "rev-parse", "HEAD")

    # The work folder sits on a goal branch with committed, uncommitted and untracked changes.
    _git(work, "switch", "-q", "-c", "fix/goal")
    (work / "MARKER").write_text("goal-branch\n")
    _git(work, "commit", "-qam", "goal work")
    (work / "MARKER").write_text("uncommitted\n")
    (work / "untracked.txt").write_text("not in git\n")

    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "docker").write_text(DOCKER_STUB)
    (stubs / "docker").chmod(0o755)
    python = tmp_path / "credentials-python"
    python.write_text(PYTHON_STUB)
    python.chmod(0o755)
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()

    env = {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmpdir),
        "STUB_LOG": str(tmp_path / "docker.log"),
        "SIGMARAIL_CREDENTIALS_PYTHON": str(python),
        "SIGMARAIL_DATA_UPDATER_HOLD": str(tmp_path / "no.hold"),
        "SIGMARAIL_ALPACA_PROFILE_FILE": str(tmp_path / "no-profile"),
    }
    return {"work": work, "env": env, "newest": newest, "newest_full": newest_full, "log": tmp_path / "docker.log", "tmp": tmpdir}


def _run(repo, *args: str, **extra_env: str):
    env = {**repo["env"], **extra_env}
    return subprocess.run(
        ["bash", str(repo["work"] / "scripts" / "data-updater.sh"), *args],
        cwd=repo["work"], env=env, capture_output=True, text=True, timeout=60,
    )


def _compose_calls(repo) -> list[dict[str, str]]:
    if not repo["log"].exists():
        return []
    calls, current = [], None
    for line in repo["log"].read_text().splitlines():
        if line.startswith("compose "):
            current = {"args": line[len("compose "):]}
            calls.append(current)
        elif current is not None and "=" in line:
            key, value = line.split("=", 1)
            current[key] = value
    return calls


@pytest.mark.parametrize("command, steps", [("build", ["build"]), ("up", ["build", "up -d --no-build --no-deps"])])
def test_up_and_build_use_a_clean_export_of_origin_main(repo, command, steps):
    result = _run(repo, command)
    assert result.returncode == 0, result.stderr

    calls = _compose_calls(repo)
    assert [step for step in steps if any(f" {step} data-updater" in c["args"] for c in calls)] == steps
    assert len(calls) == len(steps)
    for call in calls:
        assert call["revision"] == repo["newest"]
        assert call["marker"] == "main-newer", "the build context is origin/main, not the work folder"
        assert call["untracked"] == "no"
        assert not call["file"].startswith(str(repo["work"]))
        assert call["file"].endswith("/deploy/compose.primary.yml")
    assert list(repo["tmp"].iterdir()) == [], "the export is removed afterwards"


@pytest.mark.parametrize("command", ["build", "up"])
def test_up_and_build_refuse_while_an_update_runs(repo, command):
    result = _run(repo, command, STUB_BUSY="1")
    assert result.returncode == 3
    assert "sigmarail.populate" in result.stderr
    assert _compose_calls(repo) == []


@pytest.mark.parametrize("command", ["build", "up"])
def test_a_revision_other_than_origin_main_is_refused(repo, command):
    goal_head = _git(repo["work"], "rev-parse", "HEAD")
    result = _run(repo, command, SIGMARAIL_BUILD_REVISION=goal_head)
    assert result.returncode == 2
    assert "not origin/main" in result.stderr
    assert _compose_calls(repo) == []


@pytest.mark.parametrize("spelling", ["newest", "newest_full"])
def test_the_caller_may_name_origin_main_itself(repo, spelling):
    """deploy-on-merge passes origin/main's short commit; the full form is accepted too."""
    result = _run(repo, "build", SIGMARAIL_BUILD_REVISION=repo[spelling])
    assert result.returncode == 0, result.stderr
    assert _compose_calls(repo)[0]["revision"] == repo["newest"]


def test_an_unknown_revision_is_refused(repo):
    result = _run(repo, "build", SIGMARAIL_BUILD_REVISION="not-a-commit")
    assert result.returncode == 2
    assert _compose_calls(repo) == []


@pytest.mark.parametrize("command", ["build", "up"])
def test_a_failed_fetch_stops_before_any_build(repo, command):
    _git(repo["work"], "remote", "set-url", "origin", str(repo["work"].parent / "missing.git"))
    result = _run(repo, command)
    assert result.returncode == 1
    assert "Could not fetch origin/main" in result.stderr
    assert _compose_calls(repo) == []


@pytest.mark.parametrize("command", ["build", "up"])
def test_a_failed_build_removes_the_export_and_never_recreates(repo, command):
    result = _run(repo, command, STUB_FAIL_BUILD="1")
    assert result.returncode == 17
    assert [c["args"].split(" data-updater")[0].rsplit(" ", 1)[-1] for c in _compose_calls(repo)] == ["build"]
    assert list(repo["tmp"].iterdir()) == [], "the export is removed after a failed build"


def test_up_checks_again_after_the_build_and_keeps_the_old_container(repo):
    """A job that starts during the build must not be killed by recreating the container."""
    result = _run(repo, "up", STUB_BUSY_AFTER_BUILD="1")
    assert result.returncode == 3
    calls = _compose_calls(repo)
    assert len(calls) == 1 and " build data-updater" in calls[0]["args"]
    assert list(repo["tmp"].iterdir()) == []


@pytest.mark.parametrize("command, changes", [("up", ["build data-updater"]), ("run", [])])
def test_up_and_run_refuse_while_the_clickhouse_route_is_down(repo, command, changes):
    result = _run(repo, command, STUB_ROUTE_DOWN="1")
    assert result.returncode == 1
    assert "clickhouse-route is not running, so data-updater could not reach ClickHouse" in result.stderr
    assert "up -d --no-deps clickhouse-route" in result.stderr
    assert [c["args"].split(" --profile data-update ")[1] for c in _compose_calls(repo)] == changes
    assert list(repo["tmp"].iterdir()) == []


@pytest.mark.parametrize("command", ["up", "run"])
def test_no_route_is_needed_when_another_address_is_set(repo, command):
    result = _run(repo, command, STUB_ROUTE_DOWN="1", STUB_ADDRESS="host.docker.internal")
    assert result.returncode == 0, result.stderr
    assert f" {command} " in _compose_calls(repo)[-1]["args"]


def test_run_uses_the_work_folder_compose_and_the_running_revision(repo):
    result = _run(repo, "run", STUB_RUNNING_REV="abc1234")
    assert result.returncode == 0, result.stderr
    (call,) = _compose_calls(repo)
    assert "run --rm --no-deps data-updater" in call["args"]
    assert call["file"] == str(repo["work"] / "deploy" / "compose.primary.yml")
    assert call["revision"] == "abc1234"


def test_run_without_a_scheduled_container_says_unknown(repo):
    result = _run(repo, "run")
    assert result.returncode == 0, result.stderr
    assert _compose_calls(repo)[0]["revision"] == "unknown"


@pytest.mark.parametrize("command, step", [("stop", "stop data-updater"), ("status", "ps data-updater")])
def test_stop_and_status_use_the_work_folder_compose_and_export_nothing(repo, command, step):
    result = _run(repo, command)
    assert result.returncode == 0, result.stderr
    calls = _compose_calls(repo)
    assert any(step in c["args"] for c in calls)
    assert all(c["file"] == str(repo["work"] / "deploy" / "compose.primary.yml") for c in calls)
    assert list(repo["tmp"].iterdir()) == []


@pytest.mark.parametrize("command", ["up", "run"])
def test_the_nightly_is_not_started_or_run_while_a_rebuild_runs(repo, command):
    result = _run(repo, command, STUB_REBUILD="1")

    assert result.returncode == 3
    assert "A staging rebuild is running" in result.stderr
    assert not any(" up " in c["args"] or " run " in c["args"] for c in _compose_calls(repo))


def test_a_rebuild_does_not_block_building_the_updater_image(repo):
    result = _run(repo, "build", STUB_REBUILD="1")

    assert result.returncode == 0, result.stderr
    assert [" build data-updater" in c["args"] for c in _compose_calls(repo)] == [True]
