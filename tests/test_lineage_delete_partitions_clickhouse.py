"""The driver's deletes name the partitions they touch and delete the same rows (#1308).

A DELETE without a partition ran over all 2,500 parts of daily_metrics_derived, building its
NOT IN subquery once a part: 109 s a delete. Each test here deletes from a synthetic monthly
partitioned table and an unpartitioned one, and checks the rows left, row by row.
"""

from __future__ import annotations

import os
from datetime import date

import pytest

from sigmarail import lineage
from sigmarail.lineage import Node
from sigmarail.refresh_scope import Lookback, SourceRead, TransformLineage

pytestmark = pytest.mark.integration

DB = "t1308_delete_partitions"

# (ticker, date, build_id): build 7 is this run. A has an older row it rewrote (2024-01-02),
# one it did not (2024-02-05); B only older rows, in two months; C is this run's alone.
ROWS = [
    ("A", date(2024, 1, 2), 3), ("A", date(2024, 1, 2), 7), ("A", date(2024, 2, 5), 3),
    ("B", date(2024, 1, 9), 3), ("B", date(2024, 3, 1), 3), ("C", date(2024, 3, 4), 7),
]


@pytest.fixture(scope="module")
def client(sigmarail_clickhouse_service):
    if "SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT" not in os.environ:
        pytest.skip("needs the test ClickHouse (--sigmarail-clickhouse)")
    import clickhouse_connect
    from sigmarail.config import get_schema_files
    from sigmarail.sql_script import split_sql_statements

    def connect(database):
        return clickhouse_connect.get_client(
            host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
            port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
            username="default", password="", database=database,
        )

    admin = connect("default")
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = connect(DB)
    schema = next(p for p in get_schema_files() if p.name == "000-schema-lineage_work.sql")
    for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
        client.command(statement)
    yield client
    admin.command(f"DROP DATABASE IF EXISTS {DB}")


def _table(client, name, partitioned):
    client.command(f"DROP TABLE IF EXISTS {name}")
    client.command(
        f"CREATE TABLE {name} (ticker String, date Date, build_id UInt64) "
        f"ENGINE = MergeTree {'PARTITION BY toYYYYMM(date)' if partitioned else ''} "
        "ORDER BY (ticker, date)"
    )
    for row in ROWS:  # one part a row, as many small inserts leave a table
        client.insert(name, [row], column_names=["ticker", "date", "build_id"])


def _node(target, kind="ticker_period"):
    lineage_ = TransformLineage(target, ("sep",), "ticker" if kind == "ticker_period" else "date",
                                Lookback("all"), 0, (), {"sep": SourceRead(("close",))})
    return Node(spec=None, lineage=lineage_, target=target, kind=kind, date_column="date",
                keys=["ticker", "date"], columns=[], final=True, scoped=False, ranged=True,
                code_fp=1, replacing=True)


def _driver(client, sent):
    class Recording:
        def query(self, sql, **kwargs):
            return client.query(sql, **kwargs)

        def command(self, sql, **kwargs):
            sent.append(sql)
            return client.command(sql, **kwargs)

    driver = object.__new__(lineage.Driver)
    driver.client, driver.settings, driver.build_id, driver.build_text = Recording(), {}, 7, "7"
    driver.log = lambda *a: None
    return driver


def _left(client, name):
    return client.query(f"SELECT ticker, date, build_id FROM {name} ORDER BY ticker, date, build_id").result_rows


@pytest.mark.parametrize("partitioned, deletes", [
    (True, [f"DELETE FROM `t` IN PARTITION ID '{p}' WHERE " for p in ("202401", "202402", "202403")]),
    (False, ["DELETE FROM `t` IN PARTITION ID 'all' WHERE "]),
])
def test_a_chunk_delete_removes_the_same_rows_one_partition_at_a_time(client, partitioned, deletes):
    _table(client, "t", partitioned)
    sent = []
    driver = _driver(client, sent)
    node = _node("t")
    # Every older row goes but A's 2024-01-02, which this run rewrote: the merge replaces it.
    driver._delete_rows(node, driver._not_rewritten(node, "date >= '2024-01-01'"))
    assert _left(client, "t") == [("A", date(2024, 1, 2), 3), ("A", date(2024, 1, 2), 7), ("C", date(2024, 3, 4), 7)]
    assert [s[: len(d)] for s, d in zip(sent, deletes)] == deletes and len(sent) == len(deletes)
    # Run again: nothing matches, so nothing is sent.
    driver._delete_rows(node, driver._not_rewritten(node, "date >= '2024-01-01'"))
    assert len(sent) == len(deletes)


@pytest.mark.parametrize("partitioned, deletes", [
    (True, ["DELETE FROM `t` IN PARTITION ID '202401' WHERE ", "DELETE FROM `t` IN PARTITION ID '202403' WHERE "]),
    (False, ["DELETE FROM `t` IN PARTITION ID 'all' WHERE "]),
])
def test_an_orphan_delete_removes_the_same_rows_one_partition_at_a_time(client, partitioned, deletes):
    _table(client, "t", partitioned)
    client.command("TRUNCATE TABLE lineage_work")
    # Two orphan date pieces of round 1, and one of another round that must stay.
    client.insert("lineage_work", [
        ["7", "t", 1, "", date(2024, 1, 9), date(2024, 1, 9), "orphan"],
        ["7", "t", 1, "", date(2024, 3, 4), date(2024, 3, 4), "orphan"],
        ["7", "t", 2, "", date(2024, 2, 5), date(2024, 2, 5), "orphan"],
    ], column_names=["build_id", "target", "round", "ticker", "period_start", "period_end", "cause"])
    client.command("DROP TABLE IF EXISTS build_state")
    client.command("CREATE TABLE build_state (`table` String, kind String, ticker String, "
                   "period_start Date, period_end Date) ENGINE = ReplacingMergeTree "
                   "ORDER BY (`table`, kind, ticker, period_start)")
    sent = []
    driver = _driver(client, sent)
    pieces = driver._delete_orphans(_node("t", kind="date"), 1, 2)
    assert pieces == [(date(2024, 1, 9), date(2024, 1, 9)), (date(2024, 3, 4), date(2024, 3, 4))]
    assert _left(client, "t") == [
        ("A", date(2024, 1, 2), 3), ("A", date(2024, 1, 2), 7),
        ("A", date(2024, 2, 5), 3), ("B", date(2024, 3, 1), 3),
    ]
    targets = [s for s in sent if s.startswith("DELETE FROM `t`")]
    assert [s[: len(d)] for s, d in zip(targets, deletes)] == deletes and len(targets) == len(deletes)
