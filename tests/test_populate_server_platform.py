"""The conservative ClickHouse settings follow the server's OS, not the client's (#373)."""

import sys
from types import SimpleNamespace

from sigmarail.populate import DataPopulator


class _Client:
    def __init__(self, system=None, fail=False):
        self.system = system
        self.fail = fail
        self.queries = 0

    def query(self, sql):
        self.queries += 1
        if self.fail:
            raise ConnectionError("server unreachable")
        assert "system.build_options" in sql
        return SimpleNamespace(result_rows=[(self.system,)] if self.system else [])


def _populator(client):
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = client
    return pop


def test_a_linux_client_talking_to_a_macos_server_gets_the_macos_settings(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", raising=False)
    for name in ("SIGMARAIL_POPULATE_MAX_MEMORY_BYTES", "SIGMARAIL_POPULATE_MAX_THREADS",
                 "SIGMARAIL_POPULATE_COMPILE_AGGREGATES"):
        monkeypatch.delenv(name, raising=False)
    pop = _populator(_Client("Darwin"))

    settings = pop._populate_query_settings()

    assert settings["max_memory_usage"] == 4_000_000_000
    assert settings["max_threads"] == 4
    assert settings["max_block_size"] == 32768
    assert settings["compile_expressions"] == 0
    assert settings["compile_aggregate_expressions"] == 0
    assert settings["compile_sort_description"] == 0


def test_a_linux_server_keeps_the_linux_settings(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", raising=False)
    monkeypatch.delenv("SIGMARAIL_POPULATE_MAX_THREADS", raising=False)
    pop = _populator(_Client("Linux"))

    settings = pop._populate_query_settings()

    assert settings["max_threads"] == 6
    assert "compile_expressions" not in settings


def test_the_server_is_asked_once(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", raising=False)
    client = _Client("Darwin")
    pop = _populator(client)

    assert pop._server_is_darwin() and pop._server_is_darwin()
    assert client.queries == 1


def test_the_environment_overrides_the_server(monkeypatch):
    monkeypatch.setenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", "linux")
    client = _Client("Darwin")
    pop = _populator(client)

    assert pop._server_is_darwin() is False
    assert client.queries == 0


def test_an_unanswered_query_falls_back_to_the_client_platform(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    pop = _populator(_Client(fail=True))

    assert pop._server_is_darwin() is True


def test_a_failed_lookup_is_not_cached(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    client = _Client("Darwin", fail=True)
    pop = _populator(client)

    assert pop._server_is_darwin() is False
    client.fail = False
    assert pop._server_is_darwin() is True
    assert client.queries == 2


def test_an_empty_answer_is_treated_as_unanswered(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    client = _Client(None)
    pop = _populator(client)

    assert pop._server_is_darwin() is True
    assert pop._server_is_darwin() is True
    assert client.queries == 2


def test_an_unknown_override_asks_the_server(monkeypatch):
    monkeypatch.setenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", "macos")
    client = _Client("Darwin")
    pop = _populator(client)

    assert pop._server_is_darwin() is True
    assert client.queries == 1


def test_a_populator_without_a_client_falls_back(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_CLICKHOUSE_SERVER_OS", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    pop = DataPopulator.__new__(DataPopulator)

    assert pop._server_is_darwin() is False
