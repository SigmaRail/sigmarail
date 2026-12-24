"""Services reach ClickHouse through one route that prefers the cable and falls back to the tailnet (#1269)."""

from __future__ import annotations

import re
from pathlib import Path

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
    # backend, backtest-worker (two), paper-runner (two), data-updater, and data-dev, which
    # takes the updater's settings
    assert len(found) == 7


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


def test_a_dead_cable_closes_open_connections() -> None:
    config = ROUTE_CONFIG.read_text()
    assert "default-server inter 2s fall 2 rise 3 on-marked-down shutdown-sessions" in config
