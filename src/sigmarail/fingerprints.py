"""Content fingerprints of populate pieces (ADR 0068 rules 1-3, populate-lineage.md §1-2).

A piece is a slice of one table: (table, ticker, period), (table, date), (table, ticker) or
(table). Its fingerprint is ``cityHash64(arraySort(groupUniqArray(row_hash)))``, where a row's
hash covers its key and its rounded values. Rows are read with ``FINAL`` and without
``lastupdated`` or ``build_id``, so a restamp, row order, an unmerged duplicate and noise below
9 significant digits leave it unchanged.

The query that :func:`fingerprint_query` returns selects exactly the piece-key and fingerprint
columns of ``build_state``. :func:`fingerprint_sources` is the first step of every populate run
(ADR 0068 rule 8, #409): it fingerprints every piece of each loaded source a transform reads and
writes the rows of ``build_state`` whose fingerprint changed. With them it records the ticker
gate's shell days as pieces named ``admitted_tickers`` (ADR 0135 rule 11,
:func:`fingerprint_shell_days`). Transform pieces are written by the populate driver (#412).
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sigmarail import ticker_gate

#: Columns never fingerprinted: the load stamp and the writing run (ADR 0068 rule 3), and the deletion
#: marker, which is 0 in every row a read with FINAL returns (#1682).
EXCLUDED_COLUMNS = frozenset({"lastupdated", "build_id", "is_deleted"})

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
    where_on_key: bool = False,
    database: Optional[str] = None,
    with_date_pieces: bool = False,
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

    ``where_on_key`` says that ``where`` names only key columns. With ``FINAL`` it is then read
    as ``PREWHERE``, so the merge reads only the rows kept, not every row of the parts it touches
    (a 12-ticker stamp of 8 years of ``daily_metrics`` read 17.5M rows and 2.8 GiB as a WHERE,
    91 MiB as a PREWHERE, 2026-12-12). A key condition keeps or drops every version of a row
    together, so the pieces are the same. On another column it could drop the newest version
    and keep an older one, so the caller passes ``where_on_key`` only for key conditions.

    ``with_date_pieces`` (only with ``ticker_period``) also returns the table's ``date`` pieces
    from the same read, through ``GROUPING SETS``: one pass over the rows for both kinds.
    """
    if with_date_pieces and kind != "ticker_period":
        raise ValueError("with_date_pieces goes with ticker_period pieces only")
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

    if with_date_pieces:
        inner.append(f"toDate({date_ident}) AS _date")
    source = quote_identifier(table) if database is None else f"{quote_identifier(database)}.{quote_identifier(table)}"
    inner_sql = f"SELECT {', '.join(inner)} FROM {source}{' FINAL' if final else ''}"
    if where:
        inner_sql += f" {'PREWHERE' if final and where_on_key else 'WHERE'} {where}"
    if with_date_pieces:
        # grouping(_date) is 1 on rows of the (ticker, period) set, where _date is not a key.
        by_ticker = "grouping(_date) = 1"
        return (
            f"SELECT {quote_string(table)} AS `table`, if({by_ticker}, 'ticker_period', 'date') AS kind, "
            f"if({by_ticker}, _ticker, '') AS ticker, "
            f"if({by_ticker}, _period_start, _date) AS period_start, "
            f"if({by_ticker}, {end_expr}, _date) AS period_end, "
            f"cityHash64(arraySort(groupUniqArray(_row_hash))) AS fp, {fp_cols} AS fp_cols "
            f"FROM ({inner_sql}) GROUP BY GROUPING SETS ((_ticker, _period_start), (_date))"
        )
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
    """``table``'s key columns (its sorting key) and whether reading it needs ``FINAL``.

    A view has no sorting key: its key is ``ticker``, so it is one piece per ticker and every
    other column a reader declares, dates included, counts as a value.
    """
    database_expr = "currentDatabase()" if database is None else quote_string(database)
    rows = client.query(
        "SELECT sorting_key, engine FROM system.tables "
        f"WHERE database = {database_expr} AND name = {quote_string(table)}"
    ).result_rows
    if not rows:
        raise ValueError(f"table {table!r} does not exist")
    sorting_key, engine = rows[0]
    if engine == "View":
        return ["ticker"], False
    sorting_key = sorting_key.strip()
    if sorting_key.startswith("(") and sorting_key.endswith(")"):
        sorting_key = sorting_key[1:-1]
    keys = [part.strip().strip("`") for part in sorting_key.split(",") if part.strip()]
    plain = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    expressions = [key for key in keys if not plain.match(key)]
    if expressions:
        raise ValueError(f"{table}: sorting key has expressions {expressions}; pass key_columns explicitly")
    final = engine.endswith("MergeTree") and engine not in ("MergeTree", "ReplicatedMergeTree")
    return keys, final


def replacing_version(client, table: str, database: Optional[str] = None) -> tuple[bool, Optional[str]]:
    """Whether ``table`` is a ReplacingMergeTree, and its version column if it names one.

    A merge keeps one row per sorting key: the highest version, or the last inserted when
    there is no version column or the versions tie.
    """
    database_expr = "currentDatabase()" if database is None else quote_string(database)
    rows = client.query(
        "SELECT engine, engine_full FROM system.tables "
        f"WHERE database = {database_expr} AND name = {quote_string(table)}"
    ).result_rows
    if not rows or rows[0][0] not in ("ReplacingMergeTree", "ReplicatedReplacingMergeTree"):
        return False, None
    match = re.match(r"^\w*ReplacingMergeTree\(([^)]*)\)", rows[0][1])
    args = [a.strip().strip("`") for a in match.group(1).split(",")] if match else []
    # Replicated engines name their ZooKeeper path and replica first.
    args = [a for a in args if a and not a.startswith("'")]
    return True, (args[0] if args else None)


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


# --- source pieces (ADR 0068 rule 8) --------------------------------------------------------

#: Years of year pieces fingerprinted per query. Ten years of ``sep`` with two column sets came
#: close to a 2 GB limit on two threads (#415), so a source is read in slices of this many years.
SOURCE_YEARS_PER_QUERY = 4

_DATE_TYPES = re.compile(r"^(Date|Date32)$")


@dataclass
class SourcePlan:
    """What to fingerprint for one loaded source, from its readers' declarations."""

    table: str
    column_sets: List[frozenset] = field(default_factory=list)
    date_pieces: bool = False
    readers: List[str] = field(default_factory=list)
    #: A reader reads only the table's keys (or only its lastupdated): it gets the key set.
    key_only: bool = False


@dataclass
class SourceStats:
    """One source's result, for the run log."""

    table: str
    checked: int = 0
    changed: int = 0
    removed: int = 0
    seconds: float = 0.0
    skipped: Optional[str] = None

    def line(self) -> str:
        if self.skipped:
            return f"{self.table}: skipped ({self.skipped})"
        return (
            f"{self.table}: {self.checked:,} pieces checked, {self.changed:,} changed, "
            f"{self.removed:,} removed in {self.seconds:.1f}s"
        )


def declared_reads(config: Optional[Mapping[str, Any]]) -> Dict[str, Tuple[List[str], Optional[str]]]:
    """A transform's ``reads``: ``{table: (columns, by)}``.

    A read is either a list of columns or ``{"columns": [...], "by": "date"}`` (ADR 0068 rule 4,
    #410). The table's sorting-key columns are implied and need not be listed.
    """
    reads = (config or {}).get("reads") or {}
    if not isinstance(reads, Mapping):
        raise ValueError(f"reads must be an object of table to columns, got {type(reads).__name__}")
    result: Dict[str, Tuple[List[str], Optional[str]]] = {}
    for table, read in reads.items():
        if isinstance(read, Mapping):
            columns, by = read.get("columns") or [], read.get("by")
        else:
            columns, by = read or [], None
        if isinstance(columns, str) or not all(isinstance(c, str) for c in columns):
            raise ValueError(f"reads[{table!r}] must list column names")
        if by is not None and by != "date":
            raise ValueError(f"reads[{table!r}].by must be 'date', got {by!r}")
        result[str(table)] = (list(columns), by)
    return result


def canonical_column_set(columns: Iterable[str], keys: Sequence[str]) -> frozenset:
    """The column set a read declares, as ``fp_cols`` keys it: without the excluded columns and
    the table's keys (they are hashed with every row anyway); a read of keys only is the key set.
    """
    names = frozenset(columns) - EXCLUDED_COLUMNS - frozenset(keys)
    return names or frozenset(keys)


def source_plans(specs: Iterable[Any]) -> List[SourcePlan]:
    """The loaded sources that transforms declare, with their readers' column sets.

    A source is a declared ``sources`` entry that no transform writes. It gets one ``fp_cols``
    entry per distinct column set its readers declare in ``reads``, without ``lastupdated`` and
    ``build_id``, and (table, date) pieces
    when a date-grain transform reads it or a reader declares ``by: date``. The ticker gate is
    not one of them: a run writes it, and its pieces are recorded by :func:`record_shell_days`.
    """
    specs = list(specs)
    targets = {spec.target for spec in specs if getattr(spec, "target", None)}
    plans: Dict[str, SourcePlan] = {}
    for spec in specs:
        config = getattr(spec, "config", None) or {}
        grain = str(config.get("grain") or "").strip().lower()
        reads = declared_reads(config)
        for source in spec.sources:
            if source in targets or source == ticker_gate.GATE_VIEW:
                continue
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", source):
                raise ValueError(f"{spec.target}: source {source!r} is not a table name")
            plan = plans.setdefault(source, SourcePlan(source))
            plan.readers.append(spec.target or spec.name)
            columns, by = reads.get(source, ([], None))
            # A view may read lastupdated for its freshness check; a restamp must never make
            # work (ADR 0068 rule 3), so excluded columns never enter a column set.
            names = frozenset(columns) - EXCLUDED_COLUMNS
            if names:
                if all(column_set_key(names) != column_set_key(have) for have in plan.column_sets):
                    plan.column_sets.append(names)
            else:
                plan.key_only = True
            if grain == "date" or by == "date":
                plan.date_pieces = True
    return [plans[name] for name in sorted(plans)]


def table_exists(client, table: str) -> bool:
    rows = client.query(
        "SELECT count() FROM system.tables WHERE database = currentDatabase() "
        f"AND name = {quote_string(table)}"
    ).result_rows
    return bool(rows and rows[0][0])


def _piece_shape(columns: Sequence[Column], keys: Sequence[str]) -> Tuple[str, Optional[str]]:
    """The main piece kind of a source and its date column (the first Date in its key)."""
    types = {column.name: _unwrap(column.type)[0] for column in columns}
    date_column = next((key for key in keys if _DATE_TYPES.match(types.get(key, ""))), None)
    has_ticker = "ticker" in types
    if has_ticker and date_column:
        return "ticker_period", date_column
    if has_ticker:
        return "ticker", None
    if date_column:
        return "date", date_column
    return "table", None


def _date_chunks(first: date, last: date, today: date, years_per_query: int) -> List[Tuple[date, date]]:
    """Ranges that cover [first, last] and never split a piece: year groups, then the month years."""
    cutoff = month_pieces_from(today)
    chunks: List[Tuple[date, date]] = []
    year = first.year
    while year < cutoff.year and date(year, 1, 1) <= last:
        end_year = min(year + years_per_query - 1, cutoff.year - 1)
        chunks.append((date(year, 1, 1), date(end_year, 12, 31)))
        year = end_year + 1
    if last >= cutoff:
        chunks.append((cutoff, date(max(last.year, today.year), 12, 31)))
    return chunks


def _stored_pieces(client, table: str, kind: str, where: str = "") -> Dict[tuple, tuple]:
    sql = (
        "SELECT ticker, period_start, period_end, fp, fp_cols FROM build_state FINAL "
        f"WHERE `table` = {quote_string(table)} AND kind = {quote_string(kind)}"
        + (f" AND ({where})" if where else "")
    )
    return {tuple(row[:3]): (row[3], dict(row[4])) for row in client.query(sql).result_rows}


def _delete_pieces(client, table: str, kind: str, where: str = "") -> None:
    """Delete the stored pieces of one kind, or those that match ``where``; no key list is sent."""
    client.command(
        f"DELETE FROM build_state WHERE `table` = {quote_string(table)} AND kind = {quote_string(kind)}"
        + (f" AND ({where})" if where else "")
    )


def _piece_keys_sql(
    table: str, kind: str, today: date, date_column: Optional[str], final: bool, where: str
) -> str:
    """SQL for the (ticker, period_start, period_end) of every piece the source has in ``where``."""
    date_ident = quote_identifier(date_column or "date")
    no_period = _date_literal(NO_PERIOD)
    if kind == "ticker_period":
        ticker, start, end = "toString(ticker)", period_start_sql(date_ident, today), period_end_sql("_period_start", today)
    elif kind == "date":
        ticker, start, end = "''", f"toDate({date_ident})", "_period_start"
    elif kind == "ticker":
        ticker, start, end = "toString(ticker)", no_period, no_period
    else:
        ticker, start, end = "''", no_period, no_period
    inner = (
        f"SELECT {ticker} AS _ticker, {start} AS _period_start FROM {quote_identifier(table)}"
        f"{' FINAL' if final else ''}" + (f" WHERE {where}" if where else "")
    )
    return f"SELECT DISTINCT _ticker, _period_start, {end} AS _period_end FROM ({inner})"


def _delete_vanished(
    client, table: str, kind: str, today: date, date_column: Optional[str], final: bool,
    where: str, state_where: str,
) -> None:
    """Delete the stored pieces in a slice that the source no longer has.

    ClickHouse selects them: the pieces stored in ``state_where`` whose key the source's rows in
    ``where`` do not give, so the statement stays small however many pieces vanished.
    """
    keys = _piece_keys_sql(table, kind, today, date_column, final, where)
    condition = f"(ticker, period_start, period_end) NOT IN ({keys})"
    _delete_pieces(client, table, kind, f"{state_where} AND {condition}" if state_where else condition)


def partition_local_final(client, table: str, keys: Sequence[str], settings=None) -> bool:
    """Whether ``FINAL`` may merge each partition on its own for ``table``.

    True when every row of a key lies in one partition: always when the partition key reads only
    key columns, otherwise when no key has rows in two partitions today. ``FINAL`` across all
    partitions of a wide table (``sf1``, 146 partitions, 112 columns) needs over 2 GB on two
    threads; partition by partition it reads all of it in about 14 s.
    """
    rows = client.query(
        "SELECT partition_key FROM system.tables WHERE database = currentDatabase() "
        f"AND name = {quote_string(table)}"
    ).result_rows
    partition_key = (rows[0][0] if rows else "") or ""
    if not partition_key.strip():
        return True
    names = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b(?!\s*\()", partition_key))
    if names <= set(keys):
        return True
    key_list = ", ".join(quote_identifier(key) for key in keys)
    spanning = client.query(
        f"SELECT count() FROM (SELECT 1 FROM {quote_identifier(table)} GROUP BY {key_list} "
        "HAVING uniqExact(_partition_id) > 1)",
        settings=dict(settings or {}),
    ).result_rows[0][0]
    return spanning == 0


#: Most ticker buckets a slice is split into after memory errors.
MAX_TICKER_BUCKETS = 64


def is_memory_limit_error(error: Exception) -> bool:
    text = str(error)
    return "MEMORY_LIMIT_EXCEEDED" in text or "memory limit exceeded" in text.lower()


def _fingerprint_slice(
    client, plan, kind, columns, keys, final, today, date_column, chunk, where, settings
) -> Dict[tuple, tuple]:
    """Fingerprints of the pieces in one slice, split smaller after a memory error.

    Per-ticker pieces split into ticker-hash buckets (a piece is one ticker), date pieces into
    halves of the date range (a piece is one date). Splits never cut a piece.
    """
    def run(extra: str) -> Dict[tuple, tuple]:
        condition = " AND ".join(part for part in (where, extra) if part) or None
        sql = fingerprint_query(
            plan.table, kind, columns, keys,
            today=today, column_sets=plan.column_sets,
            date_column=date_column or "date", final=final, where=condition,
        )
        return {key[2:]: value for key, value in piece_fingerprints(client, sql, settings).items()}

    if kind in ("ticker_period", "ticker"):
        buckets = 1
        while True:
            try:
                if buckets == 1:
                    return run("")
                result: Dict[tuple, tuple] = {}
                for bucket in range(buckets):
                    result.update(run(f"cityHash64(toString(`ticker`)) % {buckets} = {bucket}"))
                return result
            except Exception as error:  # noqa: BLE001 - only memory errors are retried
                if not is_memory_limit_error(error) or buckets >= MAX_TICKER_BUCKETS:
                    raise
                buckets *= 4
    try:
        return run("")
    except Exception as error:  # noqa: BLE001
        if not is_memory_limit_error(error) or chunk is None or chunk[0] >= chunk[1]:
            raise
    first, last = chunk
    middle = date.fromordinal((first.toordinal() + last.toordinal()) // 2)
    result = {}
    for half in ((first, middle), (date.fromordinal(middle.toordinal() + 1), last)):
        lo, hi = (_date_literal(day) for day in half)
        result.update(_fingerprint_slice(
            client, plan, kind, columns, keys, final, today, date_column, half,
            f"{quote_identifier(date_column)} BETWEEN {lo} AND {hi}", settings,
        ))
    return result


def _fingerprint_slices(
    client, plan, kinds, columns, keys, final, today, date_column, chunk, where, settings
) -> Dict[str, Dict[tuple, tuple]]:
    """Fingerprints of one slice by kind; ticker_period and date pieces in one read when both."""
    if list(kinds) == ["ticker_period", "date"]:
        sql = fingerprint_query(
            plan.table, "ticker_period", columns, keys,
            today=today, column_sets=plan.column_sets, date_column=date_column,
            final=final, where=where or None, with_date_pieces=True,
        )
        try:
            result: Dict[str, Dict[tuple, tuple]] = {name: {} for name in kinds}
            for key, value in piece_fingerprints(client, sql, settings).items():
                result[key[1]][key[2:]] = value
            return result
        except Exception as error:  # noqa: BLE001 - only memory errors fall back
            if not is_memory_limit_error(error):
                raise
    return {
        name: _fingerprint_slice(
            client, plan, name, columns, keys, final, today, date_column, chunk, where, settings
        )
        for name in kinds
    }


def fingerprint_source(
    client,
    plan: SourcePlan,
    today: date,
    *,
    settings: Optional[Mapping[str, object]] = None,
    years_per_query: int = SOURCE_YEARS_PER_QUERY,
) -> SourceStats:
    """Fingerprint every piece of one source; write changed pieces and delete vanished ones.

    A piece whose ``fp`` and ``fp_cols`` equal its stored row is not written, so a no-change
    restamp writes nothing. A stored piece the source no longer has (a rename moved its rows,
    or the period rolled into a year piece) is deleted.
    """
    started = time.monotonic()
    stats = SourceStats(plan.table)
    if not table_exists(client, plan.table):
        stats.skipped = "table does not exist"
        return stats
    columns = table_columns(client, plan.table)
    keys, final = table_shape(client, plan.table)
    if final and partition_local_final(client, plan.table, keys, settings):
        settings = {**dict(settings or {}), "do_not_merge_across_partitions_select_final": 1}
    sets: List[frozenset] = []
    for names in list(plan.column_sets) + ([frozenset(keys)] if plan.key_only else []):
        canonical = canonical_column_set(names, keys)
        if canonical not in sets:
            sets.append(canonical)
    plan = SourcePlan(plan.table, sets, plan.date_pieces, plan.readers, plan.key_only)
    main_kind, date_column = _piece_shape(columns, keys)
    kinds = [main_kind]
    if plan.date_pieces and date_column and main_kind != "date":
        kinds.append("date")
    # Pieces of a kind the source no longer has (no reader needs its date pieces any more).
    for kind in PIECE_KINDS:
        if kind not in kinds:
            unused = len(_stored_pieces(client, plan.table, kind))
            if unused:
                _delete_pieces(client, plan.table, kind)
                stats.removed += unused

    bounds = None
    if date_column:
        first, last, row_count = client.query(
            f"SELECT min({quote_identifier(date_column)}), max({quote_identifier(date_column)}), count() "
            f"FROM {quote_identifier(plan.table)}",
            settings=dict(settings or {}),
        ).result_rows[0]
        bounds = (first, last) if row_count else None

    combined = len(kinds) == 2  # ticker_period and date pieces from one read
    for kind in ([main_kind] if combined else kinds):
        dated = kind in ("ticker_period", "date")
        if dated and bounds:
            chunks = _date_chunks(bounds[0], bounds[1], today, years_per_query)
        elif dated:
            chunks = []
        else:
            chunks = [None]
        slice_kinds = kinds if combined else [kind]
        seen: Dict[str, set] = {name: set() for name in slice_kinds}
        for chunk in chunks:
            where = state_where = ""
            if chunk is not None:
                lo, hi = (_date_literal(day) for day in chunk)
                where = f"{quote_identifier(date_column)} BETWEEN {lo} AND {hi}"
                state_where = f"period_start BETWEEN {lo} AND {hi}"
            fresh_by_kind = _fingerprint_slices(
                client, plan, slice_kinds, columns, keys, final, today, date_column, chunk, where, settings
            )
            for name in slice_kinds:
                fresh = fresh_by_kind.get(name, {})
                stored = _stored_pieces(client, plan.table, name, state_where)
                changed = [key for key, value in fresh.items() if stored.get(key) != value]
                removed = [key for key in stored if key not in fresh]
                if changed:
                    client.insert(
                        "build_state",
                        [[plan.table, name, *key, fresh[key][0], fresh[key][1]] for key in changed],
                        column_names=list(FINGERPRINT_COLUMNS),
                    )
                if removed:
                    _delete_vanished(
                        client, plan.table, name, today, date_column, final, where, state_where
                    )
                stats.checked += len(fresh)
                stats.changed += len(changed)
                stats.removed += len(removed)
                seen[name].update(stored)
                seen[name].update(fresh)
        # Stored pieces outside every range read (the source lost its earliest or latest rows).
        for name in slice_kinds:
            leftovers = [key for key in _stored_pieces(client, plan.table, name) if key not in seen[name]]
            if leftovers:
                # Every range read is one span (the chunks are contiguous): delete what lies outside it.
                if chunks and chunks[0] is not None:
                    lo, hi = _date_literal(chunks[0][0]), _date_literal(chunks[-1][1])
                    _delete_pieces(client, plan.table, name, f"NOT (period_start BETWEEN {lo} AND {hi})")
                else:
                    _delete_pieces(client, plan.table, name)
                stats.removed += len(leftovers)
    stats.seconds = time.monotonic() - started
    return stats


# --- the ticker gate's shell days and IDs (ADR 0135 rule 11) ---------------------------------

#: The ``table`` of the pieces that say which ID each admitted ticker has, by date. They have a name
#: of their own, so the shell-day pieces and their readers stay as they are.
ADMITTED_IDS = f"{ticker_gate.GATE_VIEW}:permaticker"
#: The loaded tables a ticker's first price comes from. Not ``tickers.firstpricedate``: some tickers
#: have rows before it.
FIRST_PRICE_TABLES = ("sep", "sfp")


def shell_day_pieces_sql(today: date) -> str:
    """One row per shell-day piece, in the columns of :data:`FINGERPRINT_COLUMNS`.

    A shell day is a (ticker, day) inside a shell window of the gate. The days are cut as a dated
    per-ticker source is (ADR 0068 rule 1): one piece per ticker and period, and one per date.
    A piece's ``fp`` is the hash of its sorted distinct (ticker, day) pairs, so it changes when
    a window is set, moved or removed over the piece, and at no other change to ``actions``.
    """
    start = period_start_sql("day", today)
    end = period_end_sql("_period_start", today)
    return (
        f"SELECT {quote_string(ticker_gate.GATE_VIEW)} AS `table`, piece.1 AS kind, piece.2 AS ticker, "
        "piece.3 AS period_start, piece.4 AS period_end, "
        "cityHash64(arraySort(groupUniqArray(cityHash64(shell_ticker, day)))) AS fp, "
        "CAST(map(), 'Map(UInt64, UInt64)') AS fp_cols "
        "FROM (SELECT shell_ticker, day, arrayJoin([('ticker_period', shell_ticker, _period_start, "
        f"{end}), ('date', '', day, day)]) AS piece "
        f"FROM (SELECT ticker AS shell_ticker, day, {start} AS _period_start "
        f"FROM ({ticker_gate.SHELL_DAYS_SQL}))) "
        "GROUP BY piece"
    )


def reads_shell_days(specs: Iterable[Any]) -> bool:
    """Whether any transform in ``specs`` reads the ticker gate, and so takes its shell days."""
    return any(ticker_gate.reads_gate(getattr(spec, "body", None) or "") for spec in specs)


def fingerprint_shell_days(
    client, today: date, *, settings: Optional[Mapping[str, object]] = None
) -> SourceStats:
    """Record the gate's shell days as pieces; write changed pieces and delete vanished ones.

    One read of the gate. A piece whose ``fp`` equals its stored row is not written. A stored
    piece with no shell day left (a window moved or removed, or its month rolled into a year
    piece) is removed by deleting that kind's pieces and writing the rows just read again: a
    mutation cannot read the gate view, and the pieces are few (one per shell ticker and period,
    one per shell date).
    """
    started = time.monotonic()
    table = ticker_gate.GATE_VIEW
    stats = SourceStats(table)
    if not table_exists(client, table):
        stats.skipped = "table does not exist"
        return stats
    sql = shell_day_pieces_sql(today)
    fresh = piece_fingerprints(client, sql, {**ticker_gate.QUERY_SETTINGS, **dict(settings or {})})
    _replace_pieces(client, stats, fresh)
    stats.seconds = time.monotonic() - started
    return stats


def _replace_pieces(client, stats: SourceStats, fresh: Mapping[tuple, tuple]) -> None:
    """Make the stored pieces of ``stats.table`` equal ``fresh``, writing only what differs."""
    table = stats.table
    stored = {
        (table, kind, *key): value
        for kind in PIECE_KINDS
        for key, value in _stored_pieces(client, table, kind).items()
    }
    changed = [key for key, value in fresh.items() if stored.get(key) != value]
    removed = [key for key in stored if key not in fresh]
    rewritten = {key[1] for key in removed}
    for kind in sorted(rewritten):
        _delete_pieces(client, table, kind)
    write = [key for key in fresh if key[1] in rewritten or stored.get(key) != fresh[key]]
    if write:
        client.insert(
            "build_state",
            [[*key, fresh[key][0], fresh[key][1]] for key in write],
            column_names=list(FINGERPRINT_COLUMNS),
        )
    stats.checked, stats.changed, stats.removed = len(fresh), len(changed), len(removed)


def admitted_ids_sql(price_tables: Sequence[str]) -> str:
    """One row per admitted ticker with a price: the date its ID counts from, and the hash of the two.

    This decides which dates a change of a ticker or its ID makes stale: those from ``since``, the
    ticker's first price. A renamed ticker's rows carry the new ticker on every date, so a rename
    counts from the old ticker's first price.
    """
    prices = " UNION ALL ".join(
        f"SELECT ticker, min(date) AS first FROM {quote_identifier(t)} GROUP BY ticker" for t in price_tables)
    return (
        "SELECT p.since AS since, cityHash64(g.ticker, g.permaticker) AS pair "
        f"FROM {ticker_gate.GATE_VIEW} AS g "
        f"INNER JOIN (SELECT ticker, min(first) AS since FROM ({prices}) GROUP BY ticker) AS p "
        "ON g.ticker = p.ticker"
    )


def admitted_id_pieces_sql(price_tables: Sequence[str]) -> str:
    """One ``date`` piece per price date, in the columns of :data:`FINGERPRINT_COLUMNS`.

    A piece's ``fp`` is the sum of the pairs (ticker, ID) that count on its date, so it changes with
    the ID or admission of a ticker that had a price by then, and with nothing else in ``tickers``.
    """
    dates = " UNION DISTINCT ".join(f"SELECT DISTINCT date FROM {quote_identifier(t)}" for t in price_tables)
    return (
        f"SELECT {quote_string(ADMITTED_IDS)} AS `table`, 'date' AS kind, '' AS ticker, "
        "since AS period_start, since AS period_end, sum(added) OVER (ORDER BY since) AS fp, "
        "CAST(map(), 'Map(UInt64, UInt64)') AS fp_cols "
        f"FROM (SELECT since, sum(pair) AS added FROM ({admitted_ids_sql(price_tables)} "
        f"UNION ALL SELECT date AS since, toUInt64(0) AS pair FROM ({dates})) GROUP BY since)"
    )


def declares_admitted_ids(specs: Iterable[Any]) -> bool:
    """Whether any transform in ``specs`` declares the ticker gate, and so takes its IDs by date."""
    return any(ticker_gate.GATE_VIEW in (getattr(spec, "sources", None) or []) for spec in specs)


def fingerprint_admitted_ids(client, *, settings: Optional[Mapping[str, object]] = None) -> SourceStats:
    """Record the gate's IDs by date, as :func:`fingerprint_shell_days` records its shell days."""
    started = time.monotonic()
    stats = SourceStats(ADMITTED_IDS)
    prices = [t for t in FIRST_PRICE_TABLES if table_exists(client, t)]
    if not table_exists(client, ticker_gate.GATE_VIEW) or not prices:
        stats.skipped = "table does not exist"
        return stats
    _replace_pieces(client, stats, piece_fingerprints(
        client, admitted_id_pieces_sql(prices), {**ticker_gate.QUERY_SETTINGS, **dict(settings or {})}))
    stats.seconds = time.monotonic() - started
    return stats


def fingerprint_sources(
    client,
    specs: Iterable[Any],
    today: date,
    *,
    settings: Optional[Mapping[str, object]] = None,
    log: Callable[[str], None] = print,
    years_per_query: int = SOURCE_YEARS_PER_QUERY,
    shell_days: bool = True,
) -> List[SourceStats]:
    """Fingerprint every loaded source the transforms in ``specs`` read (ADR 0068 rule 8).

    It runs whoever changed the sources (the load, the splice, renames or a repair), because it
    reads the rows themselves and never their ``lastupdated``. One log line per source. When a
    transform reads the ticker gate, the gate's shell days are recorded too (ADR 0135 rule 11),
    from the stored gate as it stands. A run that writes the gate passes ``shell_days=False``,
    writes it, then calls :func:`record_shell_days` (rule 12).
    """
    specs = list(specs)
    results = []
    for plan in source_plans(specs):
        stats = fingerprint_source(client, plan, today, settings=settings, years_per_query=years_per_query)
        log(f"{'⚠️' if stats.skipped else '🔏'} Source fingerprints: {stats.line()}")
        results.append(stats)
    missing = [stats.table for stats in results if stats.skipped]
    log(
        f"{'⚠️' if missing else '🔏'} Source fingerprints: {len(results) - len(missing)} sources, "
        f"{sum(s.checked for s in results):,} pieces checked, {sum(s.changed for s in results):,} changed, "
        f"{sum(s.removed for s in results):,} removed in {sum(s.seconds for s in results):.1f}s"
        + (f"; missing sources: {', '.join(missing)}" if missing else "")
    )
    if shell_days:
        results.extend(record_shell_days(client, specs, today, settings=settings, log=log))
    return results


def record_shell_days(
    client,
    specs: Iterable[Any],
    today: date,
    *,
    settings: Optional[Mapping[str, object]] = None,
    log: Callable[[str], None] = print,
) -> List[SourceStats]:
    """Record the stored gate's shell days when a transform in ``specs`` reads the gate, and its IDs
    by date when one declares it as a source (rule 11)."""
    specs = list(specs)
    results = []
    if reads_shell_days(specs):
        results.append(fingerprint_shell_days(client, today, settings=settings))
        log(f"{'⚠️' if results[-1].skipped else '🔏'} Shell days: {results[-1].line()}")
    if declares_admitted_ids(specs):
        results.append(fingerprint_admitted_ids(client, settings=settings))
        log(f"{'⚠️' if results[-1].skipped else '🔏'} IDs by date: {results[-1].line()}")
    return results


# --- quoting ---------------------------------------------------------------------------------


def quote_identifier(value: str) -> str:
    return "`" + value.replace("`", "``") + "`"


def quote_string(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _date_literal(value: date) -> str:
    return f"toDate('{value.isoformat()}')"
