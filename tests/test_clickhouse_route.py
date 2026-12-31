"""Services reach ClickHouse through one route that prefers the cable and falls back to the tailnet (#1269)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "deploy" / "compose.primary.yml"
ROUTE_CONFIG = ROOT / "deploy" / "clickhouse-route.cfg"
ADDRESS_VARIABLES = (
    "SIGMARAIL_CLICKHOUSE_HOST",
    "CLICKHOUSE_DOCKER_HOST",
    "SIGMARAIL_DATABASE_HOST",
)


def _services() -> dict:
    return yaml.safe_load(COMPOSE.read_text())["services"]


def test_every_clickhouse_address_defaults_to_the_route() -> None:
    found = []
    for name, service in _services().items():
        for variable in ADDRESS_VARIABLES:
            value = (service.get("environment") or {}).get(variable)
            if value is not None:
                found.append((name, variable))
                assert value == "${SIGMARAIL_CLICKHOUSE_ADDR:-clickhouse-route}", (name, variable)
    # backend, backtest-worker (two), paper-runner (two), data-updater, and data-dev and
    # data-rebuild, which take the updater's settings
    assert len(found) == 8


def test_the_route_publishes_only_the_funnel_port_on_loopback() -> None:
    route = _services()["clickhouse-route"]
    assert route["ports"] == ["127.0.0.1:8768:8768"]
    assert route["environment"]["CH_CABLE_ADDR"].endswith(":-10.77.0.2}")
    assert "100.119.55.109" in route["environment"]["CH_TAILNET_ADDR"]


def test_each_port_prefers_the_cable_and_backs_up_to_the_tailnet() -> None:
    config = ROUTE_CONFIG.read_text()
    for port in ("8123", "9000", "8768"):
        cable = re.search(rf'server cable\s+"\$\{{CH_CABLE_ADDR\}}":{port} check\n', config)
        tailnet = re.search(rf'server tailnet "\$\{{CH_TAILNET_ADDR\}}":{port} check backup\n', config)
        assert cable and tailnet, port


def _settings() -> list[str]:
    lines = (line.split("#")[0].split() for line in ROUTE_CONFIG.read_text().splitlines())
    return [" ".join(words) for words in lines if words]


def test_the_check_only_opens_a_connection() -> None:
    """A server too busy to answer a request must not look like a dead cable."""
    assert [line for line in _settings() if "httpchk" in line or "tcp-check" in line] == []


def test_a_cable_fails_six_checks_before_its_connections_are_closed() -> None:
    settings = _settings()
    assert "timeout connect 5s" in settings
    assert "default-server inter 10s fall 6 rise 3 on-marked-down shutdown-sessions" in settings


def test_starting_an_app_service_starts_the_route() -> None:
    services = _services()
    for name in ("backend", "backtest-worker", "paper-runner"):
        assert services[name]["depends_on"]["clickhouse-route"] == {"condition": "service_started"}, name


def test_a_deploy_starts_a_missing_route_before_it_recreates_a_service() -> None:
    script = (ROOT / "scripts" / "deploy-on-merge.sh").read_text()
    loop = script[script.index("for svc in $SERVICES; do"):]
    route = loop.index('ensure_route "$NEW"')
    assert loop.index('[ "$DRY_RUN" = 1 ]') < route < loop.index("scripts/data-updater.sh up")
    assert route < loop.index('compose_up "$NEW" --no-build --no-deps "$svc"')


@pytest.mark.parametrize(
    "before, after, code, starts",
    [
        ("running", "running", 0, []),
        ("exited", "running", 0, ["rev --no-deps --no-recreate clickhouse-route"]),
        ("restarting", "restarting", 1, ["rev --no-deps --no-recreate clickhouse-route"]),
    ],
)
def test_a_deploy_needs_a_route_that_stays_up(tmp_path: Path, before, after, code, starts) -> None:
    script = (ROOT / "scripts" / "deploy-on-merge.sh").read_text()
    functions = script[script.index("route_running() {"):script.index("log_issue() {")]
    state, log = tmp_path / "state", tmp_path / "log"
    state.write_text(before)
    log.write_text("")
    # Docker lists a restarting container unless only running ones are asked for.
    program = f"""
sleep() {{ :; }}
docker() {{
  case "$(cat {state}) $*" in
    running*|restarting*) [[ "$(cat {state})" = restarting && "$*" = *status=running* ]] || echo id ;;
  esac
}}
compose_up() {{ echo "$*" >> {log}; printf {after} > {state}; }}
{functions}
ensure_route rev
"""
    result = subprocess.run(["/bin/bash", "-c", program], capture_output=True, text=True, check=False)
    assert (result.returncode, log.read_text().splitlines()) == (code, starts), result.stderr
