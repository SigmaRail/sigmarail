"""Save and restore the synthetic test database (runs with --sigmarail-clickhouse)."""

from __future__ import annotations

from pathlib import Path

import pytest

from sigmarail.testing.db_snapshot import restore, save, snapshot_key

DB = "snapshot_probe"
SCHEMA = [
    f"CREATE TABLE {DB}.prices (ticker LowCardinality(String), date Date, close Nullable(Float64), "
    "lastupdated DateTime, close_x2 Float64 MATERIALIZED coalesce(close, 0) * 2) "
    "ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)",
    f"CREATE TABLE {DB}.notes (id UInt32, body String) ENGINE = MergeTree ORDER BY id",
    f"CREATE VIEW {DB}.v AS SELECT ticker FROM {DB}.prices",
]


@pytest.fixture
def client(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("requires --sigmarail-clickhouse")
    import clickhouse_connect

    c = clickhouse_connect.get_client(host=sigmarail_clickhouse_service["host"],
                                      port=sigmarail_clickhouse_service["http_port"], username="default")
    c.command(f"DROP DATABASE IF EXISTS {DB}")
    c.command(f"CREATE DATABASE {DB}")
    for ddl in SCHEMA:
        c.command(ddl)
    yield c
    c.command(f"DROP DATABASE IF EXISTS {DB}")
    c.close()


def _state(c):
    return {
        "prices": c.query(f"SELECT ticker, date, close, lastupdated, close_x2 FROM {DB}.prices ORDER BY ticker, date, lastupdated").result_rows,
        "notes": c.query(f"SELECT id, body FROM {DB}.notes ORDER BY id").result_rows,
        "extra": c.query(f"SELECT x FROM {DB}.extra ORDER BY x").result_rows,
    }


def test_round_trip_restores_rows_and_missing_tables(client, tmp_path: Path):
    client.command(f"INSERT INTO {DB}.prices (ticker, date, close, lastupdated) VALUES "
                   "('SPY', '2024-01-02', 470.5, '2024-01-02 20:00:00'), ('SPY', '2024-01-02', 471.0, '2024-01-03 20:00:00'), "
                   "('QQQ', '2024-01-02', NULL, '2024-01-02 20:00:00')")
    client.command(f"INSERT INTO {DB}.notes VALUES (1, 'a'), (2, 'b')")
    client.command(f"CREATE TABLE {DB}.extra (x UInt8) ENGINE = MergeTree ORDER BY x")  # made during populate
    client.command(f"INSERT INTO {DB}.extra VALUES (7)")
    before = _state(client)
    folder = save(client, DB, tmp_path, "k1")
    assert (folder / "manifest.json").is_file()

    client.command(f"DROP DATABASE {DB}")
    client.command(f"CREATE DATABASE {DB}")
    for ddl in SCHEMA:
        client.command(ddl)
    client.command(f"INSERT INTO {DB}.notes VALUES (99, 'seeded by schema setup')")

    assert restore(client, DB, tmp_path, "k1") is True
    assert _state(client) == before


def test_restore_ignores_a_different_key(client, tmp_path: Path):
    save(client, DB, tmp_path, "old")
    assert restore(client, DB, tmp_path, "new") is False


def test_key_changes_with_inputs(tmp_path: Path, monkeypatch):
    root = tmp_path
    (root / "src/sigmarail").mkdir(parents=True)
    (root / "src/sigmarail/populate.py").write_text("a = 1\n")
    monkeypatch.delenv("SIGMARAIL_POPULATE_CHUNK_SIZE", raising=False)
    first = snapshot_key(root)
    assert snapshot_key(root) == first
    (root / "src/sigmarail/populate.py").write_text("a = 2\n")
    second = snapshot_key(root)
    assert second != first
    monkeypatch.setenv("SIGMARAIL_POPULATE_CHUNK_SIZE", "12m")
    assert snapshot_key(root) != second
