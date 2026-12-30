"""The driver's deletes name their partition when there is one, are one mutation however many
partitions they touch, and delete the same rows (#1308).

A DELETE without a partition ran over all 2,500 parts of daily_metrics_derived, building its
NOT IN subquery once a part: 109 s a delete. One DELETE a partition instead was one mutation
each, about 2 s apiece even here, and ran the lineage tests past CI's 45 minutes. Each test
deletes from a synthetic monthly partitioned table and an unpartitioned one, and checks the
rows left, row by row, and the statements and mutations sent.
"""

from __future__ import annotations

import os
from dataclasses import replace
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


def _mutations(client, name):
    """The mutations the server was sent for table ``name``: one for each DELETE."""
    return client.query(
        "SELECT count() FROM system.mutations WHERE database = currentDatabase() AND table = {t:String}",
        parameters={"t": name},
    ).result_rows[0][0]


A_REWRITTEN = [("A", date(2024, 1, 2), 3), ("A", date(2024, 1, 2), 7)]


@pytest.mark.parametrize("partitioned, since, delete, left", [
    # Older rows in three months: one DELETE over the table, not one a month.
    (True, "2024-01-01", "DELETE FROM `t` WHERE ", A_REWRITTEN + [("C", date(2024, 3, 4), 7)]),
    # Only March holds an older row (B's 2024-03-01): the DELETE names that partition.
    (True, "2024-03-01", "DELETE FROM `t` IN PARTITION ID '202403' WHERE ",
     A_REWRITTEN + [("A", date(2024, 2, 5), 3), ("B", date(2024, 1, 9), 3), ("C", date(2024, 3, 4), 7)]),
    (False, "2024-01-01", "DELETE FROM `t` IN PARTITION ID 'all' WHERE ", A_REWRITTEN + [("C", date(2024, 3, 4), 7)]),
])
def test_a_chunk_delete_is_one_mutation_and_removes_the_same_rows(client, partitioned, since, delete, left):
    _table(client, "t", partitioned)
    sent = []
    driver = _driver(client, sent)
    node = _node("t")
    # Every older row from ``since`` goes but A's 2024-01-02, which this run rewrote: the merge
    # replaces it.
    driver._delete_rows(node, driver._not_rewritten(node, f"date >= '{since}'"))
    assert _left(client, "t") == left
    assert len(sent) == 1 and sent[0].startswith(delete), sent
    assert _mutations(client, "t") == 1
    # Run again: nothing matches, so nothing is sent.
    driver._delete_rows(node, driver._not_rewritten(node, f"date >= '{since}'"))
    assert len(sent) == 1 and _mutations(client, "t") == 1


@pytest.mark.parametrize("version", [None, "build_id"])
def test_a_table_of_many_parts_gets_a_delete_for_each_month_and_keeps_the_same_rows(client, monkeypatch, version):
    # With the part limit at zero the table counts as one of many parts (#1531).
    monkeypatch.setattr(lineage, "SPLIT_DELETE_PARTS", 0)
    _table(client, "t", True)
    sent = []
    driver = _driver(client, sent)
    # With a version column the condition holds the subquery that joins the older rows to
    # this run's; an earlier month's delete must not change what a later month's removes.
    node = replace(_node("t"), version=version)
    driver._delete_rows(node, driver._not_rewritten(node, "date >= '2024-01-01'"))
    # The same rows are left as after the one delete over the table.
    assert _left(client, "t") == A_REWRITTEN + [("C", date(2024, 3, 4), 7)]
    assert [x[:40] for x in sent] == [f"DELETE FROM `t` IN PARTITION ID '2024{m}'" for m in ("01", "02", "03")]
    assert _mutations(client, "t") == 3


@pytest.mark.parametrize("partitioned, delete", [
    # The orphans' rows are in January and March: one DELETE over the table.
    (True, "DELETE FROM `t` WHERE "),
    (False, "DELETE FROM `t` IN PARTITION ID 'all' WHERE "),
])
def test_an_orphan_delete_is_one_mutation_and_removes_the_same_rows(client, partitioned, delete):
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
    assert len(targets) == 1 and targets[0].startswith(delete), targets
    assert _mutations(client, "t") == 1
