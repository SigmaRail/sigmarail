"""The paper runner starts from Compose with its ClickHouse settings and its price key (#1585).

The Compose entrypoint runs in ``sh`` with a stub ``python`` that records what the runner would
be given. ``scripts/paper-runner.sh`` runs with stub ``docker`` and credential ``python``
executables, so no Docker or Keychain is used.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ALPACA = '{"api_key": "stub-key", "api_secret": "stub-secret"}'

RUNNER_STUB = r"""#!/bin/sh
{
  echo "args=$*"
  for name in CLICKHOUSE_USER CLICKHOUSE_PASSWORD CLICKHOUSE_DATABASE CLICKHOUSE_HTTP_PORT CLICKHOUSE_PORT; do
    eval "echo $name=\${$name-unset}"
  done
} > "$STUB_LOG"
"""

DOCKER_STUB = r"""#!/usr/bin/env bash
# Records every docker call, and for compose whether the price key was in its environment. The
# route check only reads, so it is answered and not recorded; STUB_ROUTE_DOWN stops the route.
case "$*" in
  *" config paper-runner") echo "      SIGMARAIL_CLICKHOUSE_HOST: clickhouse-route"; exit 0 ;;
  ps*service=clickhouse-route*) [[ -n "${STUB_ROUTE_DOWN:-}" ]] || echo routecontainer; exit 0 ;;
esac
{
  echo "docker $*"
  [[ "$1" == compose ]] && echo "alpaca=${SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS:-}"
} >> "$STUB_LOG"
exit 0
"""

PYTHON_STUB = r"""#!/usr/bin/env bash
case "$*" in
  *get_clickhouse_credentials*) echo '{"user": "u", "password": "p"}' ;;
  *'value.get("user"'*) echo u ;;
  *'value.get("password"'*) echo p ;;
  *get_sharadar_api_key*) echo k ;;
  *get_studio_alpaca_credentials_json*) echo "${STUB_ALPACA:-{\}}" ;;
  *) echo '{}' ;;
esac
"""


def _service() -> dict:
    compose = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text(encoding="utf-8"))
    return compose["services"]["paper-runner"]


def _entrypoint(tmp_path: Path, **settings: str) -> tuple[subprocess.CompletedProcess, dict[str, str]]:
    """Run the service's entrypoint as Docker would, after Compose's own ``$$`` to ``$``."""
    entrypoint = _service()["entrypoint"]
    assert isinstance(entrypoint, list), "the entrypoint is a shell script that maps the settings"
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "python").write_text(RUNNER_STUB)
    (stubs / "python").chmod(0o755)
    log = tmp_path / "runner.log"
    env = {"PATH": f"{stubs}{os.pathsep}/usr/bin:/bin", "STUB_LOG": str(log), **settings}
    result = subprocess.run([part.replace("$$", "$") for part in entrypoint], env=env,
                            capture_output=True, text=True, timeout=30)
    seen = dict(line.split("=", 1) for line in log.read_text().splitlines()) if log.exists() else {}
    return result, seen


def test_the_entrypoint_gives_the_runner_backend_envs_clickhouse_settings(tmp_path):
    result, seen = _entrypoint(
        tmp_path, SIGMARAIL_CLICKHOUSE_USER="reader", SIGMARAIL_CLICKHOUSE_PASSWORD="pw 1",
        SIGMARAIL_CLICKHOUSE_DATABASE="warehouse", SIGMARAIL_CLICKHOUSE_HTTP_PORT="18123")

    assert result.returncode == 0, result.stderr
    assert seen == {
        "args": "-m sigmarail_lab.live.paper_runner",
        "CLICKHOUSE_USER": "reader",
        "CLICKHOUSE_PASSWORD": "pw 1",
        "CLICKHOUSE_DATABASE": "warehouse",
        "CLICKHOUSE_HTTP_PORT": "18123",
        "CLICKHOUSE_PORT": "18123",
    }


def test_the_entrypoint_uses_the_workers_database_and_port_when_backend_env_names_none(tmp_path):
    result, seen = _entrypoint(tmp_path, SIGMARAIL_CLICKHOUSE_USER="reader", SIGMARAIL_CLICKHOUSE_PASSWORD="pw")

    assert result.returncode == 0, result.stderr
    assert (seen["CLICKHOUSE_DATABASE"], seen["CLICKHOUSE_HTTP_PORT"], seen["CLICKHOUSE_PORT"]) == (
        "sigmarail", "8123", "8123")


@pytest.mark.parametrize("given, missing", [
    ({"SIGMARAIL_CLICKHOUSE_PASSWORD": "pw"}, "SIGMARAIL_CLICKHOUSE_USER"),
    ({"SIGMARAIL_CLICKHOUSE_USER": "reader"}, "SIGMARAIL_CLICKHOUSE_PASSWORD"),
    ({"SIGMARAIL_CLICKHOUSE_USER": "reader", "SIGMARAIL_CLICKHOUSE_PASSWORD": ""}, "SIGMARAIL_CLICKHOUSE_PASSWORD"),
])
def test_the_entrypoint_stops_before_the_runner_when_a_credential_is_missing(tmp_path, given, missing):
    result, seen = _entrypoint(tmp_path, **given)

    assert result.returncode != 0
    assert f"{missing} is required" in result.stderr
    assert seen == {}, "the runner is not started"
    assert "pw" not in result.stderr and "reader" not in result.stderr


@pytest.fixture
def script(tmp_path: Path):
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    for name in ("paper-runner.sh", "data-secrets.sh"):
        shutil.copy2(ROOT / "scripts" / name, work / "scripts" / name)
    (work / "deploy").mkdir()
    (work / "deploy" / "compose.primary.yml").write_text("name: sigmarail\n")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "docker").write_text(DOCKER_STUB)
    (stubs / "docker").chmod(0o755)
    python = tmp_path / "credentials-python"
    python.write_text(PYTHON_STUB)
    python.chmod(0o755)
    log = tmp_path / "docker.log"
    env = {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "STUB_LOG": str(log),
        "SIGMARAIL_CREDENTIALS_PYTHON": str(python),
        "SIGMARAIL_ALPACA_PROFILE_FILE": str(tmp_path / "no-profile"),
    }

    def run(*args: str, **extra: str):
        result = subprocess.run(["bash", str(work / "scripts" / "paper-runner.sh"), *args], cwd=work,
                                env={**env, **extra}, capture_output=True, text=True, timeout=60)
        return result, (log.read_text().splitlines() if log.exists() else [])

    run.compose = f"docker compose --project-directory {work}/deploy -f {work}/deploy/compose.primary.yml --profile paper"
    return run


def test_up_replaces_only_the_runners_container_and_hands_compose_the_price_key(script):
    result, calls = script("up", SIGMARAIL_ALPACA_PROFILE_ID="profile-1", STUB_ALPACA=ALPACA)

    assert result.returncode == 0, result.stderr
    # The one docker call: no stop, rm, down or orphan removal, so no paper deployment is touched.
    assert calls == [
        f"{script.compose} up -d --no-build --no-deps --force-recreate paper-runner",
        f"alpaca={ALPACA}",
    ]
    assert "stub-key" not in result.stdout + result.stderr
    assert "stub-secret" not in result.stdout + result.stderr


def test_up_refuses_without_a_saved_price_key(script):
    result, calls = script("up")

    assert result.returncode == 2
    assert "The paper runner needs the Alpaca price key" in result.stderr
    assert calls == [], "nothing is started or replaced"


def test_up_refuses_while_the_route_to_clickhouse_is_down(script):
    result, calls = script("up", SIGMARAIL_ALPACA_PROFILE_ID="profile-1", STUB_ALPACA=ALPACA, STUB_ROUTE_DOWN="1")

    assert result.returncode == 1
    assert "clickhouse-route is not running, so paper-runner could not reach ClickHouse" in result.stderr
    assert calls == [], "the running container is left as it is"


def test_status_only_reads(script):
    result, calls = script("status")

    assert result.returncode == 0, result.stderr
    assert calls == [
        f"{script.compose} ps paper-runner",
        "alpaca={}",
        "docker ps --filter label=org.sigmarail.purpose=live --format {{.Names}}\\t{{.Status}}",
    ]


@pytest.mark.parametrize("args", [(), ("stop",), ("down",), ("rm",)])
def test_any_other_command_prints_the_usage_and_calls_no_docker(script, args):
    result, calls = script(*args)

    assert result.returncode == 2
    assert "Usage:" in result.stdout
    assert calls == []
