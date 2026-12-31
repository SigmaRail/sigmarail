"""Piece fingerprints and periods for populate lineage (ADR 0068 rules 1-3, #415).

The period and SQL-builder tests are unit tests. The fingerprint tests run with
``pytest --sigmarail-clickhouse`` on synthetic tables in their own database; they read and write
nothing else. That the normal schema path creates ``build_state`` is checked by
``test_clickhouse_schema_integration.py``, which asserts every table in the schema files exists.
"""

from __future__ import annotations

import time
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import ticker_gate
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


def test_a_key_condition_under_final_is_read_as_prewhere():
    where = "`date` BETWEEN toDate('2024-01-01') AND toDate('2024-12-31')"
    args = ("prices", "ticker_period", COLUMNS, ["ticker", "date"])
    on_key = fpm.fingerprint_query(*args, today=TODAY, where=where, where_on_key=True)
    assert f"FROM `prices` FINAL PREWHERE {where})" in on_key
    # Not said to be on the key: a WHERE, which FINAL applies after the merge.
    assert f"FROM `prices` FINAL WHERE {where})" in fpm.fingerprint_query(*args, today=TODAY, where=where)
    # Without FINAL there is no merge to narrow: the server moves a WHERE itself.
    plain = fpm.fingerprint_query(*args, today=TODAY, where=where, where_on_key=True, final=False)
    assert f"FROM `prices` WHERE {where})" in plain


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


@pytest.mark.parametrize(
    "engine, engine_full, expected",
    [
        ("MergeTree", "MergeTree PARTITION BY x ORDER BY y", (False, None)),
        ("ReplacingMergeTree", "ReplacingMergeTree ORDER BY (ticker, date)", (True, None)),
        ("ReplacingMergeTree", "ReplacingMergeTree(lastupdated) PARTITION BY toYYYYMM(date) ORDER BY (ticker, date)",
         (True, "lastupdated")),
        ("ReplicatedReplacingMergeTree",
         "ReplicatedReplacingMergeTree('/clickhouse/tables/{shard}/t', '{replica}', `done_at`) ORDER BY k",
         (True, "done_at")),
    ],
)
def test_replacing_version_reads_the_engine_and_its_version_column(engine, engine_full, expected):
    client = SimpleNamespace(query=lambda sql: SimpleNamespace(result_rows=[(engine, engine_full)]))
    assert fpm.replacing_version(client, "t") == expected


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


def test_a_key_prewhere_under_final_keeps_the_newest_version(ch, baseline):
    # An unmerged later version of one BBB row in March 2026: FINAL must take it whether the key
    # condition is a WHERE (after the merge) or a PREWHERE (before it).
    rows = _rows()
    _make(ch, "prekey", [rows])
    ch.command("SYSTEM STOP MERGES prekey")
    target = next(r for r in rows if r[0] == "BBB" and r[1].year == 2026 and r[1].month == 3)
    _make_more(ch, "prekey", [[*target[:2], target[2] + 0.01, *target[3:]]], "2026-12-07 23:59:59")
    assert _parts(ch, "prekey") == 2
    piece = ("BBB", date(2026, 3, 1), date(2026, 3, 31))
    where = "toString(`ticker`) IN ('BBB') AND `date` BETWEEN toDate('2026-03-01') AND toDate('2026-03-31')"
    keys, final = fpm.table_shape(ch, "prekey")
    found = {}
    for on_key in (False, True):
        sql = fpm.fingerprint_query(
            "prekey", "ticker_period", fpm.table_columns(ch, "prekey"), keys, today=TODAY,
            column_sets=[SET], final=final, where=where, where_on_key=on_key,
        )
        assert ("PREWHERE" in sql) is on_key
        found[on_key] = {key[2:]: value for key, value in fpm.piece_fingerprints(ch, sql).items()}
    rows[rows.index(target)][2] += 0.01
    _make(ch, "prekey_merged", [rows])
    assert found[True] == found[False] == {piece: _fps(ch, "prekey_merged")[piece]}
    assert found[True][piece] != baseline[piece]
    ch.command("SYSTEM START MERGES prekey")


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


# --- source pieces at the start of a run (ADR 0068 rule 8, #409) -----------------------------

from types import SimpleNamespace


def _spec(target, sources, grain=None, reads=None):
    config = {"grain": grain, "reads": reads or {}}
    return SimpleNamespace(target=target, name=target, sources=sources, config=config)


SPECS = [
    _spec("dm", ["src", "tick"], "ticker", {"src": ["close", "volume"], "tick": ["sector"]}),
    _spec("seq", ["src"], "date", {"src": {"columns": ["close"]}}),
    _spec("dm2", ["dm"], "ticker", {"dm": ["close"]}),  # reads a target: not a source
]


def test_source_plans_come_from_sources_and_reads():
    plans = {plan.table: plan for plan in fpm.source_plans(SPECS)}
    assert set(plans) == {"src", "tick"}
    assert plans["src"].date_pieces and not plans["tick"].date_pieces
    assert {fpm.column_set_key(s) for s in plans["src"].column_sets} == {
        fpm.column_set_key(["close", "volume"]), fpm.column_set_key(["close"])
    }
    by_date = fpm.source_plans([_spec("x", ["src"], "ticker", {"src": {"columns": ["close"], "by": "date"}})])
    assert by_date[0].date_pieces
    with pytest.raises(ValueError, match="by"):
        fpm.declared_reads({"reads": {"src": {"columns": ["close"], "by": "ticker"}}})


def test_source_chunks_never_split_a_piece():
    chunks = fpm._date_chunks(date(1998, 3, 2), date(2026, 12, 4), TODAY, 4)
    assert chunks[0] == (date(1998, 1, 1), date(2001, 12, 31))
    assert chunks[-2][1] == date(2024, 12, 31)
    assert chunks[-1] == (date(2025, 1, 1), date(2026, 12, 31))
    assert all(b[0] == a[1] + timedelta(days=1) for a, b in zip(chunks, chunks[1:]))
    assert fpm._date_chunks(date(2026, 2, 1), date(2026, 2, 3), TODAY, 4) == [(date(2025, 1, 1), date(2026, 12, 31))]


SOURCE_TICKERS = ("AAA", "BBB", "CCC")


def _source_rows():
    rows = []
    for offset, ticker in enumerate(SOURCE_TICKERS):
        day, n = date(2023, 11, 1), 0
        while day <= date(2026, 12, 4):
            if day.weekday() < 5 and day.day % 4 == 1:
                n += 1
                close = round(20 + 10 * offset + n * 0.25, 4)
                rows.append([ticker, day, close, round(close * 0.99, 6), float(1000 + n), None])
            day += timedelta(days=1)
    return rows


@pytest.fixture()
def sources(ch):
    schema = next(path for path in get_schema_files() if path.name == "211-schema-build_state.sql")
    ch.command("DROP TABLE IF EXISTS build_state")
    for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
        ch.command(statement)
    _make(ch, "src", [_source_rows()])
    ch.command("DROP TABLE IF EXISTS tick")
    ch.command(
        "CREATE TABLE tick (`table` String, permaticker UInt32, ticker String, sector String, "
        "lastupdated DateTime) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (`table`, permaticker)"
    )
    ch.command("INSERT INTO tick VALUES ('SEP', 1, 'AAA', 'Tech', now()), ('SEP', 2, 'BBB', 'Energy', now())")
    first = _run(ch)
    assert {s.table: (s.checked, s.changed, s.removed) for s in first}["tick"] == (2, 2, 0)
    return ch


def _run(ch, log=None):
    return fpm.fingerprint_sources(ch, SPECS, TODAY, years_per_query=1, log=log or (lambda line: None))


def _state(ch, kind="ticker_period"):
    rows = ch.query(
        "SELECT ticker, period_start, period_end, fp, fp_cols FROM build_state FINAL "
        f"WHERE `table` = 'src' AND kind = '{kind}'"
    ).result_rows
    return {tuple(r[:3]): (r[3], dict(r[4])) for r in rows}


def _state_rows(ch):
    return ch.query("SELECT count() FROM build_state").result_rows[0][0]


def _diff(before, after):
    changed = {k for k in before.keys() & after.keys() if before[k] != after[k]}
    return changed, set(after) - set(before), set(before) - set(after)


def test_first_run_writes_every_piece_and_a_rerun_writes_nothing(sources):
    pieces = _state(sources)
    assert {k[0] for k in pieces} == set(SOURCE_TICKERS)
    assert ("AAA", date(2024, 1, 1), date(2024, 12, 31)) in pieces
    assert all(len(cols) == 2 for _, cols in pieces.values())
    dates = _state(sources, "date")
    assert len(dates) == len({r[1] for r in _source_rows()})
    lines: list = []
    rows = _state_rows(sources)
    stats = {s.table: s for s in _run(sources, lines.append)}
    assert stats["src"].changed == 0 and stats["src"].removed == 0
    assert stats["src"].checked == len(pieces) + len(dates)
    assert _state_rows(sources) == rows
    assert len(lines) == 3 and all("pieces checked" in line and "removed in" in line for line in lines)
    assert lines[-1].startswith("🔏 Source fingerprints: 2 sources")


def test_a_no_change_restamp_writes_no_state_row(sources):
    rows = _state_rows(sources)
    _make_more(sources, "src", _source_rows(), "2026-12-07 23:59:59")
    stats = {s.table: s for s in _run(sources)}
    assert stats["src"].changed == 0
    assert _state_rows(sources) == rows


def test_a_splice_rescale_with_an_unchanged_lastupdated_is_seen(sources):
    before = _state(sources)
    rescaled = [r[:2] + [r[2] * 0.5, r[3] * 0.5, r[4], r[5]] for r in _source_rows()
                if r[0] == "BBB" and r[1] < date(2025, 1, 1)]
    _make_more(sources, "src", rescaled, "2026-12-01 00:00:00")  # the same stamp as the load
    _run(sources)
    changed, added, removed = _diff(before, _state(sources))
    assert changed == {k for k in before if k[0] == "BBB" and k[1] < date(2025, 1, 1)}
    assert not added and not removed


def test_a_split_changes_only_that_tickers_pieces(sources):
    before, before_dates = _state(sources), _state(sources, "date")
    split = [r[:2] + [r[2] / 2, r[3] / 2, r[4] * 2, r[5]] for r in _source_rows() if r[0] == "AAA"]
    _make_more(sources, "src", split, "2026-12-07 23:59:59")
    _run(sources)
    changed, added, removed = _diff(before, _state(sources))
    assert changed == {k for k in before if k[0] == "AAA"}
    assert not added and not removed
    aaa_dates = {r[1] for r in _source_rows() if r[0] == "AAA"}
    changed_dates, _, _ = _diff(before_dates, _state(sources, "date"))
    assert {k[1] for k in changed_dates} == aaa_dates


def test_a_rename_changes_both_symbols_and_removes_the_emptied_piece(sources):
    before = _state(sources)
    moved = [r for r in _source_rows() if r[0] == "CCC" and r[1] < date(2026, 3, 15)]
    sources.command("DELETE FROM src WHERE ticker = 'CCC' AND date < '2026-03-15'")
    _make_more(sources, "src", [["CCC1"] + r[1:] for r in moved], "2026-12-07 23:59:59")
    stats = {s.table: s for s in _run(sources)}
    after = _state(sources)
    changed, added, removed = _diff(before, after)
    assert changed == {("CCC", date(2026, 3, 1), date(2026, 3, 31))}
    assert removed == {k for k in before if k[0] == "CCC" and k[1] < date(2026, 3, 1)}
    assert added == {k for k in after if k[0] == "CCC1"}
    assert ("CCC1", date(2026, 3, 1), date(2026, 3, 31)) in added
    assert stats["src"].removed == len(removed)


def test_a_new_session_changes_its_month_and_its_date_only(sources):
    before, before_dates = _state(sources), _state(sources, "date")
    new_day = date(2026, 12, 7)
    _make_more(sources, "src", [[t, new_day, 99.0, 98.0, 5.0, None] for t in SOURCE_TICKERS], "2026-12-07 23:59:59")
    _run(sources)
    changed, added, removed = _diff(before, _state(sources))
    assert changed == {(t, date(2026, 12, 1), date(2026, 12, 31)) for t in SOURCE_TICKERS}
    assert not added and not removed
    changed_dates, added_dates, removed_dates = _diff(before_dates, _state(sources, "date"))
    assert not changed_dates and not removed_dates
    assert added_dates == {("", new_day, new_day)}


def test_a_missing_source_is_skipped_with_a_warning(ch):
    lines: list = []
    stats = fpm.fingerprint_sources(ch, [_spec("x", ["no_such_table"], "ticker")], TODAY, log=lines.append)
    assert stats[0].skipped and "skipped" in stats[0].line()
    assert lines[-1].startswith("⚠️") and lines[-1].endswith("missing sources: no_such_table")


def test_fingerprint_sources_flag_runs_the_step_alone(monkeypatch, capsys):
    import sys

    from sigmarail import populate

    calls = []
    fail = False

    class _Stub:
        def __init__(self, *a, **k):
            pass

        def fingerprint_sources(self, today=None, write_gate=False):
            calls.append("fingerprint")
            if fail:
                raise RuntimeError("Code: 241. MEMORY_LIMIT_EXCEEDED")
            return [fpm.SourceStats("src")]

        def __getattr__(self, name):
            raise AssertionError(f"nothing else may run: {name}")

    monkeypatch.setattr(populate, "DataPopulator", _Stub)
    monkeypatch.setattr(populate, "process_shared_args", lambda args: None)
    monkeypatch.setattr(populate, "load_schema", lambda modules=None: True)
    monkeypatch.setattr(sys, "argv", ["sigmarail-populate", "--fingerprint-sources"])
    assert populate.main() == 0
    assert calls == ["fingerprint"]
    monkeypatch.setattr(sys, "argv", ["sigmarail-populate", "--fingerprint-sources", "--metrics", "daily_prices"])
    assert populate.main() == 2
    assert "runs alone" in capsys.readouterr().out
    fail = True
    monkeypatch.setattr(sys, "argv", ["sigmarail-populate", "--fingerprint-sources"])
    assert populate.main() == 1
    assert "populate process failed" in capsys.readouterr().out


def test_every_run_fingerprints_sources_first_except_a_plan(monkeypatch):
    from sigmarail.populate import DataPopulator

    order = []
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = None
    pop.modules = []
    pop.use_file_specs = True
    monkeypatch.setattr(
        DataPopulator, "fingerprint_sources",
        lambda self, today=None, write_gate=False: order.append(("sources", "writes the gate" if write_gate else "")) or [],
    )
    monkeypatch.setattr(DataPopulator, "_get_transform_specs", lambda self, metrics=None: [_spec("t", ["src"], "ticker")])
    monkeypatch.setattr(
        DataPopulator, "_run_freshness_transform", lambda self, spec, *a, **k: order.append(spec.target)
    )
    for name in ("_warn_on_empty_targets", "_check_ticker_gate", "_refresh_screens"):
        monkeypatch.setattr(DataPopulator, name, lambda self, *a, **k: None)
    assert pop.populate_metrics(start_date="2026-01-01", end_date="2026-12-04", metrics_to_process=["t"])
    assert order == [("sources", "writes the gate"), "t"]  # ADR 0135 rule 12
    order.clear()
    assert pop.populate_metrics(start_date="2026-01-01", end_date="2026-12-04", metrics_to_process=["t"], plan_only=True)
    assert order == ["t"]


def test_one_read_for_both_kinds_matches_two_reads(ch, baseline):
    columns = fpm.table_columns(ch, "base")
    keys, final = fpm.table_shape(ch, "base")
    both = fpm.piece_fingerprints(ch, fpm.fingerprint_query(
        "base", "ticker_period", columns, keys, today=TODAY, column_sets=[SET], with_date_pieces=True))
    apart = {}
    for kind in ("ticker_period", "date"):
        apart.update(fpm.piece_fingerprints(ch, fpm.table_fingerprint_query(ch, "base", kind, today=TODAY, column_sets=[SET])))
    assert both == apart
    assert {key[1] for key in both} == {"ticker_period", "date"}


def test_year_end_rolls_month_pieces_into_a_year_piece(sources):
    before = _state(sources)
    fpm.fingerprint_sources(sources, SPECS, date(2027, 1, 1), years_per_query=1, log=lambda line: None)
    after = _state(sources)
    months_2025 = {k for k in before if k[1].year == 2025}
    assert months_2025 and months_2025.isdisjoint(after)
    assert {(t, date(2025, 1, 1), date(2025, 12, 31)) for t in SOURCE_TICKERS} <= set(after)
    assert {k for k in before if k[1].year == 2026} <= set(after)


def test_pieces_outside_every_range_read_are_removed(sources):
    before, before_dates = _state(sources), _state(sources, "date")
    sources.command("DELETE FROM src WHERE date < '2024-01-01'")
    stats = {s.table: s for s in _run(sources)}
    changed, added, removed = _diff(before, _state(sources))
    assert removed == {k for k in before if k[1] < date(2024, 1, 1)} and removed
    assert not changed and not added
    _, _, removed_dates = _diff(before_dates, _state(sources, "date"))
    assert {k[1] for k in removed_dates} == {d for d in (r[1] for r in _source_rows()) if d < date(2024, 1, 1)}
    assert stats["src"].removed == len(removed) + len(removed_dates)


def test_date_pieces_no_reader_needs_are_removed(sources):
    assert _state(sources, "date")
    no_date_reader = [s for s in SPECS if s.target != "seq"]
    fpm.fingerprint_sources(sources, no_date_reader, TODAY, years_per_query=1, log=lambda line: None)
    assert not _state(sources, "date")
    assert _state(sources)


def test_a_memory_error_splits_the_slice_into_ticker_buckets(ch, baseline):
    calls = []

    class _Tight:
        def __init__(self, inner):
            self.inner = inner

        def query(self, sql, settings=None):
            calls.append(sql)
            if "% 4 =" not in sql:
                raise RuntimeError("Code: 241. DB::Exception: MEMORY_LIMIT_EXCEEDED")
            return self.inner.query(sql, settings=settings)

    columns = fpm.table_columns(ch, "base")
    keys, final = fpm.table_shape(ch, "base")
    plan = fpm.SourcePlan("base", column_sets=[frozenset(SET)])
    got = fpm._fingerprint_slice(_Tight(ch), plan, "ticker_period", columns, keys, final, TODAY, "date", None, "", None)
    assert got == baseline
    assert sum("% 4 =" in sql for sql in calls) == 4


class _AlwaysOutOfMemory:
    def query(self, sql, settings=None):
        raise RuntimeError("Code: 241. DB::Exception: MEMORY_LIMIT_EXCEEDED")


def test_a_slice_that_never_fits_raises_after_the_splits_run_out():
    columns = COLUMNS
    plan = fpm.SourcePlan("prices")
    with pytest.raises(RuntimeError, match="MEMORY_LIMIT_EXCEEDED"):
        fpm._fingerprint_slice(_AlwaysOutOfMemory(), plan, "ticker_period", columns, ["ticker", "date"],
                               True, TODAY, "date", None, "", None)
    with pytest.raises(RuntimeError, match="MEMORY_LIMIT_EXCEEDED"):
        fpm._fingerprint_slice(_AlwaysOutOfMemory(), plan, "date", columns, ["ticker", "date"],
                               True, TODAY, "date", (date(2026, 1, 1), date(2026, 1, 4)), "", None)


def test_a_failing_source_step_stops_populate_before_any_transform(monkeypatch):
    from sigmarail import lineage
    from sigmarail.populate import DataPopulator

    order = []
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = object()
    pop.modules = []
    pop.use_file_specs = True
    monkeypatch.setattr(fpm, "table_exists", lambda client, table: True)
    monkeypatch.setattr(lineage, "effective_today", lambda client, today: today)
    monkeypatch.setattr(DataPopulator, "_populate_query_settings", lambda self, spec=None: {})
    monkeypatch.setattr(DataPopulator, "_get_transform_specs", lambda self, metrics=None: [_spec("t", ["src"], "ticker")])
    monkeypatch.setattr(DataPopulator, "_run_freshness_transform", lambda self, spec, *a, **k: order.append(spec.target))

    def out_of_memory(*args, **kwargs):
        raise RuntimeError("Code: 241. DB::Exception: MEMORY_LIMIT_EXCEEDED")

    monkeypatch.setattr(fpm, "fingerprint_source", out_of_memory)
    with pytest.raises(RuntimeError, match="MEMORY_LIMIT_EXCEEDED"):
        pop.populate_metrics(start_date="2026-01-01", end_date="2026-12-04", metrics_to_process=["t"])
    assert order == []

    monkeypatch.setattr(fpm, "table_exists", lambda client, table: False)
    with pytest.raises(RuntimeError, match="build_state does not exist"):
        pop.populate_metrics(start_date="2026-01-01", end_date="2026-12-04", metrics_to_process=["t"])
    assert order == []


def test_partition_local_final_needs_every_key_in_one_partition(ch):
    ch.command("DROP TABLE IF EXISTS by_key")
    ch.command("CREATE TABLE by_key (ticker String, date Date, v Float64, lastupdated DateTime) "
               "ENGINE = ReplacingMergeTree(lastupdated) PARTITION BY toYYYYMM(date) ORDER BY (ticker, date)")
    assert fpm.partition_local_final(ch, "by_key", ["ticker", "date"])
    ch.command("DROP TABLE IF EXISTS by_other")
    ch.command("CREATE TABLE by_other (ticker String, date Date, cal Date, v Float64, lastupdated DateTime) "
               "ENGINE = ReplacingMergeTree(lastupdated) PARTITION BY toYYYYMM(cal) ORDER BY (ticker, date)")
    ch.command("INSERT INTO by_other VALUES ('A', '2026-01-05', '2025-12-31', 1, now())")
    assert fpm.partition_local_final(ch, "by_other", ["ticker", "date"])
    ch.command("INSERT INTO by_other VALUES ('A', '2026-01-05', '2026-03-31', 2, now())")
    assert not fpm.partition_local_final(ch, "by_other", ["ticker", "date"])


def test_a_declared_read_of_lastupdated_is_dropped_and_a_restamp_changes_nothing(sources):
    specs = SPECS + [_spec("fresh", ["src"], "ticker", {"src": ["close", "lastupdated"]})]
    plans = {plan.table: plan for plan in fpm.source_plans(specs)}
    assert frozenset(["close"]) in plans["src"].column_sets
    assert all("lastupdated" not in names for names in plans["src"].column_sets)
    only_stamp = fpm.source_plans([_spec("stamp", ["src"], "ticker", {"src": ["lastupdated"]})])
    assert only_stamp[0].column_sets == []
    fpm.fingerprint_sources(sources, specs, TODAY, years_per_query=1, log=lambda line: None)
    before, rows = _state(sources), _state_rows(sources)
    _make_more(sources, "src", _source_rows(), "2026-12-08 23:59:59")
    stats = {s.table: s for s in fpm.fingerprint_sources(sources, specs, TODAY, years_per_query=1, log=lambda line: None)}
    assert stats["src"].changed == 0 and _state(sources) == before and _state_rows(sources) == rows


# --- the ticker gate's shell days (ADR 0135 rule 11) -----------------------------------------


@pytest.fixture()
def shell_world(sources):
    """``sources`` plus the gate over one merged blank-check company: MRG, listed 2 November
    2024 and merged 10 February 2025, so its shell days fall in one year and two month pieces."""
    from tests.support.ticker_gate import install_gate, raw_table_ddl

    for name in ("admitted_tickers", "admitted_tickers_definition", "actions", "tickers", "security_type_map"):
        kind = "VIEW" if name == "admitted_tickers_definition" else "TABLE"
        sources.command(f"DROP {kind} IF EXISTS {name}")
    sources.command(raw_table_ddl("tickers"))
    install_gate(sources)
    sources.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, category, siccode) VALUES "
        "('SEP', 6, 'MRG', 'Domestic Common Stock', '7372'), ('SEP', 8, 'NOL', 'Domestic Common Stock', '7372')"
    )
    _actions(sources, ("2024-11-02", "listed", "MRG"), ("2025-02-10", "spacmerger", "MRG"),
             ("2025-03-03", "spacmerger", "NOL"))
    ticker_gate.write_gate(sources)
    return sources


def _written_shell_days(ch):
    """The gate written from its sources as they stand, then its shell days: the two steps of a run."""
    ticker_gate.write_gate(ch)
    return fpm.fingerprint_shell_days(ch, TODAY)


def _actions(ch, *rows):
    values = ", ".join(f"('{day}', '{action}', '{ticker}')" for day, action, ticker in rows)
    ch.command(f"INSERT INTO actions (date, action, ticker) VALUES {values}")


def _shell_state(ch, kind):
    rows = ch.query(
        "SELECT ticker, period_start, period_end, fp FROM build_state FINAL "
        "WHERE `table` = 'admitted_tickers' AND kind = {kind:String} ORDER BY ticker, period_start",
        parameters={"kind": kind},
    ).result_rows
    return {tuple(r[:3]): r[3] for r in rows}


MRG_PERIODS = [("MRG", date(2024, 1, 1), date(2024, 12, 31)), ("MRG", date(2025, 1, 1), date(2025, 1, 31)),
               ("MRG", date(2025, 2, 1), date(2025, 2, 28))]


def test_shell_days_are_recorded_as_pieces_and_a_rerun_writes_nothing(shell_world):
    stats = fpm.fingerprint_shell_days(shell_world, TODAY)
    # 29 days of November and 31 of December 2024, 31 of January and 9 of February 2025.
    assert (stats.table, stats.checked, stats.changed, stats.removed) == ("admitted_tickers", 3 + 100, 103, 0)
    periods = _shell_state(shell_world, "ticker_period")
    assert list(periods) == MRG_PERIODS
    days = _shell_state(shell_world, "date")
    assert list(days) == [("", date(2024, 11, 2) + timedelta(n), date(2024, 11, 2) + timedelta(n)) for n in range(100)]
    assert shell_world.query(
        "SELECT count() FROM build_state FINAL WHERE `table` = 'admitted_tickers' AND (build_id != '' OR code_fp != 0)"
    ).result_rows[0][0] == 0, "written as source pieces are: no run, no code"

    rows = _state_rows(shell_world)
    again = fpm.fingerprint_shell_days(shell_world, TODAY)
    assert (again.checked, again.changed, again.removed) == (103, 0, 0)
    assert _state_rows(shell_world) == rows

    # An action that sets no window changes no piece: a dividend, and a merger with no listing.
    _actions(shell_world, ("2024-12-16", "dividend", "MRG"), ("2025-01-06", "spacmerger", "NOL"))
    after = _written_shell_days(shell_world)
    assert (after.checked, after.changed, after.removed) == (103, 0, 0)
    assert _shell_state(shell_world, "ticker_period") == periods and _shell_state(shell_world, "date") == days


GATE_READER = _spec("gate_reader", ["src", "admitted_tickers"], "date",
                    {"src": ["close"], "admitted_tickers": ["permaticker", "ticker"]})


def test_a_declared_gate_is_no_loaded_source_so_its_shell_days_stay(shell_world):
    fpm.fingerprint_shell_days(shell_world, TODAY)
    periods, days = _shell_state(shell_world, "ticker_period"), _shell_state(shell_world, "date")

    stats = fpm.fingerprint_sources(shell_world, [GATE_READER], TODAY, years_per_query=1, log=lambda line: None)

    assert [s.table for s in stats] == ["src", "admitted_tickers:permaticker"]
    assert list(periods) == MRG_PERIODS and len(days) == 100
    assert _shell_state(shell_world, "ticker_period") == periods and _shell_state(shell_world, "date") == days


def test_the_ids_are_recorded_by_date_from_each_tickers_first_price(shell_world):
    from tests.support.ticker_gate import raw_table_ddl

    ch = shell_world
    for table in ("sep", "sfp"):
        ch.command(f"DROP TABLE IF EXISTS {table}")
        ch.command(raw_table_ddl(table))
    # NOL's first price is in sfp, a day before its first in sep. GON has prices and is not in the list.
    ch.command("INSERT INTO sep (ticker, date) VALUES ('MRG', '2024-11-04'), ('MRG', '2024-11-07'), "
               "('NOL', '2024-11-06'), ('GON', '2024-11-01')")
    ch.command("INSERT INTO sfp (ticker, date) VALUES ('NOL', '2024-11-05')")

    def ids():
        return ch.query("SELECT period_start, period_end, fp FROM build_state FINAL "
                        "WHERE `table` = 'admitted_tickers:permaticker' ORDER BY period_start").result_rows

    first = fpm.fingerprint_admitted_ids(ch)
    mrg, nol = ch.query("SELECT cityHash64('MRG', '6'), cityHash64('NOL', '8')").result_rows[0]
    both = (mrg + nol) % 2 ** 64
    assert ids() == [(date(2024, 11, d), date(2024, 11, d), fp)
                     for d, fp in ((1, 0), (4, mrg), (5, both), (6, both), (7, both))]
    assert (first.checked, first.changed, first.removed) == (5, 5, 0)

    again = fpm.fingerprint_admitted_ids(ch)
    assert (again.checked, again.changed, again.removed) == (5, 0, 0)


def test_a_moved_window_changes_only_the_pieces_it_covers_and_a_removed_one_deletes_them(shell_world):
    fpm.fingerprint_shell_days(shell_world, TODAY)
    periods, days = _shell_state(shell_world, "ticker_period"), _shell_state(shell_world, "date")

    # A later listing row moves the window's start to 20 January 2025: 21 shell days are left.
    _actions(shell_world, ("2025-01-20", "listed", "MRG"))
    unwritten = fpm.fingerprint_shell_days(shell_world, TODAY)
    assert (unwritten.checked, unwritten.changed, unwritten.removed) == (103, 0, 0), "read from the stored gate"
    moved = _written_shell_days(shell_world)
    assert (moved.checked, moved.changed, moved.removed) == (2 + 21, 1, 1 + 79)
    now = _shell_state(shell_world, "ticker_period")
    assert list(now) == MRG_PERIODS[1:]
    assert now[MRG_PERIODS[1]] != periods[MRG_PERIODS[1]], "January lost its first 19 days"
    assert now[MRG_PERIODS[2]] == periods[MRG_PERIODS[2]], "February is as it was"
    left = _shell_state(shell_world, "date")
    assert list(left) == [("", date(2025, 1, 20) + timedelta(n), date(2025, 1, 20) + timedelta(n)) for n in range(21)]
    assert all(left[key] == days[key] for key in left), "a day's own fingerprint does not move"

    # The source's own pieces are untouched by the delete.
    source_rows = len(_state(shell_world)) + len(_state(shell_world, "date"))
    shell_world.command("TRUNCATE TABLE actions")
    gone = _written_shell_days(shell_world)
    assert (gone.checked, gone.changed, gone.removed) == (0, 0, 23)
    assert _shell_state(shell_world, "ticker_period") == {} and _shell_state(shell_world, "date") == {}
    assert len(_state(shell_world)) + len(_state(shell_world, "date")) == source_rows > 0


def test_the_shell_days_are_recorded_with_the_sources_only_when_a_transform_reads_the_gate(shell_world):
    lines: list = []
    plain = _run(shell_world, lines.append)
    assert [s.table for s in plain] == ["src", "tick"] and not any("Shell days" in line for line in lines)
    assert _shell_state(shell_world, "ticker_period") == {}

    gated = SimpleNamespace(target="g", name="g", sources=["src"], config={"grain": "ticker", "reads": {}},
                            body="SELECT ticker FROM src WHERE ticker IN (SELECT ticker FROM admitted_tickers)")
    stats = fpm.fingerprint_sources(shell_world, SPECS + [gated], TODAY, years_per_query=1, log=lines.append)
    assert [s.table for s in stats] == ["src", "tick", "admitted_tickers"]
    assert (stats[-1].checked, stats[-1].changed, stats[-1].removed) == (103, 103, 0)
    assert lines[-1].startswith("🔏 Shell days: admitted_tickers: 103 pieces checked, 103 changed, 0 removed")
    assert lines[-2].startswith("🔏 Source fingerprints: 2 sources")
    assert list(_shell_state(shell_world, "ticker_period")) == MRG_PERIODS
