"""build_id on transform targets and the weekly lineage audit (ADR 0068 rule 10, #411).

The unit tests read the schema files and the SQL the modules build. The ClickHouse tests run with
``pytest --sigmarail-clickhouse`` on a synthetic source, view and target in their own database,
written through the populate's own chunk INSERT, with ``build_state`` from the schema file.
"""

from __future__ import annotations

import time
from datetime import date

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import lineage_audit as la
from sigmarail.build_id import BUILD_ID_COLUMN, NO_BUILD, build_id_text, new_build_id
from sigmarail.config import get_schema_contract, get_schema_files
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, discover_transform_specs, parse_transform
from tests.support.lineage_work import create_lineage_work, work_params

MODULES = ["analyst_estimates"]
TODAY = date(2026, 12, 7)


# --- schema ----------------------------------------------------------------------------------


def _targets():
    return sorted({spec.target for spec in discover_transform_specs(modules=MODULES) if spec.target})


def test_every_transform_target_has_build_id_last():
    tables = {table["name"]: table for table in get_schema_contract(MODULES)}
    targets = _targets()
    assert len(targets) >= 58
    missing = [t for t in targets if t not in tables]
    assert not missing, f"targets not in the schema contract: {missing}"
    wrong = {}
    for target in targets:
        columns = [(column["name"], column["type"]) for column in tables[target]["columns"]]
        # A table replaced by inserts ends with its marker; its inserts name their columns.
        if columns[-1] == ("is_deleted", "UInt8"):
            columns.pop()
        if columns[-1] != (BUILD_ID_COLUMN, "UInt64"):
            wrong[target] = columns[-1][0]
    # Last, so that a view inserted without a column list still lines up by position.
    assert not wrong, f"targets whose last column is not build_id UInt64: {wrong}"


def test_build_id_defaults_to_zero_in_every_create():
    texts = "\n".join(path.read_text() for path in get_schema_files(MODULES))
    line = "`build_id` UInt64 DEFAULT 0 COMMENT"
    assert texts.count(line) == len(_targets())


def test_only_transform_targets_have_build_id():
    with_column = {
        table["name"]
        for table in get_schema_contract(MODULES)
        if any(column["name"] == BUILD_ID_COLUMN for column in table["columns"])
    }
    assert with_column == set(_targets())


# --- the write path --------------------------------------------------------------------------


VIEW_DDL = """
CREATE VIEW IF NOT EXISTS xform_audit_demo AS
SELECT ticker, date, close * 2 AS doubled, now() AS lastupdated
FROM audit_src
WHERE date BETWEEN {chunk_start_date:Date} AND {chunk_end_date:Date}
  AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
COMMENT '{"order":1,"target":"audit_target","sources":["audit_src"],"chunk_size":"0m","grain":"ticker","lookback":0,"lookahead_sessions":0,"benchmarks":[],"reads":{"audit_src":["close"]}}'
"""

VIEW_WITH_COLUMNS = VIEW_DDL.replace("xform_audit_demo AS", "xform_audit_demo (ticker, date, doubled, lastupdated) AS")


#: The view reads its tickers from the populate's work table (ADR 0127).
WORK = {"work_build": "b1", "work_target": "audit_target", "work_round": 1, "work_chunk": 1,
        "work_parts": 1, "work_part": 0}


def _params(work=WORK):
    return {"chunk_start_date": "2026-01-01", "chunk_end_date": "2026-12-31", **work}


def test_chunk_insert_writes_the_build_id_through_the_view():
    spec = parse_transform(VIEW_DDL)
    assert chunk_insert_sql(spec, _params()).endswith(
        "SELECT * FROM xform_audit_demo(chunk_start_date='2026-01-01', chunk_end_date='2026-12-31', "
        "work_build='b1', work_target='audit_target', work_round=1, work_chunk=1, work_parts=1, work_part=0)"
    )
    sql = chunk_insert_sql(spec, _params(), build_id=42)
    assert sql.startswith("INSERT INTO audit_target SELECT *, toUInt64(42) FROM xform_audit_demo(")
    named = chunk_insert_sql(parse_transform(VIEW_WITH_COLUMNS), _params(), build_id=42)
    assert named.startswith("INSERT INTO audit_target (ticker, date, doubled, lastupdated, build_id) SELECT *, toUInt64(42) FROM ")


@pytest.mark.parametrize("bad", [-1, 2**64])
def test_chunk_insert_refuses_a_build_id_that_is_not_a_run(bad):
    with pytest.raises(ValueError):
        chunk_insert_sql(parse_transform(VIEW_DDL), _params(), build_id=bad)


def test_zero_marks_rows_written_outside_the_populate():
    sql = chunk_insert_sql(parse_transform(VIEW_DDL), _params(), build_id=NO_BUILD, columns=["ticker", "date", "doubled", "lastupdated"])
    assert sql.startswith("INSERT INTO audit_target (ticker, date, doubled, lastupdated, build_id) SELECT *, toUInt64(0) FROM ")


def test_build_ids_are_unique_ordered_and_never_zero():
    first = new_build_id(now=1_765_000_000.0)
    later = new_build_id(now=1_765_000_000.002)
    assert NO_BUILD < first < later < 2**64
    assert len({new_build_id(now=1_765_000_000.0) for _ in range(200)}) > 190
    assert build_id_text(first) == str(first)
    with pytest.raises(ValueError):
        build_id_text(NO_BUILD)


# --- comparison and chunking (no server) -----------------------------------------------------


KEY = ("AAA", date(2026, 1, 1), date(2026, 1, 31))


@pytest.mark.parametrize(
    "data, cause",
    [
        ({KEY: (11, [7])}, None),
        ({KEY: (11, [0, 7])}, "build_id"),
        ({KEY: (11, [6, 7])}, "build_id"),
        ({KEY: (12, [7])}, "fingerprint"),
        ({}, "missing"),
    ],
)
def test_compare(data, cause):
    findings = la.compare("t", "ticker_period", {KEY: (11, "7")}, data)
    assert [f.cause for f in findings] == ([cause] if cause else [])


def test_a_piece_with_rows_but_no_state_is_left_to_the_populate():
    assert la.compare("t", "ticker_period", {}, {KEY: (11, [0])}) == []


def test_year_chunks_never_split_a_piece():
    chunks = la.year_chunks(date(2015, 3, 1), date(2026, 12, 31), 4)
    assert chunks == [
        (date(2015, 1, 1), date(2018, 12, 31)),
        (date(2019, 1, 1), date(2022, 12, 31)),
        (date(2023, 1, 1), date(2026, 12, 31)),
    ]
    covered = sorted(chunks)
    assert all(a[1].toordinal() + 1 == b[0].toordinal() for a, b in zip(covered, covered[1:]))


def test_audit_query_hashes_rows_like_the_fingerprint_query():
    columns = [fpm.Column("ticker", "String"), fpm.Column("date", "Date"), fpm.Column("doubled", "Float64"),
               fpm.Column("lastupdated", "DateTime"), fpm.Column("build_id", "UInt64")]
    keys = ["ticker", "date"]
    periods = [(date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 1, 31))]
    audit_sql = la.audit_query("t", "ticker_period", columns, keys, date_column="date", periods=periods)
    fp_sql = fpm.fingerprint_query("t", "ticker_period", columns, keys, today=TODAY)
    row_hash = fpm.row_hash_sql([columns[0], columns[1]], [columns[2]])
    assert row_hash in audit_sql and row_hash in fp_sql
    assert "lastupdated" not in row_hash and "build_id" not in row_hash
    # Pieces are the recorded periods, not today's month/year split.
    assert "toDate('2025-01-31')" in audit_sql and "toStartOfMonth" not in audit_sql


def test_overlapping_recorded_periods_are_refused():
    columns = [fpm.Column("ticker", "String"), fpm.Column("date", "Date"), fpm.Column("build_id", "UInt64")]
    with pytest.raises(ValueError, match="overlap"):
        la.audit_query(
            "t", "ticker_period", columns, ["ticker", "date"], date_column="date",
            periods=[(date(2025, 1, 1), date(2025, 12, 31)), (date(2025, 3, 1), date(2025, 3, 31))],
        )


@pytest.mark.parametrize(
    "types, keys, expected",
    [
        ({"ticker": "String", "date": "Date"}, ["ticker", "date"], "date"),
        ({"ticker": "String", "member_start_date": "Date", "date": "Date"}, ["ticker", "member_start_date"], "member_start_date"),
        ({"etf": "LowCardinality(String)", "window": "UInt16", "date": "Nullable(Date32)"}, ["etf", "window", "date"], "date"),
        ({"ticker": "String", "date": "DateTime"}, ["ticker", "date"], None),
    ],
)
def test_the_date_column_is_the_first_date_in_the_key(types, keys, expected):
    columns = [fpm.Column(name, ch_type) for name, ch_type in types.items()]
    assert la.date_key_column(columns, keys) == expected


# --- ClickHouse ------------------------------------------------------------------------------

DATABASE = "sigmarail_test_lineage_audit"

SOURCE_DDL = """
CREATE TABLE audit_src (ticker String, date Date, close Float64)
ENGINE = MergeTree ORDER BY (ticker, date)
"""

TARGET_DDL = """
CREATE TABLE audit_target
(
    ticker String,
    date Date,
    doubled Float64,
    lastupdated DateTime DEFAULT now(),
    `build_id` UInt64 DEFAULT 0
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYear(date)
ORDER BY (ticker, date)
"""


@pytest.fixture()
def ch(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("requires --sigmarail-clickhouse")
    import clickhouse_connect

    service = sigmarail_clickhouse_service
    deadline = time.monotonic() + 60
    while True:
        try:
            admin = clickhouse_connect.get_client(
                host=service["host"], port=service["http_port"], username="default", password=""
            )
            admin.command("SELECT 1")
            break
        except Exception:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
    admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")
    admin.command(f"CREATE DATABASE {DATABASE}")
    client = clickhouse_connect.get_client(
        host=service["host"], port=service["http_port"], username="default", password="", database=DATABASE
    )
    state_file = next(path for path in get_schema_files() if path.name.endswith("-schema-build_state.sql"))
    for statement in split_sql_statements(state_file.read_text()):
        if statement.strip():
            client.command(statement)
    create_lineage_work(client)
    client.command(SOURCE_DDL)
    client.command(TARGET_DDL)
    client.command(VIEW_DDL)
    client.insert(
        "audit_src",
        [[ticker, date(2024, 6, 3), 10.0 + i] for i, ticker in enumerate(("AAA", "BBB"))]
        + [[ticker, date(2025, 3, 4), 15.0 + i] for i, ticker in enumerate(("AAA", "BBB"))]
        + [[ticker, date(2026, month, 2), 20.0 + month] for ticker in ("AAA", "BBB") for month in (1, 2)],
        column_names=["ticker", "date", "close"],
    )
    try:
        yield client
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")


SPEC = None


def _spec():
    global SPEC
    if SPEC is None:
        SPEC = parse_transform(VIEW_DDL)
    return SPEC


def _populate(ch, tickers=("AAA", "BBB"), today=TODAY):
    """A populate run over ``tickers``, in ADR 0068 rule 7's order: the rows, then their state.

    The rows go through the populate's own chunk INSERT with a new build_id. The rebuilt pieces'
    old rows are deleted first, so each piece holds only this run's rows (#412 builds the driver).
    """
    build_id = new_build_id()
    names = ", ".join(fpm.quote_string(t) for t in tickers)
    ch.command(f"DELETE FROM audit_target WHERE ticker IN ({names})")
    work = work_params(ch, tickers, "2000-01-01", "2026-12-31", target="audit_target")
    ch.command(chunk_insert_sql(_spec(), _params(work) | {"chunk_start_date": "2000-01-01"}, build_id=build_id))
    sql = fpm.table_fingerprint_query(ch, "audit_target", "ticker_period", today=today, where=f"ticker IN ({names})")
    ch.command(
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, build_id) "
        f"SELECT *, {fpm.quote_string(build_id_text(build_id))} FROM ({sql})"
    )
    return build_id


def _state(ch):
    return {
        tuple(row[:3]): row[3]
        for row in ch.query(
            "SELECT ticker, period_start, period_end, build_id FROM build_state FINAL WHERE `table` = 'audit_target'"
        ).result_rows
    }


def test_a_clean_database_passes(ch):
    build_id = _populate(ch)
    state = _state(ch)
    assert len(state) == 8  # AAA and BBB: the 2024 year and the 2025-03, 2026-01 and 2026-02 months
    assert set(state.values()) == {str(build_id)}
    stored = {row[0] for row in ch.query("SELECT DISTINCT build_id FROM audit_target").result_rows}
    assert stored == {build_id}
    report = la.audit(ch, ["audit_target"])
    assert report.passed and report.checked == {"audit_target": 8} and report.deleted == 0
    assert _state(ch) == state


def test_a_row_inserted_outside_the_populate_fails_and_is_rebuilt(ch):
    _populate(ch)
    # A manual INSERT of a row the view would also produce: same values, so only build_id shows it.
    ch.command("INSERT INTO audit_target (ticker, date, doubled) VALUES ('AAA', '2026-02-09', 44)")
    report = la.audit(ch, ["audit_target"])
    assert [(f.ticker, f.period_start, f.cause) for f in report.findings] == [("AAA", date(2026, 2, 1), "build_id")]
    assert "outside the populate" in report.findings[0].detail
    assert report.deleted == 1
    # Without its state row the piece is `new`, so it is stale; the other pieces stay current.
    state = _state(ch)
    assert ("AAA", date(2026, 2, 1), date(2026, 2, 28)) not in state and len(state) == 7
    # The next run rebuilds the stale piece, and the audit passes again.
    _populate(ch, tickers=("AAA",))
    assert la.audit(ch, ["audit_target"]).passed
    assert ch.query("SELECT count() FROM audit_target WHERE build_id = 0").result_rows[0][0] == 0


def test_a_piece_edited_in_place_fails_on_its_fingerprint(ch):
    _populate(ch)
    ch.command(
        "ALTER TABLE audit_target UPDATE doubled = doubled + 1 WHERE ticker = 'BBB' AND date = '2024-06-03'",
        settings={"mutations_sync": 2},
    )
    report = la.audit(ch, ["audit_target"])
    assert [(f.ticker, f.period_start, f.cause) for f in report.findings] == [("BBB", date(2024, 1, 1), "fingerprint")]
    assert ("BBB", date(2024, 1, 1), date(2024, 12, 31)) not in _state(ch)


def test_a_dry_run_deletes_nothing(ch):
    _populate(ch)
    ch.command("DELETE FROM audit_target WHERE ticker = 'AAA' AND date = '2026-01-02'")
    before = _state(ch)
    report = la.audit(ch, ["audit_target"], apply=False)
    assert [(f.ticker, f.cause) for f in report.findings] == [("AAA", "missing")]
    assert report.deleted == 0 and _state(ch) == before


def test_the_audit_fingerprint_equals_the_recorded_one(ch):
    _populate(ch)
    columns = fpm.table_columns(ch, "audit_target")
    keys, final = fpm.table_shape(ch, "audit_target")
    periods = sorted({key[1:] for key in _state(ch)})
    sql = la.audit_query("audit_target", "ticker_period", columns, keys, date_column="date", periods=periods, final=final)
    audited = {tuple(row[:3]): row[3] for row in ch.query(sql).result_rows}
    recorded = {
        tuple(row[:3]): row[3]
        for row in ch.query(
            "SELECT ticker, period_start, period_end, fp FROM build_state FINAL WHERE `table` = 'audit_target'"
        ).result_rows
    }
    assert audited == recorded


def test_targets_without_state_are_skipped(ch):
    report = la.audit(ch, ["audit_target"])
    assert report.passed and report.skipped == {"audit_target": "no built pieces in build_state"}


# --- populate wiring (no server) -------------------------------------------------------------


class _Columns:
    """A client whose system.columns query returns ``names`` for every table."""

    def __init__(self, names):
        self.names = names
        self.queries = 0

    def query(self, sql, parameters=None, settings=None):
        self.queries += 1
        return type("Result", (), {"result_rows": [[name] for name in self.names]})()


def _populator(names):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator.__new__(DataPopulator)
    pop.client = _Columns(names)
    pop.build_id = 1234
    return pop


def test_the_populate_writes_its_run_id_into_each_chunk():
    pop = _populator(["ticker", "date", "doubled", "lastupdated", "build_id"])
    sql = pop._transform_run_sql(parse_transform(VIEW_DDL), _params())
    assert sql.startswith("INSERT INTO audit_target SELECT *, toUInt64(1234) FROM xform_audit_demo(")
    pop._transform_run_sql(parse_transform(VIEW_DDL), _params())
    assert pop.client.queries == 1  # the target is checked once per run


def test_a_target_without_build_id_fails_the_run():
    pop = _populator(["ticker", "date", "doubled", "lastupdated"])
    with pytest.raises(RuntimeError, match="no build_id column"):
        pop._transform_run_sql(parse_transform(VIEW_DDL), _params())


def test_a_positional_insert_needs_build_id_last():
    pop = _populator(["ticker", "date", "build_id", "doubled", "lastupdated"])
    with pytest.raises(RuntimeError, match="not the target's last column"):
        pop._transform_run_sql(parse_transform(VIEW_DDL), _params())
    # With a column list the position does not matter.
    named = pop._transform_run_sql(parse_transform(VIEW_WITH_COLUMNS), _params())
    assert "(ticker, date, doubled, lastupdated, build_id) SELECT *, toUInt64(1234)" in named


def test_a_target_in_no_schema_file_is_written_without_build_id(caplog):
    pop = _populator(["ticker", "date", "doubled", "lastupdated"])
    pop.allowed_transform_targets = {"daily_metrics"}
    sql = pop._transform_run_sql(parse_transform(VIEW_DDL), _params())
    assert "build_id" not in sql and "audit_target is defined in no schema file" in caplog.text


def test_a_schema_target_without_build_id_fails_even_with_the_allow_list():
    pop = _populator(["ticker", "date", "doubled", "lastupdated"])
    pop.allowed_transform_targets = {"audit_target"}
    with pytest.raises(RuntimeError, match="no build_id column"):
        pop._transform_run_sql(parse_transform(VIEW_DDL), _params())


def test_a_legacy_insert_transform_is_refused():
    from pathlib import Path

    pop = _populator(["build_id"])
    legacy = parse_transform("-- @transform-config {\"target\": \"audit_target\"}\nINSERT INTO audit_target SELECT 1")
    for item in (legacy, Path("01-daily-metrics.sql")):
        with pytest.raises(RuntimeError, match="legacy INSERT transform"):
            pop._transform_run_sql(item, _params())


def test_the_audit_command_fails_when_a_table_was_not_audited(monkeypatch):
    from sigmarail import populate

    monkeypatch.setattr(
        la, "audit", lambda client, targets, *, apply: la.AuditReport(checked={"t": 1}, errors={"u": "boom"})
    )
    pop = _populator([])
    pop.modules = []
    assert populate._run_audit(pop, apply=True) == 1


@pytest.mark.parametrize("apply", [True, False])
def test_the_audit_command_exits_3_when_pieces_fail(monkeypatch, apply):
    from sigmarail import populate

    calls = []

    def fake_audit(client, targets, *, apply):
        calls.append((list(targets), apply))
        report = la.AuditReport(checked={"daily_metrics": 2})
        report.findings.append(la.Finding("daily_metrics", "ticker_period", *KEY, "build_id", "rows from outside the populate"))
        report.deleted = 1 if apply else 0
        return report

    monkeypatch.setattr(la, "audit", fake_audit)
    pop = _populator([])
    pop.modules = []
    assert populate._run_audit(pop, apply=apply) == 3
    targets, applied = calls[0]
    assert applied is apply and "daily_metrics" in targets and len(targets) >= 50


def test_a_clean_audit_exits_0(monkeypatch):
    from sigmarail import populate

    monkeypatch.setattr(la, "audit", lambda client, targets, *, apply: la.AuditReport(checked={"t": 1}))
    pop = _populator([])
    pop.modules = []
    assert populate._run_audit(pop, apply=True) == 0


def test_month_pieces_of_a_year_that_aged_out_still_pass(ch):
    """State written in December keeps 2025 as months; in January 2027 2025 is a year piece for
    new fingerprints, until the rollover merges them (ADR 0068 rule 11). The audit takes piece
    bounds from build_state, so it does not see the recorded months as missing."""
    _populate(ch, today=date(2026, 12, 7))
    assert ("AAA", date(2025, 3, 1), date(2025, 3, 31)) in _state(ch)
    # Pieces derived from a January 2027 date would make 2025 one year piece, and the months missing.
    assert fpm.piece_period(date(2025, 3, 4), date(2027, 1, 5)) == (date(2025, 1, 1), date(2025, 12, 31))
    report = la.audit(ch, ["audit_target"])
    assert report.passed and report.checked == {"audit_target": 8}


def test_state_written_after_the_rollover_passes(ch):
    _populate(ch, today=date(2027, 1, 5))
    state = _state(ch)
    assert ("AAA", date(2025, 1, 1), date(2025, 12, 31)) in state and len(state) == 8
    assert la.audit(ch, ["audit_target"]).passed


def test_one_table_failing_does_not_stop_the_audit(ch):
    _populate(ch)
    ch.command(
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, build_id) "
        "VALUES ('gone_table', 'date', '', '2026-01-02', '2026-01-02', 1, map(), '5')"
    )
    report = la.audit(ch, ["gone_table", "audit_target"])
    assert list(report.errors) == ["gone_table"]
    assert report.checked == {"audit_target": 8} and not report.findings
    assert not report.passed


def test_a_parenthesised_sort_key_reads_as_its_columns(ch):
    ch.command(
        "CREATE TABLE paren_key (date Date, v Float64, build_id UInt64 DEFAULT 0) "
        "ENGINE = ReplacingMergeTree ORDER BY (date)"
    )
    assert fpm.table_shape(ch, "paren_key") == (["date"], True)
