"""The shared price + ratings join reads the newest ratings row of a key before a merge.

The populate replaces a rewritten key by inserting a newer row; until ClickHouse merges the
parts, the key has the old row and the new one. The screen presets must see only the new one.
"""

from __future__ import annotations

import os

import pytest

from sigmarail.features.l7_reads import PX_RT_FROM

DATABASE = "t_l7_reads_final"

SCHEMA = [
    """CREATE TABLE screener_price_tech_daily (
        ticker String, date Date, rs_rating Float64, lastupdated DateTime
    ) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)""",
    """CREATE TABLE screener_ratings_daily (
        ticker String, date Date, overall_score Float64, lastupdated DateTime
    ) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)""",
    "SYSTEM STOP MERGES screener_ratings_daily",
    "INSERT INTO screener_price_tech_daily VALUES ('AAA', '2026-12-10', 90, '2026-12-10 00:00:00')",
    # Inserted newest first, so the stale row is the last one written.
    "INSERT INTO screener_ratings_daily VALUES ('AAA', '2026-12-10', 75, '2026-12-11 00:00:00')",
    "INSERT INTO screener_ratings_daily VALUES ('AAA', '2026-12-10', 10, '2026-12-10 00:00:00')",
]


@pytest.mark.integration
def test_the_join_reads_the_newest_ratings_row_before_a_merge(global_client):
    import clickhouse_connect

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    admin = clickhouse_connect.get_client(host=host, port=port, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")
    admin.command(f"CREATE DATABASE {DATABASE}")
    try:
        client = clickhouse_connect.get_client(host=host, port=port, username="default", password="",
                                               database=DATABASE)
        for statement in SCHEMA:
            client.command(statement)
        assert client.command("SELECT count() FROM screener_ratings_daily") == 2

        # The presets' own settings (platform_tools.screen_preset).
        rows = client.query(
            f"SELECT px.ticker, rt.overall_score FROM {PX_RT_FROM} "
            "WHERE px.date = toDate('2026-12-10') AND rt.overall_score >= 70 "
            "SETTINGS allow_experimental_analyzer = 0"
        ).result_rows
        client.close()
        assert rows == [("AAA", 75.0)]
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")
        admin.close()
