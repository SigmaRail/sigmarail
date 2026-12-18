"""SQL chunk planning matches the Python planner it replaced (ADR 0127 rule 2).

Random stale pieces go into ``lineage_work`` as a survey round; ``plan_work_sql`` plans the
next round in ClickHouse, and its chunks must be the reference planner's chunks that hold a
stale piece, each with the same dates and, for a scoped view, the same tickers.
"""

from __future__ import annotations

import os
import random
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import lineage
from tests.support.lineage_plan_reference import plan_chunks

pytestmark = pytest.mark.integration

DB = "t1279_lineage_work"
TODAY = date(2026, 12, 17)
COLUMNS = ["build_id", "target", "round", "chunk_no", "ticker", "period_start", "period_end",
           "cause", "chunk_start", "chunk_end"]


@pytest.fixture(scope="module")
def client(global_client):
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


def _pieces(rng, per_ticker):
    keys = set()
    tickers = [f"T{i:03d}" for i in range(rng.randint(1, 40))] if per_ticker else [""]
    for ticker in tickers:
        day = date(rng.randint(2015, 2026), rng.randint(1, 12), 1)
        for _ in range(rng.randint(1, 30)):
            start, end = fpm.piece_period(day, TODAY) if per_ticker else (day, day)
            if end <= TODAY:
                keys.add((ticker, start, end))
            day = end + timedelta(days=rng.choice([1, 1, 1, 5, 40, 400]))
            if day > TODAY:
                break
    return sorted(keys)


def _expected(node, keys, kind, **sizes):
    """The reference chunks that hold a stale piece, each with only its stale tickers."""
    chunks = plan_chunks(node, keys, TODAY, **sizes)
    if kind == "whole":
        return [(c.start, c.end, None) for c in chunks]
    out = []
    for c in chunks:
        inside = [k for k in keys if c.start <= k[1] <= c.end and (c.tickers is None or k[0] in c.tickers)]
        if inside:
            out.append((c.start, c.end, tuple(t for t in c.tickers if any(k[0] == t for k in inside))
                        if c.tickers is not None else None))
    return out


@pytest.mark.parametrize("seed", range(4))
def test_sql_planning_matches_the_python_planner(client, seed):
    rng = random.Random(seed)
    for case in range(40):
        kind = rng.choice(["scoped", "unscoped", "date", "whole"])
        node = SimpleNamespace(ranged=kind != "whole", per_ticker=kind != "date", scoped=kind == "scoped")
        keys = _pieces(rng, node.per_ticker)
        sizes = dict(chunk_days=rng.choice([None, 30, 400, 2920]),
                     scoped_days=rng.choice([None, 2920, 365]), ticker_batch=rng.choice([3, 250]))
        build = f"s{seed}c{case}"
        client.insert("lineage_work", [(build, "x", 0, 0, t, s, e, "new", s, e) for t, s, e in keys],
                      column_names=COLUMNS)
        client.command(lineage.plan_work_sql(node, build, "x", 0, 1, TODAY, **sizes))
        rows = client.query(
            "SELECT chunk_no, any(chunk_start), any(chunk_end), groupUniqArray(ticker), count() "
            f"FROM lineage_work WHERE build_id = '{build}' AND round = 1 GROUP BY chunk_no ORDER BY chunk_no"
        ).result_rows
        planned = [(r[1], r[2], tuple(sorted(r[3])) if node.scoped else None) for r in rows]
        assert planned == _expected(node, keys, kind, **sizes), (kind, sizes)
        assert sum(r[4] for r in rows) == len(keys)
