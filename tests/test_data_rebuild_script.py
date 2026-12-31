"""`scripts/data-rebuild.sh`: a long staging rebuild runs in its own container, from its own checkout (ADR 0163).

The script runs with a stand-in ``docker`` and a stub credentials module, and the Compose
entrypoint runs in ``sh`` with a stand-in ``python``, so no Docker, Keychain or database is used.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
REASON = "prices restated after the split fix"

# A stand-in for docker: it records each call, lists a running container per service named in
# RUNNING and a finished one per service named in EXITED, lists the route unless ROUTE_DOWN is
# set, answers the running-job probe from BUSY_<container>, and for compose records the settings
# the rebuild service is given.
FAKE_DOCKER = r"""#!/usr/bin/env bash
# The route check only reads the address, so it is answered and not recorded.
[[ "$*" == *" config data-rebuild" ]] && { echo "      SIGMARAIL_DATABASE_HOST: clickhouse-route"; exit 0; }
printf '%s\n' "$*" >> "$DOCKER_LOG"
case "$1" in
  ps)
    [[ "$*" == *service=clickhouse-route* && -z "${ROUTE_DOWN:-}" ]] && echo id-route
    for service in data-dev data-updater data-rebuild; do
      if [[ "$*" == *"service=$service"* ]]; then
        [[ "$*" != *status=exited* && " ${RUNNING:-} " == *" $service "* ]] && echo "id-$service"
        [[ "$*" == *" -a "* && " ${EXITED:-} " == *" $service "* ]] && echo "old-$service"
      fi
    done
    [[ "$*" == *"--format"* ]] && echo "state: Up 3 hours" ;;
  exec)
    name="BUSY_${2//-/_}"; [[ -n "${!name:-}" ]] && echo "data-dev 7 ${!name}" ;;
  inspect)
    printf 'branch rebuild/20261230T010203Z at rebuild-abc1234\nreason: %s\nstarted 2026-12-30T01:02:03Z\n' "$STUB_REASON" ;;
  logs)
    [[ "$*" == *"--tail 1 "* ]] || echo "Rebuild approved by the owner: $STUB_REASON"
    echo "populate: 41 of 97 tables" ;;
  compose)
    {
      echo "reason=${SIGMARAIL_OWNER_APPROVED_REBUILD:-}"
      echo "branch=${SIGMARAIL_BUILD_BRANCH:-}"
      echo "revision=${SIGMARAIL_BUILD_REVISION:-}"
      echo "checkout=${SIGMARAIL_REBUILD_CHECKOUT:-}"
    } >> "$DOCKER_LOG" ;;
esac
exit 0
"""


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    )
    return result.stdout.strip()


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """A work folder on `staging`, one commit ahead of its origin's main, with a side branch."""
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    for name in ("data-rebuild.sh", "data-secrets.sh"):
        shutil.copy(SCRIPTS / name, work / "scripts" / name)
    (work / "deploy").mkdir()
    (work / "deploy" / "compose.primary.yml").write_text("name: sigmarail\n")
    credentials = work / "src" / "sigmarail"
    credentials.mkdir(parents=True)
    (credentials / "__init__.py").write_text("")
    (credentials / "credentials.py").write_text(
        "def get_clickhouse_credentials():\n    return {'user': 'u', 'password': 'p'}\n"
        "def get_sharadar_api_key():\n    return 'k'\n"
    )
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    _git(work, "init", "-q", "-b", "main")
    _git(work, "add", ".")
    _git(work, "commit", "-qm", "script")
    _git(work, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(work, "push", "-q", "origin", "main")
    _git(work, "fetch", "-q", "origin")
    _git(work, "switch", "-qc", "fix/9-transform")
    (work / "src" / "sigmarail" / "transform.py").write_text("FIX = 9\n")
    _git(work, "add", ".")
    _git(work, "commit", "-qm", "transform fix")
    _git(work, "switch", "-q", "main")
    _git(work, "switch", "-qc", "staging")
    (work / "src" / "sigmarail" / "staged.py").write_text("STAGED = 1\n")
    _git(work, "add", ".")
    _git(work, "commit", "-qm", "staged work")
    return work


def _run(folder: Path, tmp_path: Path, *command: str, reason: str | None = REASON, **env: str):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    settings = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "SIGMARAIL_LEAD_DATA_STEP": "1",
        "SIGMARAIL_CREDENTIALS_PYTHON": sys.executable,
        "DOCKER_LOG": str(log),
        "STUB_REASON": REASON,
        **env,
    }
    if reason is not None:
        settings["SIGMARAIL_OWNER_APPROVED_REBUILD"] = reason
    result = subprocess.run(["bash", str(folder / "scripts" / "data-rebuild.sh"), *command],
                            env=settings, capture_output=True, text=True, timeout=60)
    return result, log.read_text().splitlines()


START = ("start", "--", "--mode", "prod", "--metrics")


def _checkout(tmp_path: Path) -> Path:
    """Where the rebuild's code goes by default: beside the work folder, not in it."""
    return tmp_path / "sigmarail-rebuild"


def test_start_refuses_while_the_route_to_clickhouse_is_down(work, tmp_path):
    result, calls = _run(work, tmp_path, *START, ROUTE_DOWN="1")

    assert result.returncode == 1
    assert "clickhouse-route is not running, so data-rebuild could not reach ClickHouse" in result.stderr
    assert not any(" run " in call for call in calls)
    assert not _checkout(tmp_path).exists(), "no checkout or branch is made for a rebuild that cannot start"


@pytest.mark.parametrize("reason", [None, "", "  "])
def test_start_refuses_without_the_owners_reason_before_docker_or_git_is_touched(work, tmp_path, reason):
    result, calls = _run(work, tmp_path, *START, reason=reason)

    assert result.returncode == 2
    assert "needs the owner's yes for this run, with the reason" in result.stderr
    assert calls == []
    assert not _checkout(tmp_path).exists()
    assert _git(work, "branch", "--list", "rebuild/*") == ""


@pytest.mark.parametrize("running, busy, message", [
    ("data-rebuild", {}, "A rebuild is already running"),
    ("data-updater", {}, "The nightly updater is running"),
    ("data-dev", {"BUSY_id_data_dev": "python -m sigmarail.load --mode prod"},
     "data-dev 7 python -m sigmarail.load --mode prod"),
])
def test_start_refuses_while_another_writer_runs(work, tmp_path, running, busy, message):
    result, calls = _run(work, tmp_path, *START, RUNNING=running, **busy)

    assert result.returncode == 3
    assert message in result.stderr
    assert not any(call.startswith(("compose", "rm", "stop")) for call in calls)
    assert not _checkout(tmp_path).exists()


def test_start_runs_one_detached_populate_from_a_new_branch_cut_from_staging(work, tmp_path):
    staging = _git(work, "rev-parse", "staging")

    # The development container idles with no job in it: that does not block a rebuild.
    result, calls = _run(work, tmp_path, *START, RUNNING="data-dev", EXITED="data-rebuild")

    assert result.returncode == 0, result.stderr
    checkout = _checkout(tmp_path)
    branch = _git(checkout, "branch", "--show-current")
    assert branch.startswith("rebuild/20") and branch.endswith("Z")
    assert _git(checkout, "rev-parse", "HEAD") == staging
    assert (checkout / "src" / "sigmarail" / "staged.py").read_text() == "STAGED = 1\n"
    assert _git(work, "branch", "--show-current") == "staging", "the work folder keeps its branch"
    compose = [call for call in calls if call.startswith("compose ")]
    assert compose == [
        f"compose --project-directory {work}/deploy -f {work}/deploy/compose.primary.yml "
        "--profile data-rebuild run -d --no-deps data-rebuild --mode prod --metrics"
    ]
    assert calls[-4:] == [
        f"reason={REASON}",
        f"branch={branch}",
        f"revision=rebuild-{staging[:7]}",
        f"checkout={checkout}",
    ]
    # Only the last rebuild's finished container is removed; nothing is stopped.
    assert [call for call in calls if call.startswith(("rm", "stop"))] == ["rm old-data-rebuild"]


def test_start_cuts_the_rebuild_from_the_branch_named(work, tmp_path):
    result, calls = _run(work, tmp_path, "start", "--branch", "fix/9-transform", "--", "--mode", "prod")

    assert result.returncode == 0, result.stderr
    checkout = _checkout(tmp_path)
    assert _git(checkout, "rev-parse", "HEAD") == _git(work, "rev-parse", "fix/9-transform")
    assert (checkout / "src" / "sigmarail" / "transform.py").read_text() == "FIX = 9\n"
    assert not (checkout / "src" / "sigmarail" / "staged.py").exists()
    assert _git(checkout, "branch", "--show-current").startswith("rebuild/")
    assert calls[-5].endswith(" run -d --no-deps data-rebuild --mode prod")


def test_a_second_rebuild_reuses_the_checkout_on_a_new_branch_and_refuses_uncommitted_code(work, tmp_path):
    _run(work, tmp_path, *START)
    checkout = _checkout(tmp_path)
    (checkout / "src" / "sigmarail" / "scratch.py").write_text("X = 1\n")

    refused, calls = _run(work, tmp_path, *START)

    assert refused.returncode == 2
    assert "a rebuild runs committed code only" in refused.stderr
    assert not any(call.startswith("compose") for call in calls)

    (checkout / "src" / "sigmarail" / "scratch.py").unlink()
    (work / "src" / "sigmarail" / "later.py").write_text("LATER = 2\n")
    _git(work, "add", "src/sigmarail/later.py")
    _git(work, "commit", "-qm", "later staged work")
    time.sleep(1.1)  # the branch is named for the second it is cut in
    again, _ = _run(work, tmp_path, *START)

    assert again.returncode == 0, again.stderr
    assert _git(checkout, "rev-parse", "HEAD") == _git(work, "rev-parse", "staging")
    assert (checkout / "src" / "sigmarail" / "later.py").read_text() == "LATER = 2\n"


def test_start_refuses_a_checkout_inside_the_work_folder(work, tmp_path):
    result, calls = _run(work, tmp_path, *START, SIGMARAIL_REBUILD_CHECKOUT=str(work / "rebuild"))

    assert result.returncode == 2
    assert "is the work folder or inside it" in result.stderr
    assert not (work / "rebuild").exists()
    assert not any(call.startswith("compose") for call in calls)


def test_start_refuses_a_base_that_lacks_work_on_main(work, tmp_path):
    _git(work, "switch", "-q", "main")
    (work / "src" / "sigmarail" / "hotfix.py").write_text("HOT = 1\n")
    _git(work, "add", ".")
    _git(work, "commit", "-qm", "hotfix on main")
    _git(work, "push", "-q", "origin", "main")
    _git(work, "switch", "-q", "staging")

    result, calls = _run(work, tmp_path, *START)

    assert result.returncode == 2
    assert "origin/main has work staging lacks" in result.stderr
    assert not any(call.startswith("compose") for call in calls)
    assert not _checkout(tmp_path).exists()


@pytest.mark.parametrize("command", [("start", "--mode", "prod"), ("start", "--"), ("start", "--branch")])
def test_start_needs_populate_arguments_after_the_separator(work, tmp_path, command):
    result, calls = _run(work, tmp_path, *command)

    assert result.returncode == 2
    assert calls == []


def test_start_is_the_leads_and_only_from_the_work_folder(work, tmp_path):
    second = tmp_path / "second"
    _git(work, "worktree", "add", "-q", "-b", "fix/1-other", str(second))

    elsewhere, calls = _run(second, tmp_path, *START)
    assert elsewhere.returncode == 2
    assert "secondary worktree" in elsewhere.stderr
    assert calls == []

    not_lead, calls = _run(work, tmp_path, *START, SIGMARAIL_LEAD_DATA_STEP="")
    assert not_lead.returncode == 2
    assert "Only the Lead" in not_lead.stderr
    assert calls == []


def test_stop_stops_only_the_running_rebuild_container(work, tmp_path):
    result, calls = _run(work, tmp_path, "stop", RUNNING="data-dev data-updater data-rebuild", EXITED="data-rebuild")

    assert result.returncode == 0, result.stderr
    assert [call for call in calls if not call.startswith("ps ")] == ["stop id-data-rebuild"]

    idle, calls = _run(work, tmp_path, "stop", RUNNING="data-dev data-updater")
    assert idle.returncode == 0
    assert idle.stdout == "No rebuild is running.\n"
    assert [call for call in calls if not call.startswith("ps ")] == []


def test_status_prints_the_branch_commit_reason_time_and_last_log_line_and_only_reads(work, tmp_path):
    result, calls = _run(work, tmp_path, "status", RUNNING="data-rebuild", reason=None)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "branch rebuild/20261230T010203Z at rebuild-abc1234",
        f"reason: {REASON}",
        "started 2026-12-30T01:02:03Z",
        "state: Up 3 hours",
        "last log line: populate: 41 of 97 tables",
    ]
    assert {call.split()[0] for call in calls} == {"ps", "inspect", "logs"}

    none, _ = _run(work, tmp_path, "status", reason=None)
    assert none.stdout == "No rebuild container.\n"


def _service() -> dict:
    compose = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text(encoding="utf-8"))
    return compose["services"]["data-rebuild"]


def _entrypoint(tmp_path: Path, *arguments: str, **settings: str) -> subprocess.CompletedProcess:
    """Run the service's entrypoint as Docker would, after Compose's own ``$$`` to ``$``."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "python").write_text('#!/bin/sh\necho "python $*"\n')
    (stubs / "python").chmod(0o755)
    command = [part.replace("$$", "$") for part in _service()["entrypoint"]] + list(arguments)
    return subprocess.run(command, env={"PATH": f"{stubs}{os.pathsep}/usr/bin:/bin", **settings},
                          capture_output=True, text=True, timeout=30)


def test_the_containers_first_log_line_is_the_owners_reason_then_the_populate(tmp_path):
    result = _entrypoint(tmp_path, "--mode", "prod", "--metrics", SIGMARAIL_OWNER_APPROVED_REBUILD=REASON,
                         SIGMARAIL_BUILD_BRANCH="rebuild/20261230T010203Z", SIGMARAIL_BUILD_REVISION="rebuild-abc1234")

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        f"Rebuild approved by the owner: {REASON} (branch rebuild/20261230T010203Z, rebuild-abc1234; "
        "sigmarail.populate --mode prod --metrics)",
        "python -m sigmarail.populate --mode prod --metrics",
    ]


@pytest.mark.parametrize("arguments, settings", [
    (("--mode", "prod"), {}),
    (("--mode", "prod"), {"SIGMARAIL_OWNER_APPROVED_REBUILD": ""}),
    ((), {"SIGMARAIL_OWNER_APPROVED_REBUILD": REASON}),
])
def test_the_container_itself_runs_nothing_without_a_reason_and_arguments(tmp_path, arguments, settings):
    result = _entrypoint(tmp_path, *arguments, **settings)

    assert result.returncode == 2
    assert result.stdout == "", "populate is not started"
    assert "needs the owner's yes with a reason" in result.stderr


def test_the_service_is_profile_gated_and_mounts_only_the_rebuild_checkout():
    service = _service()

    assert service["profiles"] == ["data-rebuild"]
    assert service["restart"] == "no"
    assert service["command"] == []
    assert service["image"] == "sigmarail/data-updater:main"
    assert service["environment"]["PYTHONPATH"] == "/work"
    fallback = "${SIGMARAIL_REBUILD_CHECKOUT:-/tmp/sigmarail-rebuild-not-configured}"
    assert service["volumes"] == [
        "sigmarail_data_updater:/var/lib/sigmarail",
        "${SIGMARAIL_MARKETPARQUET_DIR:-/tmp/sigmarail-marketparquet-not-configured}:/mnt/marketparquet:ro",
        f"{fallback}/src/sigmarail:/work/sigmarail:ro",
        f"{fallback}/packages/sigmarail-spec/src/sigmarail_spec:/work/sigmarail_spec:ro",
    ]
