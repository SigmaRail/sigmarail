"""Rows replaced by inserts and deletion markers, on a real ClickHouse (#1682).

``pytest --sigmarail-clickhouse tests/test_replace_rows_clickhouse.py`` runs it on the pinned test
image; without the option it runs on a private server from the ``clickhouse`` binary, if there is one.
"""
from __future__ import annotations

import shutil
import sys
from datetime import date
from pathlib import Path

import clickhouse_connect
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sigmarail import replace_rows as rr  # noqa: E402
from support.clickhouse_server import private_server  # noqa: E402

DATABASE = "replace_rows_test"
D1, D2, D3 = date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 2)  # two yearly partitions
SCOPE = "ticker = 'AAA' AND date BETWEEN '2025-01-01' AND '2026-12-31'"
#: 2100-01-01, a stored version far ahead of the clock.
FUTURE = 4102462800


@pytest.fixture(scope="module")
def server(sigmarail_clickhouse_service, tmp_path_factory):
    if sigmarail_clickhouse_service is not None:
        yield sigmarail_clickhouse_service["http_port"]
    elif shutil.which("clickhouse"):
        with private_server(tmp_path_factory.mktemp("clickhouse")) as port:
            yield port
    else:
        pytest.skip("needs --sigmarail-clickhouse or the clickhouse binary")


@pytest.fixture
def db(server):
    admin = clickhouse_connect.get_client(host="127.0.0.1", port=server, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")
    admin.command(f"CREATE DATABASE {DATABASE}")
    client = clickhouse_connect.get_client(
        host="127.0.0.1", port=server, username="default", password="", database=DATABASE)
    client.command(
        "CREATE TABLE prices (ticker String, date Date, close Nullable(Float64), "
        "lastupdated DateTime('America/New_York') DEFAULT now(), build_id UInt64 DEFAULT 0, "
        "is_deleted UInt8 DEFAULT 0) "
        "ENGINE = ReplacingMergeTree(lastupdated, is_deleted) PARTITION BY toYear(date) ORDER BY (ticker, date)")
    client.command("SYSTEM STOP MERGES prices")  # every part stays, so FINAL does the work
    yield client
    admin.command(f"DROP DATABASE {DATABASE}")


def _select(ticker: str, closes: dict) -> str:
    return " UNION ALL ".join(
        f"SELECT '{ticker}' AS ticker, toDate('{day}') AS date, toFloat64({close}) AS close"
        for day, close in closes.items()) or "SELECT '' AS ticker, today() AS date, 0. AS close WHERE 0"


def _replace(client, closes: dict, build_id: int, scope: str = SCOPE, ticker: str = "AAA") -> int:
    return rr.replace_rows(client, "prices", scope=scope, selects=[_select(ticker, closes)],
                           columns=["ticker", "date", "close"], build_id=build_id)


def _live(client) -> list:
    return client.query("SELECT ticker, date, close, build_id FROM prices FINAL ORDER BY ticker, date").result_rows


def _count(client, where: str = "1") -> int:
    return client.query(f"SELECT count() FROM prices WHERE {where}").result_rows[0][0]


def _merge(client) -> None:
    client.command("SYSTEM START MERGES prices")
    client.command("OPTIMIZE TABLE prices FINAL")


class StopsBefore:
    """A client that fails on its ``n``th command, as a run stopped there would."""

    def __init__(self, client, n: int):
        self.client, self.left = client, n

    def query(self, *args, **kwargs):
        return self.client.query(*args, **kwargs)

    def command(self, *args, **kwargs):
        self.left -= 1
        if self.left == 0:
            raise ConnectionError("stopped")
        return self.client.command(*args, **kwargs)


def test_a_key_the_write_lacks_is_hidden_and_the_rest_replaced(db):
    _replace(db, {D1: 10, D2: 20, D3: 30}, build_id=1)
    _replace(db, {D1: 90}, build_id=1, scope="ticker = 'BBB'", ticker="BBB")

    _replace(db, {D1: 11, D3: 33}, build_id=2)

    live = [("AAA", D1, 11.0, 2), ("AAA", D3, 33.0, 2), ("BBB", D1, 90.0, 1)]
    assert _live(db) == live
    # Without FINAL the withdrawn day still shows its old row and its marker.
    assert db.query(f"SELECT close, is_deleted FROM prices WHERE ticker = 'AAA' AND date = '{D2}' "
                    "ORDER BY is_deleted").result_rows == [(20.0, 0), (None, 1)]
    _merge(db)
    assert _live(db) == live
    # The merge drops the old row and keeps the marker, so a late copy of the old row stays hidden.
    assert db.query(f"SELECT is_deleted FROM prices WHERE ticker = 'AAA' AND date = '{D2}'").result_rows == [(1,)]
    assert db.query("SELECT count() FROM system.mutations WHERE table = 'prices' "
                    f"AND database = '{DATABASE}'").result_rows == [(0,)]


def test_final_skipping_the_merge_across_partitions_honours_markers(db):
    _replace(db, {D1: 10, D2: 20, D3: 30}, build_id=1)
    _replace(db, {D1: 11}, build_id=2)
    assert db.query("SELECT date, close FROM prices FINAL",
                    settings={"do_not_merge_across_partitions_select_final": 1}).result_rows == [(D1, 11.0)]


def test_a_stock_removed_entirely_and_a_key_that_returns(db):
    _replace(db, {D1: 10, D2: 20}, build_id=1)
    _replace(db, {}, build_id=2)
    assert _live(db) == []
    assert _count(db, "is_deleted") == 2

    _replace(db, {}, build_id=3)
    assert _count(db, "is_deleted") == 2, "a key already marked got another marker"

    _replace(db, {D2: 21}, build_id=4)
    assert _live(db) == [("AAA", D2, 21.0, 4)]
    _merge(db)
    assert _live(db) == [("AAA", D2, 21.0, 4)]


def test_a_write_outranks_rows_stored_in_the_same_second_or_dated_ahead(db):
    db.command(f"INSERT INTO prices VALUES ('AAA', '{D1}', 10, {FUTURE}, 1, 0), ('AAA', '{D2}', 20, {FUTURE}, 1, 0)")
    # now() is far behind both rows, so without the version step neither write would win.
    first = _replace(db, {D1: 11}, build_id=2)
    second = _replace(db, {D2: 22}, build_id=3)
    third = _replace(db, {D1: 13}, build_id=4)
    assert (first, second, third) == (FUTURE + 1, FUTURE + 2, FUTURE + 3)
    assert _live(db) == [("AAA", D1, 13.0, 4)]
    _merge(db)
    assert _live(db) == [("AAA", D1, 13.0, 4)]


@pytest.mark.parametrize("build_id", [2, 3], ids=["the same run id", "a new run id"])
def test_a_write_stopped_before_its_markers_is_finished_by_the_rerun(db, build_id):
    _replace(db, {D1: 10, D2: 20}, build_id=1)
    with pytest.raises(ConnectionError):
        _replace(StopsBefore(db, 2), {D1: 11, D3: 33}, build_id=2)
    # The rows are in and the marker is not: D2 still shows.
    assert _live(db) == [("AAA", D1, 11.0, 2), ("AAA", D2, 20.0, 1), ("AAA", D3, 33.0, 2)]

    # The source lost D3 before the rerun, so only the stopped write ever stored it.
    _replace(db, {D1: 12}, build_id=build_id)
    assert _live(db) == [("AAA", D1, 12.0, build_id)]


def test_a_write_in_two_selects_marks_only_what_neither_stored(db):
    _replace(db, {D1: 10, D2: 20, D3: 30}, build_id=1)
    rr.replace_rows(db, "prices", scope=SCOPE, selects=[_select("AAA", {D1: 11}), _select("AAA", {D3: 33})],
                    columns=["ticker", "date", "close"], build_id=2)
    assert _live(db) == [("AAA", D1, 11.0, 2), ("AAA", D3, 33.0, 2)]


def test_versions_that_tie_are_why_the_helper_never_ties(db):
    """What ClickHouse does with an equal version: the later insert wins, marker or row."""
    tie = f"{FUTURE}"
    db.command(f"INSERT INTO prices VALUES ('AAA', '{D1}', 10, {tie}, 1, 0)")
    db.command(f"INSERT INTO prices VALUES ('AAA', '{D1}', NULL, {tie}, 2, 1)")
    assert _live(db) == []
    db.command(f"INSERT INTO prices VALUES ('AAA', '{D1}', 12, {tie}, 3, 0)")
    assert _live(db) == [("AAA", D1, 12.0, 3)]
