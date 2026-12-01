from __future__ import annotations

from types import SimpleNamespace

import pytest

from sigmarail import database


class FakeClient:
    def __init__(self, tables: list[str]) -> None:
        self.tables = tables
        self.optimized: list[str] = []

    def query(self, sql: str) -> SimpleNamespace:
        if "FROM system.tables" in sql:
            return SimpleNamespace(result_rows=[(name,) for name in self.tables])
        if "FROM system.parts" in sql:
            return SimpleNamespace(result_rows=[("202611",)])
        return SimpleNamespace(result_rows=[(1,)])

    def command(self, sql: str) -> None:
        self.optimized.append(sql)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    fake = FakeClient(["daily_prices", "ext_price_5m", "ext_price_5m_load_log"])
    monkeypatch.setattr(database, "get_client", lambda: fake)
    monkeypatch.setattr(database, "get_database_config", lambda: SimpleNamespace(database="sigmarail_test"))
    return fake


def test_routine_optimize_leaves_the_five_minute_bars_to_background_merges(client: FakeClient) -> None:
    assert database.optimize_tables() is True
    assert client.optimized == [
        "OPTIMIZE TABLE daily_prices PARTITION '202611'",
        "OPTIMIZE TABLE ext_price_5m_load_log PARTITION '202611'",
    ]


def test_naming_the_five_minute_table_still_optimizes_it(client: FakeClient) -> None:
    assert database.optimize_tables(tables=["ext_price_5m"]) is True
    assert client.optimized == ["OPTIMIZE TABLE ext_price_5m PARTITION '202611'"]
