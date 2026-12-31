"""`scripts/data-dev.sh`: the work folder's code runs in the development container (ADR 0133)."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

# A stand-in for docker: it records each call, names a container per Compose service, and
# answers the running-job probe from BUSY_<container>. `compose config` names the ClickHouse
# address in ADDRESS.
FAKE_DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$DOCKER_LOG"
case "$1" in
  ps)
    # A one-off container is listed only when the caller did not filter one-off ones out.
    # A restarting one is listed unless the caller asked for running ones only.
    for service in data-dev data-updater data-rebuild clickhouse-route; do
      if [[ "$*" == *"service=$service"* ]]; then
        [[ "${RESTARTING:-}" == "$service" && "$*" != *status=running* ]] && echo "id-$service"
        [[ " $RUNNING " == *" $service "* ]] && echo "id-$service"
        [[ " $RUNNING " == *" $service-oneoff "* && "$*" != *oneoff=False* ]] && echo "id-$service-oneoff"
      fi
    done ;;
  exec)
    if [[ "$3" == python && "$4" == -c ]]; then
      name="BUSY_${2//-/_}"; [[ -n "${!name:-}" ]] && echo "${@: -1} 7 ${!name}"
    fi ;;
  compose)
    [[ "$*" == *" config data-dev" ]] && echo "      SIGMARAIL_DATABASE_HOST: ${ADDRESS:-clickhouse-route}" ;;
esac
exit 0
"""


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """A work folder that carries the scripts, level with its origin's main."""
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    for name in ("data-dev.sh", "data-secrets.sh"):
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
    return work


def _run(folder: Path, tmp_path: Path, *command: str, running: str = "data-dev data-updater", **env: str):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    result = subprocess.run(
        ["bash", str(folder / "scripts" / "data-dev.sh"), *command],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "SIGMARAIL_LEAD_DATA_STEP": "1",
            "SIGMARAIL_CREDENTIALS_PYTHON": sys.executable,
            "DOCKER_LOG": str(log),
            "RUNNING": running,
            **env,
        },
        capture_output=True,
        text=True,
    )
    return result, log.read_text().splitlines()


def _compose_changes(calls: list[str]) -> list[str]:
    """The Compose calls that change a container; `config` only reads."""
    commands = [call.split(" --profile data-dev ")[1] for call in calls if call.startswith("compose ")]
    return [command for command in commands if not command.startswith("config ")]


@pytest.mark.parametrize("command", [["up"], ["run", "sigmarail.populate"]])
def test_a_secondary_worktree_is_refused_before_docker_is_touched(work: Path, tmp_path: Path, command):
    second = tmp_path / "second"
    _git(work, "worktree", "add", "-q", "-b", "fix/1-other", str(second))

    result, calls = _run(second, tmp_path, *command)

    assert result.returncode == 2
    assert "secondary worktree" in result.stderr
    assert calls == []


def test_run_executes_the_module_in_the_development_container_only(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "run", "sigmarail.populate", "--mode", "prod", "--plan")

    assert result.returncode == 0, result.stderr
    module_runs = [call for call in calls if " python -m " in call]
    assert len(module_runs) == 1
    assert module_runs[0].startswith("exec -e SIGMARAIL_BUILD_REVISION=dev-")
    assert module_runs[0].endswith(" id-data-dev python -m sigmarail.populate --mode prod --plan")
    assert not any(call.startswith("cp ") for call in calls)


def test_run_passes_standard_input_only_to_a_module_told_to_read_it(work: Path, tmp_path: Path):
    _, calls = _run(work, tmp_path, "run", "sigmarail.broker_sync", "load", "--from", "-")

    (module_run,) = [call for call in calls if " python -m " in call]
    assert module_run.startswith("exec -i -e SIGMARAIL_BUILD_REVISION=dev-")
    assert module_run.endswith(" id-data-dev python -m sigmarail.broker_sync load --from -")


@pytest.mark.parametrize("busy", ["BUSY_id_data_dev", "BUSY_id_data_updater", "BUSY_id_data_rebuild"])
def test_run_refuses_while_a_job_runs_in_any_data_container(work: Path, tmp_path: Path, busy):
    result, calls = _run(work, tmp_path, "run", "sigmarail.populate", running="data-dev data-updater data-rebuild",
                         **{busy: "sigmarail-populate --rebuild"})

    assert result.returncode == 3
    assert "one writer at a time" in result.stderr
    assert "sigmarail-populate --rebuild" in result.stderr
    assert not any(" python -m " in call for call in calls)


@pytest.mark.parametrize(
    "command, busy",
    [
        ("python -m sigmarail.broker_sync load --from -", True),
        ("python -m sigmarail.populate --mode prod", True),
        ("python -m sigmarail.exact_returns build --tickers SPLT", True),
        ("sigmarail-exact-returns build --tickers SPLT", True),
        ("python -m sigmarail.component_fill --tickers SPLT", True),
        ("sleep infinity", False),
    ],
)
def test_the_probe_sees_every_kind_of_data_job(monkeypatch, capsys, command, busy):
    script = (SCRIPTS / "data-dev.sh").read_text()
    probe = re.search(r"python -c '\n(.*?)\n' \"\$service\"", script, re.DOTALL)[1]
    monkeypatch.setattr(os, "listdir", lambda path: ["7", "uptime"])
    monkeypatch.setattr(sys, "argv", ["-c", "data-dev"])

    exec(probe, {"open": lambda path, mode: io.BytesIO(command.replace(" ", "\0").encode())})

    assert capsys.readouterr().out == (f"data-dev 7 {command}\n" if busy else "")


def test_run_needs_the_development_container(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "run", "sigmarail.populate", running="data-updater")

    assert result.returncode == 1
    assert "scripts/data-dev.sh up" in result.stderr
    assert not any(call.startswith("exec") for call in calls)


def test_up_starts_only_the_development_service(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "up", running="data-updater clickhouse-route")

    assert result.returncode == 0, result.stderr
    assert _compose_changes(calls) == ["up -d --no-build --no-deps data-dev"]


def test_up_refuses_while_the_clickhouse_route_is_down(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "up", running="data-updater")

    assert result.returncode == 1
    assert "clickhouse-route is not running" in result.stderr
    assert "up -d --no-deps clickhouse-route" in result.stderr
    assert _compose_changes(calls) == []


def test_up_refuses_while_the_clickhouse_route_keeps_restarting(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "up", running="data-updater", RESTARTING="clickhouse-route")

    assert result.returncode == 1
    assert "clickhouse-route is not running" in result.stderr
    assert "docker logs sigmarail-clickhouse-route-1" in result.stderr
    assert _compose_changes(calls) == []


def test_up_needs_no_route_when_another_address_is_set(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "up", running="data-updater", ADDRESS="host.docker.internal")

    assert result.returncode == 0, result.stderr
    assert _compose_changes(calls) == ["up -d --no-build --no-deps data-dev"]


def test_without_the_lead_variable_nothing_runs(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "run", "sigmarail.populate", SIGMARAIL_LEAD_DATA_STEP="")

    assert result.returncode == 2
    assert calls == []


def test_run_refuses_while_a_hand_started_updater_run_is_going(work: Path, tmp_path: Path):
    result, calls = _run(
        work,
        tmp_path,
        "run",
        "sigmarail.populate",
        running="data-dev data-updater-oneoff",
        BUSY_id_data_updater_oneoff="daily-update.sh",
    )

    assert result.returncode == 3
    assert "daily-update.sh" in result.stderr
    assert not any(" python -m " in call for call in calls)


def test_stop_is_not_held_up_by_a_job_in_the_nightly_container(work: Path, tmp_path: Path):
    result, calls = _run(work, tmp_path, "stop", BUSY_id_data_updater="sigmarail-populate")

    assert result.returncode == 0, result.stderr
    assert any(call.endswith(" stop data-dev") for call in calls)


@pytest.mark.parametrize("command", ["up", "stop"])
def test_a_job_in_the_development_container_is_not_killed(work: Path, tmp_path: Path, command):
    result, calls = _run(
        work,
        tmp_path,
        command,
        running="data-dev data-updater clickhouse-route",
        BUSY_id_data_dev="sigmarail-populate",
    )

    assert result.returncode == 3
    assert _compose_changes(calls) == []


def test_every_script_that_looks_for_a_running_job_looks_for_the_same_ones():
    # The scan runs inside the container, so each script carries its own copy of the list.
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    lists = {
        name: next(line for line in (scripts / name).read_text().splitlines() if line.startswith("keys = ("))
        for name in ("data-dev.sh", "data-rebuild.sh", "data-updater.sh", "status.sh")
    }
    assert len(set(lists.values())) == 1, lists
