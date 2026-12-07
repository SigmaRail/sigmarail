"""Content fingerprints of populate pieces (ADR 0068 rules 1-3, populate-lineage.md §1-2).

A piece is a slice of one table: (table, ticker, period), (table, date), (table, ticker) or
(table). Its fingerprint is ``cityHash64(arraySort(groupUniqArray(row_hash)))``, where a row's
hash covers its key and its rounded values. Rows are read with ``FINAL`` and without
``lastupdated`` or ``build_id``, so a restamp, row order, an unmerged duplicate and noise below
9 significant digits leave it unchanged.

This module only builds SQL. The query that :func:`fingerprint_query` returns selects exactly the
piece-key and fingerprint columns of ``build_state``, so a caller can run it on its own or as
``INSERT INTO build_state (...) SELECT ...``. Nothing here writes ``build_state``; the populate
driver (#409, #412) does.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Mapping, Optional, Sequence

#: Columns never fingerprinted: the load stamp and the writing run (ADR 0068 rule 3).
EXCLUDED_COLUMNS = frozenset({"lastupdated", "build_id"})

#: Piece kinds, in the order of ``build_state.kind``'s enum.
PIECE_KINDS = ("ticker_period", "date", "ticker", "table")

#: Significant digits kept from a float before hashing.
FLOAT_SIGNIFICANT_DIGITS = 9

#: Period bounds stored for pieces without a date (kinds ``ticker`` and ``table``).
NO_PERIOD = date(1970, 1, 1)

#: Hash inputs for a float that is not a number. Neither can be produced by ``printf('%.8e')``.
_NULL_MARKER = "null"
_NAN_MARKER = "nan"

FINGERPRINT_COLUMNS = ("table", "kind", "ticker", "period_start", "period_end", "fp", "fp_cols")


# --- periods ---------------------------------------------------------------------------------


def month_pieces_from(today: date) -> date:
    """First day tracked as month pieces: 1 January of the previous year.

    Dates on or after it fall in month pieces, earlier dates in year pieces (ADR 0068 rule 1).
    """
    return date(today.year - 1, 1, 1)


def piece_period(day: date, today: date) -> tuple[date, date]:
    """The (first, last) day of the period that holds ``day``, as of ``today``.

    Months in the current and previous year, calendar years before that. ``today`` is a
    parameter so that tests, and the year-end rollover, can fix it.
    """
    if day >= month_pieces_from(today):
        start = day.replace(day=1)
        next_month = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        return start, date.fromordinal(next_month.toordinal() - 1)
    return date(day.year, 1, 1), date(day.year, 12, 31)


def period_start_sql(date_expr: str, today: date) -> str:
    """ClickHouse expression for :func:`piece_period`'s first day of ``date_expr``."""
    cutoff = _date_literal(month_pieces_from(today))
    return f"if({date_expr} >= {cutoff}, toStartOfMonth({date_expr}), toStartOfYear({date_expr}))"


def period_end_sql(period_start_expr: str, today: date) -> str:
    """ClickHouse expression for the last day of the period that starts at ``period_start_expr``."""
    cutoff = _date_literal(month_pieces_from(today))
    return (
        f"if({period_start_expr} >= {cutoff}, toLastDayOfMonth({period_start_expr}), "
        f"makeDate(toYear({period_start_expr}), 12, 31))"
    )


# --- column sets -----------------------------------------------------------------------------


def column_set_key(columns: Iterable[str]) -> int:
    """The ``fp_cols`` key of a column set: a UInt64 independent of the columns' order.

    The first 8 bytes (big-endian) of the SHA-256 of the sorted, distinct names joined by commas.
    It is computed in Python so that the staleness query can write the keys as literals.
    """
    names = sorted(set(columns))
    if not names:
        raise ValueError("a column set needs at least one column")
    digest = hashlib.sha256(",".join(names).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


# --- value and row hashes --------------------------------------------------------------------


@dataclass(frozen=True)
class Column:
    """A stored column: its name and ClickHouse type as ``system.columns`` reports it."""

    name: str
    type: str


_WRAPPER = re.compile(r"^(Nullable|LowCardinality)\((.*)\)$")
_FLOAT = re.compile(r"^(Float32|Float64|BFloat16)$")


def _unwrap(ch_type: str) -> tuple[str, bool]:
    """Strip ``LowCardinality`` and ``Nullable``; return the inner type and whether it is nullable."""
    nullable = False
    inner = ch_type.strip()
    while True:
        match = _WRAPPER.match(inner)
        if not match:
            return inner, nullable
        nullable = nullable or match.group(1) == "Nullable"
        inner = match.group(2).strip()


def _float_text(expr: str) -> str:
    """A non-null float as text with 9 significant digits; NaN as its marker.

    ``+ 0.`` turns -0.0 into 0.0 and widens Float32 to Float64.
    """
    digits = FLOAT_SIGNIFICANT_DIGITS - 1
    return f"if(isNaN({expr}), '{_NAN_MARKER}', printf('%.{digits}e', {expr} + 0.))"


def value_hash_args(column: Column) -> list[str]:
    """Arguments for ``cityHash64`` that encode one column of a row.

    Floats are rounded to 9 significant digits, with NULL and NaN as distinct markers, also
    inside arrays, tuples and maps. Every other type hashes its exact value, with a separate
    null flag when it is nullable.
    """
    ident = quote_identifier(column.name)
    inner, nullable = _unwrap(column.type)
    if nullable and not _FLOAT.match(inner):
        return [f"isNull({ident})", f"assumeNotNull({ident})"]
    return [_encode(ident, column.type, 0)]


def _encode(expr: str, ch_type: str, depth: int) -> str:
    """One expression that encodes ``expr`` of ``ch_type``; floats anywhere inside are rounded."""
    inner, nullable = _unwrap(ch_type)
    if nullable:
        value = _encode(f"assumeNotNull({expr})", inner, depth)
        if _FLOAT.match(inner):
            return f"if(isNull({expr}), '{_NULL_MARKER}', {value})"
        return f"tuple(isNull({expr}), {value})"
    if _FLOAT.match(inner):
        return _float_text(expr)
    if not _HAS_FLOAT.search(inner):
        return expr
    var = f"_v{depth}"
    container = re.match(r"^(Array|Tuple|Map)\((.*)\)$", inner, re.S)
    if not container:
        raise ValueError(f"cannot fingerprint the floats inside type {ch_type!r}")
    name, args = container.group(1), _split_type_args(container.group(2))
    if name == "Array":
        return f"arrayMap({var} -> {_encode(var, args[0], depth + 1)}, {expr})"
    if name == "Map":
        keys = f"arrayMap({var} -> {_encode(var, args[0], depth + 1)}, mapKeys({expr}))"
        values = f"arrayMap({var} -> {_encode(var, args[1], depth + 1)}, mapValues({expr}))"
        return f"tuple({keys}, {values})"
    elements = [
        _encode(f"tupleElement({expr}, {index})", _strip_element_name(arg), depth + 1)
        for index, arg in enumerate(args, start=1)
    ]
    return f"tuple({', '.join(elements)})"


_HAS_FLOAT = re.compile(r"\b(Float32|Float64|BFloat16)\b")


def _split_type_args(text: str) -> list[str]:
    """Split a type's arguments at top-level commas."""
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    quoted = False
    for char in text:
        if char == "'":
            quoted = not quoted
        elif not quoted and char == "(":
            depth += 1
        elif not quoted and char == ")":
            depth -= 1
        elif not quoted and char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    parts.append("".join(current).strip())
    return parts


def _strip_element_name(arg: str) -> str:
    """``name Type`` in a named tuple becomes ``Type``."""
    match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s+(.+)$", arg, re.S)
    return match.group(2) if match else arg


def row_hash_sql(key_columns: Sequence[Column], value_columns: Sequence[Column]) -> str:
    """``cityHash64`` of a row: its key columns in key order, then the value columns by name."""
    seen = {column.name for column in key_columns}
    ordered = list(key_columns) + sorted(
        (column for column in value_columns if column.name not in seen), key=lambda column: column.name
    )
    args: list[str] = []
    for column in ordered:
        args.extend(value_hash_args(column))
    return f"cityHash64({', '.join(args)})"


# --- the piece query -------------------------------------------------------------------------


def fingerprint_query(
    table: str,
    kind: str,
    columns: Sequence[Column],
    key_columns: Sequence[str],
    *,
    today: Optional[date] = None,
    column_sets: Iterable[Iterable[str]] = (),
    ticker_column: str = "ticker",
    date_column: str = "date",
    final: bool = True,
    where: Optional[str] = None,
    database: Optional[str] = None,
) -> str:
    """SQL that returns one row per piece of ``table``: its key, ``fp`` and ``fp_cols``.

    ``columns`` are the table's stored columns (see :func:`table_columns`); ``lastupdated`` and
    ``build_id`` are dropped here whatever the caller passes. ``key_columns`` is the table's
    row key (its ``ORDER BY``). Each row is hashed with its key, so ``fp`` covers every value
    column and each entry of ``fp_cols`` covers the key plus one declared column set.

    ``kind`` chooses the grouping: ``ticker_period`` by ticker and period (``today`` is
    required), ``date`` by ``date_column``, ``ticker`` by ticker, ``table`` as one piece.
    ``where`` narrows the rows read, for example to a range of tickers or periods; a caller
    that narrows must keep whole pieces.
    """
    if kind not in PIECE_KINDS:
        raise ValueError(f"unknown piece kind {kind!r}; expected one of {PIECE_KINDS}")
    stored = [column for column in columns if column.name not in EXCLUDED_COLUMNS]
    by_name = {column.name: column for column in stored}
    if not key_columns:
        raise ValueError(f"{table}: a fingerprint needs the table's key columns; rows would hash without their key")
    missing_keys = [name for name in key_columns if name not in by_name]
    if missing_keys:
        raise ValueError(f"{table}: key columns {missing_keys} are not stored columns")
    keys = [by_name[name] for name in key_columns]

    ticker_ident = quote_identifier(ticker_column)
    date_ident = quote_identifier(date_column)
    if kind in ("ticker_period", "ticker") and ticker_column not in by_name:
        raise ValueError(f"{table}: a {kind} piece needs the column {ticker_column!r}")
    if kind in ("ticker_period", "date") and date_column not in by_name:
        raise ValueError(f"{table}: a {kind} piece needs the column {date_column!r}")

    no_period = _date_literal(NO_PERIOD)
    if kind == "ticker_period":
        if today is None:
            raise ValueError("a ticker_period fingerprint needs today's date")
        ticker_expr = f"toString({ticker_ident})"
        start_expr = period_start_sql(date_ident, today)
        end_expr = period_end_sql("_period_start", today)
    elif kind == "date":
        ticker_expr = "''"
        start_expr = f"toDate({date_ident})"
        end_expr = "_period_start"
    elif kind == "ticker":
        ticker_expr = f"toString({ticker_ident})"
        start_expr = end_expr = no_period
    else:
        ticker_expr = "''"
        start_expr = end_expr = no_period

    inner = [
        f"{ticker_expr} AS _ticker",
        f"{start_expr} AS _period_start",
        f"{row_hash_sql(keys, stored)} AS _row_hash",
    ]
    map_entries: list[str] = []
    for index, column_set in enumerate(_distinct_sets(column_sets)):
        unknown = [name for name in column_set if name not in by_name]
        if unknown:
            raise ValueError(f"{table}: column set {sorted(column_set)} names columns it does not store: {unknown}")
        set_columns = [by_name[name] for name in sorted(column_set)]
        inner.append(f"{row_hash_sql(keys, set_columns)} AS _set_hash_{index}")
        map_entries.append(
            f"{column_set_key(column_set)}, cityHash64(arraySort(groupUniqArray(_set_hash_{index})))"
        )
    fp_cols = f"CAST(map({', '.join(map_entries)}), 'Map(UInt64, UInt64)')"

    source = quote_identifier(table) if database is None else f"{quote_identifier(database)}.{quote_identifier(table)}"
    inner_sql = f"SELECT {', '.join(inner)} FROM {source}{' FINAL' if final else ''}"
    if where:
        inner_sql += f" WHERE {where}"
    return (
        f"SELECT {quote_string(table)} AS `table`, {quote_string(kind)} AS kind, _ticker AS ticker, "
        f"_period_start AS period_start, {end_expr} AS period_end, "
        f"cityHash64(arraySort(groupUniqArray(_row_hash))) AS fp, {fp_cols} AS fp_cols "
        f"FROM ({inner_sql}) GROUP BY _ticker, _period_start"
    )


def _distinct_sets(column_sets: Iterable[Iterable[str]]) -> list[frozenset[str]]:
    result: list[frozenset[str]] = []
    keys: set[int] = set()
    for column_set in column_sets:
        names = frozenset(column_set)
        bad = names & EXCLUDED_COLUMNS
        if bad:
            raise ValueError(f"a column set cannot name {sorted(bad)}: they are never fingerprinted")
        key = column_set_key(names)
        if key not in keys:
            keys.add(key)
            result.append(names)
    return result


# --- reading a table's shape -----------------------------------------------------------------


def table_columns(client, table: str, database: Optional[str] = None) -> list[Column]:
    """The stored columns of ``table``, in table order, without ALIAS or EPHEMERAL columns."""
    database_expr = "currentDatabase()" if database is None else quote_string(database)
    rows = client.query(
        "SELECT name, type FROM system.columns "
        f"WHERE database = {database_expr} AND table = {quote_string(table)} "
        "AND default_kind NOT IN ('ALIAS', 'EPHEMERAL') ORDER BY position"
    ).result_rows
    if not rows:
        raise ValueError(f"table {table!r} has no columns or does not exist")
    return [Column(name, ch_type) for name, ch_type in rows]


def table_shape(client, table: str, database: Optional[str] = None) -> tuple[list[str], bool]:
    """``table``'s key columns (its sorting key) and whether reading it needs ``FINAL``."""
    database_expr = "currentDatabase()" if database is None else quote_string(database)
    rows = client.query(
        "SELECT sorting_key, engine FROM system.tables "
        f"WHERE database = {database_expr} AND name = {quote_string(table)}"
    ).result_rows
    if not rows:
        raise ValueError(f"table {table!r} does not exist")
    sorting_key, engine = rows[0]
    keys = [part.strip().strip("`") for part in sorting_key.split(",") if part.strip()]
    plain = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    expressions = [key for key in keys if not plain.match(key)]
    if expressions:
        raise ValueError(f"{table}: sorting key has expressions {expressions}; pass key_columns explicitly")
    final = engine.endswith("MergeTree") and engine not in ("MergeTree", "ReplicatedMergeTree")
    return keys, final


def table_fingerprint_query(
    client,
    table: str,
    kind: str,
    *,
    today: Optional[date] = None,
    column_sets: Iterable[Iterable[str]] = (),
    ticker_column: str = "ticker",
    date_column: str = "date",
    where: Optional[str] = None,
    database: Optional[str] = None,
) -> str:
    """:func:`fingerprint_query` for a table as it exists: columns, key and ``FINAL`` from the server."""
    keys, final = table_shape(client, table, database)
    return fingerprint_query(
        table,
        kind,
        table_columns(client, table, database),
        keys,
        today=today,
        column_sets=column_sets,
        ticker_column=ticker_column,
        date_column=date_column,
        final=final,
        where=where,
        database=database,
    )


def piece_fingerprints(client, sql: str, settings: Optional[Mapping[str, object]] = None) -> dict[tuple, tuple]:
    """Run a fingerprint query; map each piece key to ``(fp, fp_cols)``.

    The key is ``(table, kind, ticker, period_start, period_end)``.
    """
    rows = client.query(sql, settings=dict(settings or {})).result_rows
    return {tuple(row[:5]): (row[5], dict(row[6])) for row in rows}


# --- quoting ---------------------------------------------------------------------------------


def quote_identifier(value: str) -> str:
    return "`" + value.replace("`", "``") + "`"


def quote_string(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _date_literal(value: date) -> str:
    return f"toDate('{value.isoformat()}')"
