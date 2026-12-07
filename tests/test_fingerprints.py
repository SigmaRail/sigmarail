"""Piece fingerprints and periods for populate lineage (ADR 0068 rules 1-3, #415).

The period and SQL-builder tests are unit tests. The fingerprint tests run with
``pytest --sigmarail-clickhouse`` on synthetic tables in their own database; they read and write
nothing else. That the normal schema path creates ``build_state`` is checked by
``test_clickhouse_schema_integration.py``, which asserts every table in the schema files exists.
"""

from __future__ import annotations

import time
from datetime import date, timedelta

import pytest

from sigmarail import fingerprints as fpm
from sigmarail.config import get_schema_files
from sigmarail.sql_script import split_sql_statements

TODAY = date(2026, 12, 7)


# --- periods (unit) --------------------------------------------------------------------------


def test_month_pieces_cover_the_current_and_previous_year():
    assert fpm.month_pieces_from(TODAY) == date(2025, 1, 1)
    assert fpm.piece_period(date(2026, 12, 7), TODAY) == (date(2026, 12, 1), date(2026, 12, 31))
    assert fpm.piece_period(date(2025, 1, 1), TODAY) == (date(2025, 1, 1), date(2025, 1, 31))
    assert fpm.piece_period(date(2025, 2, 14), TODAY) == (date(2025, 2, 1), date(2025, 2, 28))
    assert fpm.piece_period(date(2024, 2, 29), TODAY) == (date(2024, 1, 1), date(2024, 12, 31))
    assert fpm.piece_period(date(1998, 6, 30), TODAY) == (date(1998, 1, 1), date(1998, 12, 31))


def test_period_at_the_year_boundary():
    # The last day of the previous year is a month piece only while it is the previous year.
    assert fpm.piece_period(date(2024, 12, 31), TODAY) == (date(2024, 1, 1), date(2024, 12, 31))
    assert fpm.piece_period(date(2025, 1, 1), TODAY) == (date(2025, 1, 1), date(2025, 1, 31))
    assert fpm.piece_period(date(2025, 12, 31), date(2026, 12, 31)) == (date(2025, 12, 1), date(2025, 12, 31))


def test_period_on_1_january_ages_the_year_before_last_into_a_year_piece():
    new_year = date(2027, 1, 1)
    assert fpm.month_pieces_from(new_year) == date(2026, 1, 1)
    # 2025 was months on 31 December 2026 and is one year piece from 1 January 2027.
    assert fpm.piece_period(date(2025, 3, 15), date(2026, 12, 31)) == (date(2025, 3, 1), date(2025, 3, 31))
    assert fpm.piece_period(date(2025, 3, 15), new_year) == (date(2025, 1, 1), date(2025, 12, 31))
    assert fpm.piece_period(date(2026, 1, 1), new_year) == (date(2026, 1, 1), date(2026, 1, 31))
    assert fpm.piece_period(date(2027, 1, 1), new_year) == (date(2027, 1, 1), date(2027, 1, 31))


# --- column sets and SQL (unit) --------------------------------------------------------------


def test_column_set_key_ignores_order_and_duplicates():
    key = fpm.column_set_key(["close", "volume"])
    assert key == fpm.column_set_key(["volume", "close", "close"])
    assert key != fpm.column_set_key(["close"])
    assert 0 <= key < 2**64
    with pytest.raises(ValueError):
        fpm.column_set_key([])


COLUMNS = [
    fpm.Column("ticker", "LowCardinality(String)"),
    fpm.Column("date", "Date"),
    fpm.Column("close", "Float64"),
    fpm.Column("volume", "Nullable(Float64)"),
    fpm.Column("lastupdated", "DateTime"),
]


def test_query_never_reads_lastupdated_or_build_id():
    sql = fpm.fingerprint_query(
        "prices", "ticker_period", COLUMNS + [fpm.Column("build_id", "String")], ["ticker", "date"], today=TODAY
    )
    assert "lastupdated" not in sql and "build_id" not in sql
    assert " FINAL" in sql


def test_query_rejects_bad_arguments():
    with pytest.raises(ValueError, match="today"):
        fpm.fingerprint_query("prices", "ticker_period", COLUMNS, ["ticker", "date"])
    with pytest.raises(ValueError, match="kind"):
        fpm.fingerprint_query("prices", "month", COLUMNS, ["ticker", "date"], today=TODAY)
    with pytest.raises(ValueError, match="does not store"):
        fpm.fingerprint_query("prices", "date", COLUMNS, ["ticker", "date"], column_sets=[["open"]])
    with pytest.raises(ValueError, match="never fingerprinted"):
        fpm.fingerprint_query("prices", "date", COLUMNS, ["ticker", "date"], column_sets=[["lastupdated"]])
    with pytest.raises(ValueError, match="key columns"):
        fpm.fingerprint_query("prices", "date", COLUMNS, ["ticker", "lastupdated"])


def test_floats_round_and_mark_null_and_nan():
    assert fpm.value_hash_args(fpm.Column("x", "Float64")) == [
        "if(isNaN(`x`), 'nan', printf('%.8e', `x` + 0.))"
    ]
    nullable = fpm.value_hash_args(fpm.Column("x", "Nullable(Float32)"))
    assert nullable[0].startswith("if(isNull(`x`), 'null', ")
    assert fpm.value_hash_args(fpm.Column("s", "Nullable(String)")) == ["isNull(`s`)", "assumeNotNull(`s`)"]
    assert fpm.value_hash_args(fpm.Column("d", "Date")) == ["`d`"]
    assert "arrayMap" in fpm.value_hash_args(fpm.Column("a", "Array(Float32)"))[0]


def test_floats_inside_containers_are_rounded():
    tuple_args = fpm.value_hash_args(fpm.Column("s", "Tuple(UInt32, UInt32, Float64)"))
    assert tuple_args == [
        "tuple(tupleElement(`s`, 1), tupleElement(`s`, 2), "
        "if(isNaN(tupleElement(`s`, 3)), 'nan', printf('%.8e', tupleElement(`s`, 3) + 0.)))"
    ]
    nested = fpm.value_hash_args(fpm.Column("s", "Tuple(a UInt8, b Array(UInt32), c Map(String, Nullable(Float64)))"))[0]
    assert "mapValues" in nested and "'null'" in nested and "printf" in nested
    assert fpm.value_hash_args(fpm.Column("a", "Array(String)")) == ["`a`"]
    with pytest.raises(ValueError, match="key columns"):
        fpm.fingerprint_query("prices", "table", COLUMNS, [])


def test_build_state_is_in_the_schema_manifest():
    names = [path.name for path in get_schema_files()]
    assert "211-schema-build_state.sql" in names


# --- fingerprints on ClickHouse --------------------------------------------------------------

DATABASE = "t415_fingerprints"
TABLE_DDL = """
CREATE TABLE {name} (
  ticker LowCardinality(String), date Date, close Float64, closeadj Float64,
  volume Nullable(Float64), note Nullable(String), lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)
"""
SET = ("close", "volume")
SET_KEY = fpm.column_set_key(SET)


def _rows():
    """Two tickers over sessions in 2024 (year piece), 2025 and 2026 (month pieces)."""
    rows = []
    for ticker, base in (("AAA", 101.25), ("BBB", 37.5)):
        day = date(2024, 11, 1)
        n = 0
        while day <= date(2026, 12, 4):
            if day.weekday() < 5 and day.day % 3 == 0:
                n += 1
                close = round(base + n * 0.125, 4)
                volume = None if n % 7 == 0 else float(1000 + n)
                rows.append([ticker, day, close, round(close * 0.98, 6), volume, None if n % 5 else "x"])
            day += timedelta(days=1)
    return rows


@pytest.fixture(scope="module")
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
    try:
        yield client
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")


_COLUMN_NAMES = ["ticker", "date", "close", "closeadj", "volume", "note", "lastupdated"]


def _make(ch, name, batches, stamp="2026-12-01 00:00:00"):
    """Create ``name`` and insert each batch of rows as its own insert (its own part)."""
    from datetime import datetime

    ch.command(f"DROP TABLE IF EXISTS {name}")
    ch.command(TABLE_DDL.format(name=name))
    stamped = datetime.fromisoformat(stamp)
    for batch in batches:
        ch.insert(name, [row + [stamped] for row in batch], column_names=_COLUMN_NAMES)


def _fps(ch, name, kind="ticker_period", today=TODAY):
    sql = fpm.table_fingerprint_query(ch, name, kind, today=today, column_sets=[SET])
    return {key[2:]: value for key, value in fpm.piece_fingerprints(ch, sql).items()}


@pytest.fixture(scope="module")
def baseline(ch):
    _make(ch, "base", [_rows()])
    return _fps(ch, "base")


def test_pieces_follow_the_period_function(ch, baseline):
    rows = _rows()
    expected = {(r[0],) + fpm.piece_period(r[1], TODAY) for r in rows}
    assert set(baseline) == expected
    assert ("AAA", date(2024, 1, 1), date(2024, 12, 31)) in baseline
    assert ("AAA", date(2025, 1, 1), date(2025, 1, 31)) in baseline
    assert all(SET_KEY in fp_cols and len(fp_cols) == 1 for _, fp_cols in baseline.values())


def test_sql_period_matches_python_across_year_ends(ch):
    for today in (date(2026, 12, 31), date(2027, 1, 1), TODAY):
        start = fpm.period_start_sql("d", today)
        end = fpm.period_end_sql(start, today)
        rows = ch.query(
            f"SELECT d, {start}, {end} FROM (SELECT toDate('2023-12-25') + number AS d FROM numbers(1200))"
        ).result_rows
        for day, first, last in rows:
            assert (first, last) == fpm.piece_period(day, today), (today, day)


def test_restamp_and_unmerged_duplicate_keep_the_fingerprint(ch, baseline):
    rows = _rows()
    _make(ch, "restamp", [rows])
    ch.command("SYSTEM STOP MERGES restamp")
    # A no-change reload: the same rows with a later lastupdated, not yet merged.
    _make_more(ch, "restamp", rows, "2026-12-07 23:59:59")
    assert _parts(ch, "restamp") >= 2
    assert _fps(ch, "restamp") == baseline
    # An unmerged exact duplicate (same stamp) as well.
    _make_more(ch, "restamp", rows, "2026-12-07 23:59:59")
    assert _fps(ch, "restamp") == baseline
    ch.command("SYSTEM START MERGES restamp")
    ch.command("OPTIMIZE TABLE restamp FINAL")
    assert _fps(ch, "restamp") == baseline


def test_reordered_inserts_keep_the_fingerprint(ch, baseline):
    rows = list(reversed(_rows()))
    _make(ch, "reordered", [rows[i::3] for i in range(3)])
    assert _fps(ch, "reordered") == baseline


def test_noise_below_the_rounding_keeps_the_fingerprint(ch, baseline):
    rows = _rows()
    for row in rows:
        row[2] = row[2] * (1 + 3e-13)
        row[3] = row[3] - row[3] * 2e-13
    _make(ch, "noisy", [rows])
    assert _fps(ch, "noisy") == baseline


def test_a_change_in_the_ninth_significant_digit_changes_the_fingerprint(ch, baseline):
    rows = _rows()
    target = next(i for i, r in enumerate(rows) if r[0] == "AAA" and r[1] == max(x[1] for x in rows))
    rows[target][2] = rows[target][2] * (1 + 2e-8)  # about 3 in the 9th significant digit
    _make(ch, "ninth_digit", [rows])
    day = rows[target][1]
    assert _changed_pieces(_fps(ch, "ninth_digit"), baseline) == {("AAA",) + fpm.piece_period(day, TODAY)}


def _changed_pieces(after, before):
    assert set(after) == set(before)
    return {key for key in before if after[key][0] != before[key][0]}


def test_one_changed_value_changes_only_its_piece(ch, baseline):
    rows = _rows()
    target = next(i for i, r in enumerate(rows) if r[0] == "BBB" and r[1].year == 2026 and r[1].month == 3)
    rows[target][2] += 0.01
    _make(ch, "changed", [rows])
    after = _fps(ch, "changed")
    assert _changed_pieces(after, baseline) == {("BBB", date(2026, 3, 1), date(2026, 3, 31))}


def test_an_added_or_removed_row_changes_its_piece(ch, baseline):
    rows = _rows()
    removed = next(i for i, r in enumerate(rows) if r[0] == "AAA" and r[1].year == 2024)
    piece = ("AAA", date(2024, 1, 1), date(2024, 12, 31))

    _make(ch, "removed", [rows[:removed] + rows[removed + 1:]])
    assert _changed_pieces(_fps(ch, "removed"), baseline) == {piece}

    extra = ["AAA", date(2024, 12, 31), 1.0, 1.0, None, None]
    assert all(not (r[0] == "AAA" and r[1] == extra[1]) for r in rows)
    _make(ch, "added", [rows + [extra]])
    assert _changed_pieces(_fps(ch, "added"), baseline) == {piece}


def test_containers_round_their_floats_and_no_sets_gives_an_empty_map(ch):
    ddl = "CREATE TABLE {name} (k UInt32, s Tuple(UInt32, Float64), a Array(Nullable(Float32))) ENGINE = MergeTree ORDER BY k"
    for name, value in (("tup_a", 0.1 + 0.2), ("tup_b", 0.3)):
        ch.command(f"DROP TABLE IF EXISTS {name}")
        ch.command(ddl.format(name=name))
        ch.insert(name, [[1, (7, value), [value, None]]], column_names=["k", "s", "a"])
    fps = [fpm.piece_fingerprints(ch, fpm.table_fingerprint_query(ch, name, "table")) for name in ("tup_a", "tup_b")]
    (fp_a, cols_a), = fps[0].values()
    (fp_b, _), = fps[1].values()
    assert fp_a == fp_b
    assert cols_a == {}


def test_null_and_nan_are_distinct(ch):
    one = [["AAA", date(2026, 1, 5), 1.0, 1.0, None, None]]
    two = [["AAA", date(2026, 1, 5), 1.0, 1.0, float("nan"), None]]
    _make(ch, "with_null", [one])
    _make(ch, "with_nan", [two])
    assert _fps(ch, "with_null") != _fps(ch, "with_nan")


def test_column_set_ignores_a_change_to_closeadj(ch, baseline):
    rows = _rows()
    for row in rows:
        if row[0] == "AAA":
            row[3] = round(row[3] * 0.97, 6)  # a dividend rewrites closeadj only
    _make(ch, "dividend", [rows])
    after = _fps(ch, "dividend")
    aaa = {key for key in baseline if key[0] == "AAA"}
    assert _changed_pieces(after, baseline) == aaa
    for key in baseline:
        assert after[key][1][SET_KEY] == baseline[key][1][SET_KEY]


def test_date_ticker_and_table_pieces(ch, baseline):
    rows = _rows()
    by_date = _fps(ch, "base", kind="date")
    assert set(by_date) == {("", r[1], r[1]) for r in rows}
    by_ticker = _fps(ch, "base", kind="ticker")
    assert set(by_ticker) == {("AAA", fpm.NO_PERIOD, fpm.NO_PERIOD), ("BBB", fpm.NO_PERIOD, fpm.NO_PERIOD)}
    whole = _fps(ch, "base", kind="table")
    assert set(whole) == {("", fpm.NO_PERIOD, fpm.NO_PERIOD)}
    _make(ch, "reordered_all", [list(reversed(rows))])
    assert _fps(ch, "reordered_all", kind="table") == whole
    assert _fps(ch, "reordered_all", kind="date") == by_date


def test_fingerprint_rows_insert_into_build_state(ch, baseline):
    schema = next(path for path in get_schema_files() if path.name == "211-schema-build_state.sql")
    ch.command("DROP TABLE IF EXISTS build_state")
    for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
        ch.command(statement)
    sql = fpm.table_fingerprint_query(ch, "base", "ticker_period", today=TODAY, column_sets=[SET])
    columns = ", ".join(f"`{column}`" for column in fpm.FINGERPRINT_COLUMNS)
    ch.command(f"INSERT INTO build_state ({columns}) {sql}")
    stored = ch.query(
        "SELECT `table`, toString(kind), ticker, period_start, period_end, fp, fp_cols FROM build_state FINAL"
    ).result_rows
    direct = fpm.piece_fingerprints(ch, sql)
    assert {tuple(r[:5]): (r[5], dict(r[6])) for r in stored} == direct


def _make_more(ch, name, rows, stamp):
    from datetime import datetime

    stamped = datetime.fromisoformat(stamp)
    ch.insert(name, [row + [stamped] for row in rows], column_names=_COLUMN_NAMES)


def _parts(ch, name):
    return ch.query(
        f"SELECT count() FROM system.parts WHERE database = '{DATABASE}' AND table = '{name}' AND active"
    ).result_rows[0][0]
