"""The populate driver on recorded lineage (ADR 0068 rules 5-7, 9 and 11; populate-lineage.md §3-7).

For each transform, in schedule order, one SQL query over ``build_state`` (:func:`staleness_sql`)
returns the transform's stale pieces and why:

* **Expected pieces** come from the sources' pieces: the (ticker, period) pieces of its
  per-ticker sources for a per-ticker transform, the date pieces of its sources for a
  date-grain one. A date-grain view may write dates its sources lack (a report period), so its
  own recorded dates inside its sources' span stay expected.
* **Input fingerprints**, one per source: every source piece in the piece's range widened by the
  transform's ``lookback`` and ``lookahead_sessions`` (plus its ``benchmarks``' pieces), each
  hashed with its key and the ``fp_cols`` entry of the columns the transform reads from that
  source. Readers compare only the columns they read: the early cutoff of rule 6.
* **Self reach** (ADR 0124 rule 3): a view that declares ``"self_reach": 1`` continues each
  ticker from its own stored previous row. Its target's piece just before the piece, per ticker,
  is one more input, named after the target and hashed on the columns the view reads from it:
  a rebuilt piece whose stored values changed stales the next piece, one whose values did not
  stops the cascade (rule 6's early cutoff). The driver follows the cascade in the same run.
* **Causes:** ``new`` (no state row), ``code`` (the view's SQL changed), ``input:<source>`` and
  ``orphan`` (a recorded piece no longer expected).

The input fingerprint combines its pieces by a sum modulo 2^64 of their hashes, where the
design doc says "the hash of the sorted pairs". Both are order-independent and change when any
piece's key or column fingerprint changes. A sum over a window is also one running total less
another, which is how the query finds it (ADR 0141): it reads pieces plus source pieces, not
pieces times source pieces. A per-ticker transform is checked in slices of its tickers, and a
scoped chunk by its own tickers.

:class:`Driver` rebuilds the stale pieces chunk by chunk in rule 7's order: read the inputs,
insert through the view, delete the keys the chunk no longer produces, fingerprint what was
stored, then write the state rows. A stop at any step leaves the piece stale.

Periods are cut by :func:`effective_today`, which keeps last year's months as month pieces until
:meth:`Driver.rollover` merges them after a run that leaves nothing stale (rule 11).
"""

from __future__ import annotations

import fcntl
import hashlib
import logging
import math
import re
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set, Tuple, TypeVar

from sigmarail_spec.lang.screener import screener_source_tables

from sigmarail import fingerprints as fpm
from sigmarail import ticker_gate
from sigmarail.build_id import BUILD_ID_COLUMN, MARKER_COLUMN, build_id_text
from sigmarail.fingerprints import _date_literal as date_literal
from sigmarail.fingerprints import quote_identifier, quote_string
from sigmarail.populate_retry import RETRY_DELAYS, RetryingClient, first_line, is_memory_error, say
from sigmarail.refresh_scope import TransformLineage, transform_lineage
from sigmarail.replace_rows import replace_rows
from sigmarail.sql_script import normalise_sql
from sigmarail.stock_key import OLD_TICKER, STOCK_KEY, old_ticker_rows, refuse_repeated_rows, rows_of
from sigmarail.transform_sql import output_columns, view_call

# A delete that matches rows in more than one partition is sent once for each partition when
# the table has more parts than SPLIT_DELETE_PARTS and the rows are in at most
# SPLIT_DELETE_PARTITIONS partitions (a six-month chunk of a table partitioned by month is in
# seven); otherwise it is one delete over the table. See ``Driver._delete_in_partitions``.
SPLIT_DELETE_PARTS = 64
SPLIT_DELETE_PARTITIONS = 12

# A delete that matches rows in more than one partition is sent once for each partition when
# the table has more parts than SPLIT_DELETE_PARTS and the rows are in at most
# SPLIT_DELETE_PARTITIONS partitions (a six-month chunk of a table partitioned by month is in
# seven); otherwise it is one delete over the table. See ``Driver._delete_in_partitions``.
SPLIT_DELETE_PARTS = 64
SPLIT_DELETE_PARTITIONS = 12

logger = logging.getLogger(__name__)

Key = Tuple[str, date, date]
T = TypeVar("T")

#: Snapshots written once and never rewritten (ADR 0047 rule 3). No source can rebuild their
#: history, so the driver never deletes their rows: a chunk that writes nothing for a date that
#: already has a snapshot keeps it (#996).
SNAPSHOT_TABLES = frozenset({"ticker_classification_daily"})

#: A snapshot of the newest data date with fewer rows than this share of the tickers the view
#: would write for it fails the run (#996).
SNAPSHOT_MIN_SHARE = 0.9

#: Window bounds for ``lookback: all`` and ``lookahead_sessions: all``.
WINDOW_MIN = "toDate32('1900-01-01')"
WINDOW_MAX = "toDate32('2299-12-31')"

#: Range of a view that takes no date parameters: it rewrites all of its target. The bounds of
#: ClickHouse's Date type.
WHOLE_RANGE = (date(1970, 1, 1), date(2149, 6, 6))

#: Stale dates of a date-grain transform this many days apart or closer run as one range.
DATE_GAP_DAYS = 7

#: Longest range a date-piece refresh fingerprints at once.
DATE_PIECE_SLICE_DAYS = 366

#: How far before a chunk's start a view may write rows (a week's Monday is at most 6 days back).
CHUNK_EARLY_DAYS = 31

#: Most rounds a self-reach cascade runs in one run; what is left stays stale for the next run.
SELF_REACH_ROUNDS = 400

QUERY_SETTINGS = {"join_use_nulls": 0}

#: The latest sessions a ``--recent`` run looks at to find where to start. Three weeks: a weekly
#: table's latest row is the Monday of its last closed week, up to ten sessions back.
RECENT_SESSIONS = 15
#: Pieces in one slice of a per-ticker transform's check (ADR 0141 rule 3).
SLICE_PIECES = 70_000
#: Times one slice is cut in two after it passed its own memory limit, before the failure stands:
#: at most 64 queries where there was one.
SLICE_SPLITS = 6
#: Parts a statement's tickers are cut into at most, each time it passes its own memory limit.
MAX_TICKER_PARTS = 64
#: Times a chunk that replaces its rows runs again after the server went away.
SERVER_RESTARTS = 3
#: ClickHouse's words when a query passed its own ``max_memory_usage``, as 26.5 and 26.6 send
#: them. The server's limit reads "(total) memory limit exceeded" (26.5): that is other queries'
#: memory, and does not match.
QUERY_MEMORY_LIMIT = re.compile(r"\bquery memory limit exceeded", re.IGNORECASE)


def sessions_to_days(sessions: int) -> int:
    """Calendar days that hold ``sessions`` trading sessions: 365/252 days a session, plus a week."""
    return 0 if sessions <= 0 else math.ceil(sessions * 1.45) + 7


# --- periods and the rollover ----------------------------------------------------------------


def effective_today(client, today: date) -> date:
    """The date that cuts periods: ``today``, unless last year's months still await the rollover.

    While transform pieces are recorded, month pieces of a year that ``today`` would put in a
    year piece stay months until :meth:`Driver.rollover` merges them (rule 11): periods are cut
    as on 31 December of the year after the oldest month piece. With no transform piece yet
    (before the bootstrap) source pieces roll over with the calendar.
    """
    built = client.query(
        "SELECT count() FROM build_state WHERE code_fp != 0 AND kind = 'ticker_period'"
    ).result_rows[0][0]
    if not built:
        return today
    oldest = client.query(
        "SELECT min(period_start) FROM build_state FINAL "
        "WHERE kind = 'ticker_period' AND dateDiff('day', period_start, period_end) < 31"
    ).result_rows[0][0]
    if oldest and oldest > fpm.NO_PERIOD and oldest < fpm.month_pieces_from(today):
        return date(oldest.year + 1, 12, 31)
    return today


def rollover_due(effective: date, today: date) -> bool:
    return fpm.month_pieces_from(effective) < fpm.month_pieces_from(today)


# --- transforms ------------------------------------------------------------------------------


def code_fingerprint(body: str) -> int:
    """Hash of a view's normalised ``SELECT``, without comments or its ``COMMENT`` (rule 5).

    A view that reads the ticker gate hashes the gate's definition and mapping seed with it
    (ADR 0135 rules 1 and 12), so a new mapping version or a change to the definition marks
    the view's pieces stale, and a storage-only edit to the gate's file does not.
    """
    if ticker_gate.reads_gate(body):
        body = f"{body}\n{ticker_gate.gate_sql()}"
    return hash_sql(normalise_sql(body))


def hash_sql(text: str) -> int:
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big") or 1


@dataclass
class Node:
    """One transform: its lineage and its target's shape."""

    spec: Any
    lineage: TransformLineage
    target: str
    kind: str  # ticker_period, date or table
    date_column: Optional[str]
    keys: List[str]
    columns: List[fpm.Column]
    final: bool
    scoped: bool
    ranged: bool
    code_fp: int
    column_sets: List[frozenset] = field(default_factory=list)
    #: A per-ticker target keeps date pieces too when a date-grain or ``by: date`` reader reads it, or
    #: a ``screener`` query can: a session capture takes them as the daily-load marker (ADR 0099 rule 1).
    date_pieces: bool = False
    has_build_id: bool = True
    #: Written once and never rewritten: the driver deletes none of its rows (SNAPSHOT_TABLES).
    snapshot: bool = False
    #: A ReplacingMergeTree target: an insert replaces the row of the same key on merge.
    replacing: bool = False
    #: Its version column, when it names one.
    version: Optional[str] = None
    #: It has ``is_deleted``: a chunk replaces its rows by inserts, with a marker for each key that is
    #: gone (:mod:`sigmarail.replace_rows`), and every read of it needs ``FINAL``.
    markers: bool = False
    #: Its SQL reads the ticker gate, so the gate's shell days are one more input (ADR 0135 rule 11).
    gated: bool = False

    @property
    def per_ticker(self) -> bool:
        return self.kind == "ticker_period"

    @property
    def sources(self) -> List[str]:
        return [s for s in self.lineage.sources if s != self.target]


def build_nodes(
    client,
    specs: Sequence[Any],
    all_specs: Sequence[Any],
    bodies: Optional[Mapping[str, str]] = None,
) -> List[Node]:
    """Nodes for ``specs``; column sets and date pieces follow every reader in ``all_specs``.

    ``bodies`` maps a view name to its ``SELECT`` as written in its source file. The code
    fingerprint hashes that text rather than the stored view, which ClickHouse reformats.
    """
    readers: Dict[str, List[TransformLineage]] = defaultdict(list)
    for spec in all_specs:
        lineage = transform_lineage(spec.config, spec.target)
        for source in lineage.sources:
            readers[source].append(lineage)
    captured = screener_source_tables()
    nodes = []
    for spec in specs:
        lineage = transform_lineage(spec.config, spec.target)
        columns = fpm.table_columns(client, spec.target)
        keys, final = fpm.table_shape(client, spec.target)
        replacing, version = fpm.replacing_version(client, spec.target)
        _, date_column = fpm._piece_shape(columns, keys)
        names = {c.name for c in columns}
        if not date_column:
            kind = "table"
        elif lineage.grain == "ticker":
            if "ticker" not in names:
                raise ValueError(f"{spec.target}: a per-ticker target needs a ticker column")
            kind = "ticker_period"
        else:
            kind = "date"
        sets: List[frozenset] = []
        by_date = spec.target in captured
        for reader in readers.get(spec.target, []):
            read = reader.reads.get(spec.target)
            canonical = fpm.canonical_column_set(read.columns if read else (), keys)
            if canonical not in sets:
                sets.append(canonical)
            by_date = by_date or reader.grain == "date" or bool(read and read.by_date)
        if lineage.self_reach:
            # The view's next piece reads these columns of its previous piece (ADR 0124 rule 3).
            canonical = fpm.canonical_column_set(lineage.self_read.columns, keys)
            if canonical not in sets:
                sets.append(canonical)
        params = set(getattr(spec, "param_names", ()) or ())
        body = (bodies or {}).get(spec.view_name) or spec.body
        nodes.append(Node(
            spec=spec, lineage=lineage, target=spec.target, kind=kind, date_column=date_column,
            keys=keys, columns=columns, final=final,
            scoped=kind == "ticker_period" and "work_chunk" in params,
            ranged=kind != "table" and "chunk_start_date" in params,
            code_fp=code_fingerprint(body), column_sets=sets,
            date_pieces=by_date and kind == "ticker_period",
            has_build_id=BUILD_ID_COLUMN in names,
            snapshot=spec.target in SNAPSHOT_TABLES,
            replacing=replacing, version=version, markers=MARKER_COLUMN in names,
            gated=ticker_gate.reads_gate(body),
        ))
    return nodes


# --- the staleness query ---------------------------------------------------------------------


@dataclass(frozen=True)
class SourceInput:
    """How a node's pieces read one source's pieces."""

    source: str
    #: ticker (same ticker and benchmarks), date (date pieces in the window), all, none, or self
    #: (the target's own piece just before the piece, same ticker: ADR 0124 rule 3).
    mode: str
    kind: str  # the source's piece kind read; '' for none
    set_key: int = 0
    #: The source has (ticker, period) pieces, however it is read: they make the expected pieces
    #: of a per-ticker transform, also when it reads the source ``by: date``.
    ticker_pieces: bool = False
    #: An input and nothing more (the gate's shell days and IDs, ADR 0135 rule 11): its pieces make no
    #: piece of the node expected, and a piece recorded without it reads as recorded with none.
    input_only: bool = False


def table_kinds(client) -> Dict[str, Set[str]]:
    kinds: Dict[str, Set[str]] = defaultdict(set)
    for table, kind in client.query("SELECT DISTINCT `table`, toString(kind) FROM build_state").result_rows:
        kinds[table].add(kind)
    return kinds


def source_inputs(client, node: Node, kinds: Mapping[str, Set[str]]) -> List[SourceInput]:
    """The pieces each source contributes to a node's inputs (populate-lineage.md §3)."""
    result = []
    for source in node.sources:
        if source == ticker_gate.GATE_VIEW:
            # A view that declares the gate takes its IDs by date; the shell days are added below.
            result.append(SourceInput(
                fpm.ADMITTED_IDS, "all" if node.kind == "table" else "date", "date", input_only=True))
            continue
        read = node.lineage.reads.get(source)
        have = kinds.get(source, set())
        if node.per_ticker and not (read and read.by_date) and "ticker_period" in have:
            mode, kind = "ticker", "ticker_period"
        elif node.kind != "table" and "date" in have:
            mode, kind = "date", "date"
        elif "ticker" in have:
            mode, kind = ("ticker" if node.per_ticker else "all"), "ticker"
        elif have:
            mode, kind = "all", sorted(have)[0]
            if node.kind != "table" and kind == "ticker_period":
                logger.warning(
                    "%s reads %s, which has no date pieces in build_state; its whole state is the input",
                    node.target, source,
                )
        else:
            mode, kind = "none", ""
        set_key = 0
        if kind:
            source_keys, _ = fpm.table_shape(client, source)
            set_key = fpm.column_set_key(fpm.canonical_column_set(read.columns if read else (), source_keys))
        result.append(SourceInput(source, mode, kind, set_key, "ticker_period" in have))
    if node.lineage.self_reach and node.per_ticker:
        canonical = fpm.canonical_column_set(node.lineage.self_read.columns, node.keys)
        result.append(SourceInput(node.target, "self", node.kind, fpm.column_set_key(canonical)))
    if node.gated and ticker_gate.GATE_VIEW not in {i.source for i in result}:
        # The shell days are cut by ticker and period and by date, whether or not any exist now.
        if node.per_ticker:
            mode, kind = "ticker", "ticker_period"
        else:
            mode, kind = ("date" if node.kind == "date" else "all"), "date"
        result.append(SourceInput(ticker_gate.GATE_VIEW, mode, kind, input_only=True))
    return result


def _state(table: str, kind: str, where: str = "") -> str:
    return (f"FROM build_state FINAL WHERE `table` = {quote_string(table)} AND kind = {quote_string(kind)}"
            + (f" AND {where}" if where else ""))


def _in_list(values: Iterable[str]) -> str:
    return ", ".join(quote_string(v) for v in values)


def ticker_condition(node: Node, part: Optional[Tuple[int, int]] = None, tickers: Optional[str] = None) -> str:
    """The condition on a ``ticker`` column that narrows a per-ticker node's check; ``''`` for none.

    ``part`` is ``(parts, part)``, one slice of the tickers by hash (ADR 0141 rule 3), and
    ``tickers`` a subquery of tickers (a scoped chunk's, rule 4). A date-grain or whole-table
    node has no ticker to narrow by.
    """
    if not node.per_ticker:
        return ""
    conditions = []
    if part is not None and int(part[0]) > 1:
        conditions.append(f"cityHash64(ticker) % {int(part[0])} = {int(part[1])}")
    if tickers:
        conditions.append(f"ticker IN ({tickers})")
    return " AND ".join(conditions)


def expected_sql(node: Node, inputs: Sequence[SourceInput], only: str = "") -> str:
    """The node's expected piece keys, from its sources' pieces in ``build_state``.

    ``only`` (:func:`ticker_condition`) narrows a per-ticker node's pieces where ``build_state``
    is read, so a slice or a chunk reads only its own tickers' state.
    """
    rec = f"SELECT ticker, period_start, period_end {_state(node.target, node.kind)}"
    no_period = date_literal(fpm.NO_PERIOD)
    if node.kind == "table":
        if any(i.kind for i in inputs if not i.input_only):
            return f"SELECT '' AS ticker, {no_period} AS period_start, {no_period} AS period_end"
        return rec
    if node.per_ticker:
        if only:
            rec += f" AND {only}"
        tables = sorted({i.source for i in inputs if i.ticker_pieces and not i.input_only})
        if not tables:
            return rec
        sources = (f"FROM build_state FINAL WHERE `table` IN ({_in_list(tables)}) AND kind = 'ticker_period'"
                   + (f" AND {only}" if only else ""))
        # A view may date a row before its ticker's first source day (a weekly row on its week's
        # Monday): a recorded piece up to CHUNK_EARLY_DAYS before the ticker's first source piece
        # is expected too, so it is not deleted as an orphan.
        return (
            "SELECT DISTINCT ticker, period_start, period_end FROM ("
            f"SELECT ticker, period_start, period_end {sources} "
            "UNION ALL SELECT r.ticker, r.period_start, r.period_end "
            f"FROM ({rec}) AS r INNER JOIN (SELECT ticker, min(period_start) AS lo, max(period_end) AS hi "
            f"{sources} GROUP BY ticker) AS s ON s.ticker = r.ticker "
            f"WHERE r.period_end >= s.lo - {CHUNK_EARLY_DAYS} AND r.period_start <= s.hi)"
        )
    tables = sorted({i.source for i in inputs if i.mode == "date" and not i.input_only})
    if not tables:
        return rec
    dates = f"FROM build_state FINAL WHERE `table` IN ({_in_list(tables)}) AND kind = 'date'"
    return (
        f"SELECT DISTINCT ticker, period_start, period_end FROM ("
        f"SELECT '' AS ticker, period_start, period_end {dates} "
        f"UNION ALL {rec} AND period_start BETWEEN (SELECT min(period_start) {dates}) "
        f"AND (SELECT max(period_end) {dates}))"
    )


def _window(node: Node) -> Tuple[str, str]:
    """A piece's input window (ADR 0068 rule 4) as two ``Date32`` expressions over its period."""
    lb = node.lineage.lookback
    if lb.unbounded:
        lo = WINDOW_MIN
    else:
        days = lb.count if lb.unit == "days" else sessions_to_days(lb.count)
        lo = f"toDate32(period_start) - {days}"
    la = node.lineage.lookahead_sessions
    hi = WINDOW_MAX if la is None else f"toDate32(period_end) + {sessions_to_days(la)}"
    return lo, hi


def _hashes(source: SourceInput, where: str = "") -> str:
    """One row per piece of a source: its key and the hash a reader's input fingerprint sums."""
    return (
        "SELECT ticker AS s_ticker, period_start AS s_start, period_end AS s_end, "
        "cityHash64(ticker, period_start, period_end, "
        f"if(mapContains(fp_cols, {source.set_key}), fp_cols[{source.set_key}], fp)) AS h "
        f"{_state(source.source, source.kind, where)}"
    )


def _totals(name: str, rows: str, key: str, by_ticker: bool) -> str:
    """A CTE of running totals of ``rows``' hashes in ``key`` order (``s_start`` or ``s_end``).

    Columns are ``<name>_t`` (the ticker, or 1 when the rows are one series), ``<name>_k`` (the
    key as ``Date32``) and ``<name>_v`` (the sum of the hashes up to that key, modulo 2^64).
    """
    series = "s_ticker" if by_ticker else "toUInt8(1)"
    over = "PARTITION BY s_ticker " if by_ticker else ""
    group = "s_ticker, " if by_ticker else ""
    return (f"{name} AS (SELECT {series} AS {name}_t, toDate32({key}) AS {name}_k, "
            f"sum(sum(h)) OVER ({over}ORDER BY {key}) AS {name}_v FROM {rows} GROUP BY {group}{key})")


def _lookup(name: str, series: str, op: str, bound: str) -> str:
    """Join each piece to the last total of ``name`` whose key is ``op`` the piece's ``bound``."""
    return f"ASOF LEFT JOIN {name} ON {name}.{name}_t = e.{series} AND {name}.{name}_k {op} e.{bound}"


def staleness_sql(
    node: Node,
    inputs: Sequence[SourceInput],
    *,
    restrict: Optional[str] = None,
    pieces: Optional[str] = None,
    all_rows: bool = False,
    orphans: bool = True,
    part: Optional[Tuple[int, int]] = None,
    tickers: Optional[str] = None,
) -> str:
    """The query that finds a node's stale pieces from ``build_state`` alone (rule 5).

    Rows are ``(ticker, period_start, period_end, cause, input_fp)``; ``cause`` is ``new``,
    ``code``, ``input:<source>``, ``orphan``, or ``''`` for a current piece (only with
    ``all_rows``). ``restrict`` narrows the expected pieces (a chunk or a manual range) and
    ``pieces``, a subquery of ``(ticker, period_start, period_end)``, replaces them; with either,
    no orphans are reported.

    An input fingerprint is the sum, modulo 2^64, of the hashes of the source pieces that
    overlap the piece's window. It is computed from running totals (ADR 0141 rule 1): the total
    over the pieces that start on or before the window's end, less the total over the pieces
    that end before its start. A piece starts no later than it ends, so the second set is inside
    the first and the difference is the pieces that overlap. Each piece finds its two totals
    with an ``ASOF`` join, so the query reads pieces plus source pieces.

    ``part``, ``(parts, part)``, checks one slice of a per-ticker node's tickers (rule 3), and
    ``tickers``, a subquery, only those tickers (a scoped chunk, rule 4). Both narrow the
    expected pieces, the recorded state and each per-ticker source's state where ``build_state``
    is read; a benchmark's pieces are read apart, so every slice has them.
    """
    lo, hi = _window(node)
    bounded = not node.lineage.lookback.unbounded
    only = ticker_condition(node, part, tickers)
    base = pieces if pieces is not None else expected_sql(node, inputs, only)
    where = " AND ".join(f"({c})" for c in (restrict, only) if c)
    where = f" WHERE {where}" if where else ""
    ctes = [
        f"e AS (SELECT ticker, period_start, period_end, {lo} AS lo, {hi} AS hi, toUInt8(1) AS one "
        f"FROM ({base}){where})",
        "rec AS (SELECT ticker AS r_ticker, period_start AS r_start, period_end AS r_end, "
        f"toUInt8(1) AS found, code_fp AS rcode, input_fp AS rin {_state(node.target, node.kind, only)})",
    ]
    joins: List[str] = []
    values: List[str] = []
    benchmarks = list(dict.fromkeys(node.lineage.benchmarks))

    def difference(upper: str, lower: Optional[str]) -> str:
        return f"toUInt64({upper}_v - {lower}_v)" if lower else f"{upper}_v"

    for index, source in enumerate(inputs):
        if source.mode == "none":
            values.append("toUInt64(0)")
            continue
        if source.mode == "all":
            # Read whole: every piece, whatever the window (rule 2).
            values.append(f"(SELECT sum(h) FROM ({_hashes(source)}))")
            continue
        if source.mode == "self":
            # The stored piece with the latest start before the piece's start, same ticker; 0 when
            # there is none (a ticker's first piece). Pieces of a ticker do not overlap.
            name = f"p{index}"
            ctes.append(f"{name} AS (SELECT s_ticker AS {name}_t, s_start AS {name}_k, h AS {name}_v "
                        f"FROM ({_hashes(source, only)}))")
            joins.append(f"ASOF LEFT JOIN {name} ON {name}.{name}_t = e.ticker AND {name}.{name}_k < e.period_start")
            values.append(f"{name}_v")
            continue
        if source.mode == "date":
            # One series of date pieces: those dated inside the window.
            ctes.append(f"s{index} AS ({_hashes(source)})")
            ctes.append(_totals(f"a{index}", f"s{index}", "s_start", False))
            joins.append(_lookup(f"a{index}", "one", "<=", "hi"))
            if bounded:
                ctes.append(_totals(f"b{index}", f"s{index}", "s_start", False))
                joins.append(_lookup(f"b{index}", "one", "<", "lo"))
            values.append(difference(f"a{index}", f"b{index}" if bounded else None))
            continue
        # The piece's own ticker, and each benchmark's pieces on every other ticker's pieces.
        ctes.append(f"s{index} AS ({_hashes(source, only)})")
        if source.kind == "ticker_period":
            ctes.append(_totals(f"a{index}", f"s{index}", "s_start", True))
            joins.append(_lookup(f"a{index}", "ticker", "<=", "hi"))
            if bounded:
                ctes.append(_totals(f"b{index}", f"s{index}", "s_end", True))
                joins.append(_lookup(f"b{index}", "ticker", "<", "lo"))
            value = difference(f"a{index}", f"b{index}" if bounded else None)
        else:
            # One piece per ticker and no period (``tickers``): joined on the ticker, no window.
            name = f"t{index}"
            ctes.append(f"{name} AS (SELECT s_ticker AS {name}_t, sum(h) AS {name}_v FROM s{index} GROUP BY s_ticker)")
            joins.append(f"LEFT JOIN {name} ON {name}.{name}_t = e.ticker")
            value = f"{name}_v"
        for number, benchmark in enumerate(benchmarks):
            # Read by its own key, not from the slice: ``m`` names keep clear of the ``b`` totals.
            rows = f"m{index}_{number}"
            ctes.append(f"{rows} AS ({_hashes(source, f'ticker = {quote_string(benchmark)}')})")
            if source.kind == "ticker_period":
                ctes.append(_totals(f"ma{index}_{number}", rows, "s_start", False))
                joins.append(_lookup(f"ma{index}_{number}", "one", "<=", "hi"))
                if bounded:
                    ctes.append(_totals(f"mb{index}_{number}", rows, "s_end", False))
                    joins.append(_lookup(f"mb{index}_{number}", "one", "<", "lo"))
                added = difference(f"ma{index}_{number}", f"mb{index}_{number}" if bounded else None)
            else:
                added = f"(SELECT sum(h) FROM {rows})"
            value += f" + if(e.ticker = {quote_string(benchmark)}, toUInt64(0), {added})"
        values.append(value)
    names = [i.source for i in inputs]
    if names:
        input_map = "CAST(map(" + ", ".join(
            f"{quote_string(n)}, {v}" for n, v in zip(names, values)
        ) + "), 'Map(String, UInt64)')"
        name_array = f"[{_in_list(sorted(names))}]"
    else:
        input_map = "CAST(map(), 'Map(String, UInt64)')"
        name_array = "CAST([], 'Array(String)')"
    # A piece recorded before an input-only source existed has no entry for it: that reads as 0,
    # the value of a piece with none of its pieces in reach, so only pieces that have some differ.
    optional = [i.source for i in inputs if i.input_only]
    absent = "NOT mapContains(rin, x)" + (f" AND x NOT IN ({_in_list(sorted(optional))})" if optional else "")
    first_diff = f"arrayFirst(x -> ({absent}) OR rin[x] != inputs[x], {name_array})"
    body = (
        f"SELECT ticker, period_start, period_end, cause, inputs FROM ("
        f"SELECT e.ticker AS ticker, e.period_start AS period_start, e.period_end AS period_end, "
        f"{input_map} AS inputs, {first_diff} AS first_diff, "
        f"multiIf(found = 0, 'new', rcode != {node.code_fp}, 'code', first_diff != '', "
        f"concat('input:', first_diff), '') AS cause FROM e {' '.join(joins)} "
        f"LEFT JOIN rec ON rec.r_ticker = e.ticker AND rec.r_start = e.period_start "
        f"AND rec.r_end = e.period_end)"
        + ("" if all_rows else " WHERE cause != ''")
    )
    if orphans and restrict is None and pieces is None:
        body += (
            " UNION ALL SELECT r_ticker AS ticker, r_start AS period_start, r_end AS period_end, "
            "'orphan' AS cause, CAST(map(), 'Map(String, UInt64)') AS inputs FROM rec "
            "WHERE (r_ticker, r_start, r_end) NOT IN (SELECT ticker, period_start, period_end FROM e)"
        )
    return "WITH " + ", ".join(ctes) + " " + body


def staleness_sql_by_join(
    node: Node,
    inputs: Sequence[SourceInput],
    *,
    restrict: Optional[str] = None,
    pieces: Optional[str] = None,
    all_rows: bool = False,
    orphans: bool = True,
) -> str:
    """The stale-piece query as it was before ADR 0141, kept only to test agreement.

    It joins each piece to every source piece of its ticker and then keeps those in the window,
    so it reads pieces times source pieces. The populate does not call it. ADR 0141 rule 6
    deletes it once :func:`staleness_sql` agrees with it on every piece of staging.

    Rows are ``(ticker, period_start, period_end, cause, input_fp)``; ``cause`` is ``new``,
    ``code``, ``input:<source>``, ``orphan``, or ``''`` for a current piece (only with
    ``all_rows``). ``restrict`` narrows the expected pieces (a chunk or a manual range) and
    ``pieces``, a subquery of ``(ticker, period_start, period_end)``, replaces them; with either,
    no orphans are reported.
    """
    lineage = node.lineage
    lb = lineage.lookback
    if lb.unbounded:
        lo = WINDOW_MIN
    else:
        days = lb.count if lb.unit == "days" else sessions_to_days(lb.count)
        lo = f"toDate32(period_start) - {days}"
    la = lineage.lookahead_sessions
    hi = WINDOW_MAX if la is None else f"toDate32(period_end) + {sessions_to_days(la)}"
    base = pieces if pieces is not None else expected_sql(node, inputs)
    where = f" WHERE {restrict}" if restrict else ""
    ctes = [f"e AS (SELECT ticker, period_start, period_end, {lo} AS lo, {hi} AS hi FROM ({base}){where})"]
    ctes.append(
        "rec AS (SELECT ticker, period_start, period_end, toUInt8(1) AS found, code_fp AS rcode, "
        f"input_fp AS rin {_state(node.target, node.kind)})"
    )
    joins: List[str] = []
    values: List[str] = []
    benchmarks = "".join(f", {quote_string(b)}" for b in lineage.benchmarks)
    for index, source in enumerate(inputs):
        name = f"s{index}"
        if source.mode == "none":
            values.append("toUInt64(0)")
            continue
        ctes.append(
            f"{name} AS (SELECT ticker AS s_ticker, period_start AS s_start, period_end AS s_end, "
            f"cityHash64(ticker, period_start, period_end, "
            f"if(mapContains(fp_cols, {source.set_key}), fp_cols[{source.set_key}], fp)) AS h "
            f"{_state(source.source, source.kind)})"
        )
        if source.mode == "all":
            values.append(f"(SELECT sum(h) FROM {name})")
            continue
        if source.mode == "self":
            # The stored piece with the latest start before the piece's start, same ticker; 0 when
            # there is none (a ticker's first piece). Pieces of a ticker do not overlap.
            ctes.append(
                f"i{index} AS (SELECT x.ticker AS ticker, x.period_start AS period_start, "
                f"x.period_end AS period_end, p.h AS v{index} FROM e AS x "
                f"ASOF LEFT JOIN {name} AS p ON p.s_ticker = x.ticker AND x.period_start > p.s_start)"
            )
            joins.append(f"LEFT JOIN i{index} USING (ticker, period_start, period_end)")
            values.append(f"v{index}")
            continue
        if source.mode == "ticker":
            window = " WHERE s_end >= lo AND s_start <= hi" if source.kind == "ticker_period" else ""
            ctes.append(
                f"i{index} AS (SELECT ticker, period_start, period_end, sum(h) AS v{index} FROM "
                f"(SELECT ticker, period_start, period_end, lo, hi, "
                f"arrayJoin(arrayDistinct([ticker{benchmarks}])) AS s_ticker FROM e) AS x "
                f"INNER JOIN {name} USING (s_ticker){window} GROUP BY ticker, period_start, period_end)"
            )
        else:  # date pieces in the window; many pieces share a window
            ctes.append(
                f"i{index} AS (SELECT ticker, period_start, period_end, w.v AS v{index} FROM e "
                f"INNER JOIN (SELECT lo, hi, sum(h) AS v FROM (SELECT DISTINCT lo, hi FROM e) AS ew "
                f"CROSS JOIN {name} WHERE s_start >= lo AND s_start <= hi GROUP BY lo, hi) AS w USING (lo, hi))"
            )
        joins.append(f"LEFT JOIN i{index} USING (ticker, period_start, period_end)")
        values.append(f"v{index}")
    names = [i.source for i in inputs]
    if names:
        input_map = "CAST(map(" + ", ".join(
            f"{quote_string(n)}, {v}" for n, v in zip(names, values)
        ) + "), 'Map(String, UInt64)')"
        name_array = f"[{_in_list(sorted(names))}]"
    else:
        input_map = "CAST(map(), 'Map(String, UInt64)')"
        name_array = "CAST([], 'Array(String)')"
    # A piece recorded before an input-only source existed has no entry for it: that reads as 0,
    # the value of a piece with none of its pieces in reach, so only pieces that have some differ.
    optional = [i.source for i in inputs if i.input_only]
    absent = "NOT mapContains(rin, x)" + (f" AND x NOT IN ({_in_list(sorted(optional))})" if optional else "")
    first_diff = f"arrayFirst(x -> ({absent}) OR rin[x] != inputs[x], {name_array})"
    body = (
        f"SELECT ticker, period_start, period_end, cause, inputs FROM ("
        f"SELECT ticker, period_start, period_end, {input_map} AS inputs, {first_diff} AS first_diff, "
        f"multiIf(found = 0, 'new', rcode != {node.code_fp}, 'code', first_diff != '', "
        f"concat('input:', first_diff), '') AS cause FROM e {' '.join(joins)} "
        f"LEFT JOIN rec USING (ticker, period_start, period_end))"
        + ("" if all_rows else " WHERE cause != ''")
    )
    if orphans and restrict is None and pieces is None:
        body += (
            " UNION ALL SELECT ticker, period_start, period_end, 'orphan' AS cause, "
            "CAST(map(), 'Map(String, UInt64)') AS inputs FROM rec "
            "WHERE (ticker, period_start, period_end) NOT IN (SELECT ticker, period_start, period_end FROM e)"
        )
    return "WITH " + ", ".join(ctes) + " " + body


def manual_pieces_sql(node: Node, inputs: Sequence[SourceInput], restrict: str) -> str:
    """The pieces a manual run or a rebuild builds: the node's expected pieces under ``restrict``.

    Rows are ``(ticker, period_start, period_end, cause)``. Such a run builds every piece
    whatever its state, so it has no use for :func:`staleness_sql`, which joins each piece to
    all its sources' pieces: on a whole per-ticker table that join read 100 million rows and
    failed on memory, for a result nothing read.
    """
    return (f"SELECT ticker, period_start, period_end, 'manual' AS cause "
            f"FROM ({expected_sql(node, inputs)}) WHERE {restrict}")


def slice_parts(client, node: Node, inputs: Sequence[SourceInput], settings=None,
                tickers: Optional[str] = None) -> int:
    """How many slices a node's check runs in: its pieces over SLICE_PIECES, rounded up (ADR 0141 rule 3).

    ClickHouse counts the pieces. A date-grain or whole-table node is not sliced.
    """
    if not node.per_ticker:
        return 1
    expected = expected_sql(node, inputs, ticker_condition(node, tickers=tickers))
    count = client.query(
        f"SELECT toUInt64(ceil(count() / {SLICE_PIECES})) FROM ({expected})", settings=dict(settings or {}),
    ).result_rows[0][0]
    return max(1, int(count))


def is_query_memory_limit(error: BaseException) -> bool:
    """Whether ``error`` is ClickHouse stopping a query at its own ``max_memory_usage``.

    False for the server's limit and for the overcommit tracker's choice, which stop whichever
    query asks last and say nothing about this query's size. A text this does not know reads as
    the server's limit, so the slice waits and is not cut.
    """
    return bool(QUERY_MEMORY_LIMIT.search(str(error)))


def in_parts(name: str, attempt: Callable[[int], T], parts: int = 1, *,
             on_retry: Callable[[], None] = lambda: None) -> Tuple[T, int]:
    """``attempt(parts)``, and the parts it needed. ``name`` says in the log what is attempted.

    Over the query memory limit all of it is attempted again with its tickers in twice as many
    parts; when the server is short of memory, after a wait."""
    waits = list(RETRY_DELAYS)
    while True:
        try:
            return attempt(parts), parts
        except Exception as error:  # noqa: BLE001 - re-raised unless memory was short
            if is_query_memory_limit(error) and parts < MAX_TICKER_PARTS:
                parts *= 2
                say(f"  {name} passed the memory limit; running it again in {parts} parts")
            elif is_memory_error(error) and not is_query_memory_limit(error) and waits:
                wait = waits.pop(0)
                say(f"  the server is short of memory; trying {name} again in {wait} s ({first_line(error)})")
                time.sleep(wait)
            else:
                raise
            on_retry()


def each_slice(client, node: Node, inputs: Sequence[SourceInput], run: Callable[[Any, Optional[Tuple[int, int]]], Any],
               settings=None, *, tickers: Optional[str] = None, parts: Optional[int] = None) -> List[Any]:
    """Call ``run(client, part)`` once for each slice of a node's check; the results, in order.

    ``part`` is what :func:`staleness_sql` takes: ``(parts, part)``, or None for a node that is
    not per ticker, which is checked whole. ``parts`` defaults to :func:`slice_parts`.

    A slice that passes its own memory limit is cut in two and both halves run (rule 3): the
    tickers of slice ``(n, p)`` are those of ``(2n, p)`` and ``(2n, p + n)``. So ``run`` must be
    safe to run again for tickers it already saw: a read, or an insert that replaces. Waiting
    does not make a query smaller, so such a slice is cut at once, without the client's waits,
    and each cut is counted as a retry. A slice cut SLICE_SPLITS times is not cut again: its
    failure stands.

    Any other memory failure is the server's limit, reached because of other queries
    (:func:`is_query_memory_limit` tells them apart by ClickHouse's words). The slice is not
    cut: it runs again through the client's own waits, and is cut afterwards only if it then
    passes its own limit.
    """
    if not node.per_ticker:
        return [run(client, None)]
    if parts is None:
        parts = slice_parts(client, node, inputs, settings, tickers)
    todo = [(parts, part, 0) for part in reversed(range(parts))]
    results = []
    while todo:
        count, part, splits = todo.pop()
        try:
            try:
                results.append(run(getattr(client, "inner", client), (count, part)))
            except Exception as error:  # noqa: BLE001 - re-raised unless the server is short of memory
                if is_query_memory_limit(error) or not is_memory_error(error) or not hasattr(client, "inner"):
                    raise
                logger.warning("%s: slice %s of %s of the stale-piece check failed on the server's memory "
                               "limit; running it again with the waits", node.target, part, count)
                results.append(run(client, (count, part)))
        except Exception as error:  # noqa: BLE001 - re-raised unless the query passed its own limit
            if splits >= SLICE_SPLITS or not is_query_memory_limit(error):
                raise
            logger.warning("%s: slice %s of %s of the stale-piece check passed its memory limit; "
                           "cutting it in two", node.target, part, count)
            getattr(client, "on_retry", lambda: None)()
            todo += [(count * 2, part + count, splits + 1), (count * 2, part, splits + 1)]
    return results


def query_staleness(client, node: Node, inputs: Sequence[SourceInput], settings=None, *,
                    parts: Optional[int] = None, **options) -> List[tuple]:
    """The rows of :func:`staleness_sql`, read slice by slice for a per-ticker node (rule 3)."""
    merged = {**dict(settings or {}), **QUERY_SETTINGS}

    def run(client, part):
        return client.query(staleness_sql(node, inputs, part=part, **options), settings=merged).result_rows

    slices = each_slice(client, node, inputs, run, settings, tickers=options.get("tickers"), parts=parts)
    return [row for rows in slices for row in rows]


def stale_counts(client, node: Node, inputs: Sequence[SourceInput], settings=None) -> Dict[str, int]:
    """Stale pieces by cause, counted in ClickHouse, slice by slice for a per-ticker node."""
    merged = {**dict(settings or {}), **QUERY_SETTINGS}

    def run(client, part):
        sql = f"SELECT cause, count() FROM ({staleness_sql(node, inputs, part=part)}) GROUP BY cause"
        return client.query(sql, settings=merged).result_rows

    counts: Dict[str, int] = {}
    for rows in each_slice(client, node, inputs, run, settings):
        for cause, n in rows:
            counts[cause] = counts.get(cause, 0) + n
    return counts


def rewrite_inputs_sql(node: Node, inputs: Sequence[SourceInput], part: Optional[Tuple[int, int]] = None) -> str:
    """Write again the state rows of one slice whose recorded inputs are not what the check reads now."""
    sql = staleness_sql(node, inputs, all_rows=True, orphans=False, part=part)
    return (
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, "
        "code_fp, input_fp, build_id) "
        f"SELECT {quote_string(node.target)}, {quote_string(node.kind)}, q.ticker, q.period_start, "
        "q.period_end, r.fp, r.fp_cols, r.code_fp, q.inputs, r.build_id "
        f"FROM ({sql}) AS q INNER JOIN (SELECT ticker, period_start, period_end, fp, fp_cols, code_fp, "
        f"input_fp, build_id {_state(node.target, node.kind, ticker_condition(node, part))}) AS r "
        "USING (ticker, period_start, period_end) WHERE r.input_fp != q.inputs"
    )


def recent_start(client, nodes: Sequence[Node], log: Callable[[str], None], settings=None) -> date:
    """The date a ``--recent`` run starts from: the first session some table has not completed.

    Only the latest :data:`RECENT_SESSIONS` sessions of ``sep`` are looked at. A date-grain table
    has completed a session it has a state row for; any other table, the sessions up to its latest
    row. A table that has not completed even the oldest of them is far behind (or empty): it is
    named in the log and does not set the start, so it cannot widen the run to its whole history.
    The start is moved back to its week's Monday, where a weekly table dates its row.

    A per-ticker table is judged by its latest row of any ticker, so a session that only some
    tickers lack does not move the start. Their piece is stale: this run rebuilds it when it
    reaches the start, and otherwise (the session is in a month before the start's) it waits for
    the history run. Comparing each ticker's rows with its ``sep`` bars would be cheap, but it
    cannot tell a missing row from one the view rightly leaves out (a ticker the gate excludes,
    a week dated on its Monday or not yet closed, a row written on a condition), and no
    transform declares which bars it writes rows for.
    """
    sessions = ("(SELECT DISTINCT date FROM sep WHERE date > (SELECT max(date) FROM sep) - 60 "
                f"ORDER BY date DESC LIMIT {RECENT_SESSIONS})")
    merged = {**dict(settings or {}), **QUERY_SETTINGS}

    def ask(sql: str) -> tuple:
        return client.query(sql, settings=merged).result_rows[0]

    oldest, latest, count = ask(f"SELECT min(date), max(date), count() FROM {sessions}")
    if not count:
        raise RuntimeError("sep has no rows, so there are no recent dates to populate: load the prices first")
    first_missing: Dict[str, date] = {}
    for node in nodes:
        if not node.date_column:
            continue  # a table without dates is one piece, rebuilt whenever it is stale
        if node.kind == "date":
            missing = f"date NOT IN (SELECT period_start {_state(node.target, 'date')})"
        else:
            missing = (f"date > (SELECT max(toDate({quote_identifier(node.date_column)})) "
                       f"FROM {quote_identifier(node.target)})")
        first = ask(f"SELECT minOrNull(date) FROM {sessions} WHERE {missing}")[0]
        if first is not None:
            first_missing[node.target] = first
    behind = sorted(target for target, first in first_missing.items() if first == oldest)
    if behind:
        log(f"🧭 No complete session since {oldest} or earlier in: {', '.join(behind)}. "
            "This run builds only their recent pieces; the older ones wait for the history run.")
    start = min((first for first in first_missing.values() if first != oldest),
                default=oldest if behind else latest)
    return start - timedelta(days=start.weekday())


def summarise(counts: Mapping[str, int]) -> str:
    """``12 stale: new 10, input 2 (sep 2)`` for the plan and the run log."""
    groups: Dict[str, int] = defaultdict(int)
    by_source: Dict[str, int] = defaultdict(int)
    for cause, n in counts.items():
        if cause.startswith("input:"):
            groups["input"] += n
            by_source[cause[6:]] += n
        else:
            groups[cause] += n
    total = sum(counts.values())
    if not total:
        return "current"
    parts = []
    for name in ("new", "code", "input", "orphan", "manual"):
        if groups.get(name):
            text = f"{name} {groups[name]:,}"
            if name == "input":
                text += " (" + ", ".join(f"{s} {n:,}" for s, n in sorted(by_source.items())) + ")"
            parts.append(text)
    return f"{total:,} stale: " + ", ".join(parts)


# --- chunks ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Work:
    """One chunk's rows in ``lineage_work`` (ADR 0127): its tickers are read from there."""

    build: str
    target: str
    round: int
    no: int

    def where(self) -> str:
        return (f"build_id = {quote_string(self.build)} AND target = {quote_string(self.target)} "
                f"AND round = {int(self.round)} AND chunk_no = {int(self.no)}")

    def tickers(self) -> str:
        """A subquery of the chunk's tickers. Mutations read the table: they don't resolve a
        parameterized view."""
        return f"SELECT ticker FROM lineage_work WHERE {self.where()}"

    def params(self) -> Dict[str, Any]:
        """The view parameters that select the chunk through ``lineage_chunk``."""
        return {"work_build": self.build, "work_target": self.target, "work_round": int(self.round),
                "work_chunk": int(self.no), "work_parts": 1, "work_part": 0}


@dataclass(frozen=True)
class Chunk:
    start: date
    end: date
    #: The chunk's rows in ``lineage_work``.
    work: Optional[Work] = None
    #: The view runs only the chunk's tickers (a scoped per-ticker view); else every ticker.
    scoped: bool = False


def split_range(start: date, end: date, days: Optional[int], *, per_ticker: bool, today: date) -> List[Tuple[date, date]]:
    """``[start, end]`` cut into ranges of about ``days``; per-ticker ranges end on a piece's end."""
    if not days:
        return [(start, end)]
    ranges = []
    cursor = start
    while cursor <= end:
        stop = min(cursor + timedelta(days=days - 1), end)
        if per_ticker:
            stop = min(fpm.piece_period(stop, today)[1], end)
        ranges.append((cursor, stop))
        cursor = stop + timedelta(days=1)
    return ranges


def merge_ranges(ranges: Iterable[Tuple[date, date]], gap_days: int = 0) -> List[Tuple[date, date]]:
    merged: List[List[date]] = []
    for start, end in sorted(ranges):
        if merged and (start - merged[-1][1]).days <= gap_days + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(a, b) for a, b in merged]


def chunk_restrict(chunk: Chunk) -> str:
    """The chunk's pieces among a node's expected pieces."""
    where = f"period_start >= {date_literal(chunk.start)} AND period_end <= {date_literal(chunk.end)}"
    if chunk.scoped and chunk.work is not None:
        where += f" AND ticker IN ({chunk.work.tickers()})"
    return where


def where_on_key(node: Node) -> bool:
    """Whether the driver's row conditions on ``node`` name only its key columns.

    The driver narrows a target's rows by its date column and, for a ticker batch, ``ticker``
    (``chunk_rows``, the date-piece refresh, the year merge). Both in the key: ``FINAL`` can
    take them as ``PREWHERE`` (``fingerprint_query``).
    """
    return bool(node.date_column) and node.date_column in node.keys and (
        node.kind != "ticker_period" or "ticker" in node.keys
    )


def chunk_rows(node: Node, chunk: Chunk) -> str:
    """The chunk's rows in the node's target."""
    if node.kind == "table" or not node.date_column:
        return "1"
    where = (
        f"{quote_identifier(node.date_column)} BETWEEN {date_literal(chunk.start)} AND {date_literal(chunk.end)}"
    )
    if chunk.scoped and chunk.work is not None:
        if node.markers and STOCK_KEY in node.keys:
            return rows_of(node.target, node.keys, f"ticker IN ({chunk.work.tickers()})", where)
        where += f" AND toString(`ticker`) IN ({chunk.work.tickers()})"
    return where


# --- planning in SQL (ADR 0127) ----------------------------------------------------------------

WORK_COLUMNS = ("build_id, target, round, chunk_no, ticker, period_start, period_end, cause, "
                "chunk_start, chunk_end")


def work_where(build: str, target: str, round_: int) -> str:
    return (f"build_id = {quote_string(build)} AND target = {quote_string(target)} "
            f"AND round = {int(round_)}")


def split_sql(lo: str, hi: str, days: Optional[int], *, per_ticker: bool, today: date) -> str:
    """:func:`split_range` as a ClickHouse expression: an ``Array(Tuple(Date, Date))``."""
    if not days:
        return f"[({lo}, {hi})]"
    d = int(days)
    stop = f"least(addDays(acc.1, {d - 1}), {hi})"
    if per_ticker:
        cutoff = date_literal(fpm.month_pieces_from(today))
        stop = (f"least(if({stop} >= {cutoff}, toLastDayOfMonth({stop}), "
                f"makeDate(toYear({stop}), 12, 31)), {hi})")
    return (
        f"arrayFold((acc, i) -> if(acc.1 > {hi}, acc, (addDays({stop}, 1), "
        f"arrayPushBack(acc.2, (acc.1, {stop})))), "
        f"range(toUInt32(intDiv(dateDiff('day', {lo}, {hi}), {d}) + 1)), "
        f"({lo}, CAST([], 'Array(Tuple(Date, Date))'))).2"
    )


def survey_sql(source_sql: str, build: str, target: str, round_: int, cause: Optional[str] = None) -> str:
    """Store the rows of a staleness query as one round of unplanned pieces (chunk 0)."""
    cause_sql = quote_string(cause) if cause else "cause"
    return (
        f"INSERT INTO lineage_work ({WORK_COLUMNS}) "
        f"SELECT {quote_string(build)}, {quote_string(target)}, {int(round_)}, 0, ticker, "
        f"period_start, period_end, {cause_sql}, period_start, period_end FROM ({source_sql})"
    )


def plan_work_sql(
    node: Node,
    build: str,
    target: str,
    source_round: int,
    round_: int,
    today: date,
    *,
    chunk_days: Optional[int],
    scoped_days: Optional[int] = None,
    ticker_batch: int = 250,
) -> str:
    """Group a survey round's stale pieces into the chunks the view runs (rule 9), as one
    INSERT into round ``round_``: the chunk grouping of ADR 0068 rule 9, in SQL.

    A scoped per-ticker view runs ticker batches, one batch per stale span, over date chunks of
    ``scoped_days``; an unscoped one runs every ticker over the merged stale spans; a date-grain
    one runs the stale dates, merged across gaps of a week. A view without date parameters
    rewrites its whole target in one chunk.
    """
    head = f"INSERT INTO lineage_work ({WORK_COLUMNS}) "
    ids = f"{quote_string(build)}, {quote_string(target)}, {int(round_)}"
    p = (f"p AS (SELECT ticker, period_start, period_end, cause FROM lineage_work FINAL "
         f"WHERE {work_where(build, target, source_round)} AND cause != 'orphan')")
    if not node.ranged:
        lo, hi = (date_literal(d) for d in WHOLE_RANGE)
        return (head + f"WITH {p} SELECT {ids}, 1, ticker, period_start, period_end, cause, {lo}, {hi} FROM p")
    pick = "arrayFirstIndex(x -> x.1 <= period_start AND period_start <= x.2, rs)"
    if node.per_ticker and node.scoped:
        split = split_sql("lo", "hi", scoped_days or chunk_days, per_ticker=True, today=today)
        return head + (
            f"WITH {p}, "
            "t AS (SELECT ticker, lo, hi, intDiv(row_number() OVER (PARTITION BY lo, hi ORDER BY ticker) - 1, "
            f"{int(ticker_batch)}) AS batch FROM (SELECT ticker, min(period_start) AS lo, "
            "max(period_end) AS hi FROM p GROUP BY ticker)), "
            f"s AS (SELECT lo, hi, {split} AS rs FROM (SELECT DISTINCT lo, hi FROM t)), "
            "a AS (SELECT ticker, period_start, period_end, cause, lo, hi, batch, "
            f"{pick} AS ri, rs[ri] AS rg FROM p INNER JOIN t USING (ticker) INNER JOIN s USING (lo, hi)) "
            f"SELECT {ids}, toUInt32(dense_rank() OVER (ORDER BY lo, hi, ri, batch)), ticker, period_start, "
            "period_end, cause, rg.1, rg.2 FROM a"
        )
    gap = 0 if node.per_ticker else DATE_GAP_DAYS
    split = split_sql("lo", "hi", chunk_days, per_ticker=node.per_ticker, today=today)
    return head + (
        f"WITH {p}, "
        "d AS (SELECT period_start, period_end, max(toNullable(period_end)) OVER (ORDER BY period_start, "
        "period_end ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev "
        "FROM (SELECT DISTINCT period_start, period_end FROM p)), "
        "g AS (SELECT period_start, period_end, sum(fresh) OVER (ORDER BY period_start, period_end "
        "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS grp FROM (SELECT period_start, period_end, "
        f"toUInt32(prev IS NULL OR dateDiff('day', assumeNotNull(prev), period_start) > {gap + 1}) AS fresh FROM d)), "
        f"r AS (SELECT grp, {split} AS rs FROM (SELECT grp, min(period_start) AS lo, max(period_end) AS hi "
        "FROM g GROUP BY grp)), "
        f"a AS (SELECT ticker, period_start, period_end, cause, grp, {pick} AS ri, rs[ri] AS rg "
        "FROM p INNER JOIN g USING (period_start, period_end) INNER JOIN r USING (grp)) "
        f"SELECT {ids}, toUInt32(dense_rank() OVER (ORDER BY grp, ri)), ticker, period_start, period_end, "
        "cause, rg.1, rg.2 FROM a"
    )


#: A record pass splits each year's pieces of a scoped per-ticker view into this many ticker groups.
RECORD_TICKER_GROUPS = 4


def plan_record_sql(node: Node, build: str, target: str, source_round: int, round_: int) -> str:
    """Group the pieces of a record pass (``Driver(record_only=True)``) into chunks, as one INSERT
    into round ``round_``.

    The pass writes no rows: it reads stored fingerprints and writes state. A chunk is a year of
    pieces, and for a scoped per-ticker view a quarter of the year's tickers by hash, from the
    first piece's start to the last piece's end. A populate's plan groups the tickers by their
    own stale spans, which on a full table is thousands of chunks (#1309). A view without date
    parameters is planned by :func:`plan_work_sql`, in one chunk.
    """
    head = f"INSERT INTO lineage_work ({WORK_COLUMNS}) "
    ids = f"{quote_string(build)}, {quote_string(target)}, {int(round_)}"
    group = (f"cityHash64(ticker) % {RECORD_TICKER_GROUPS}" if node.per_ticker and node.scoped
             else "toUInt64(0)")
    return head + (
        f"WITH p AS (SELECT ticker, period_start, period_end, cause, toYear(period_start) AS y, {group} AS g "
        f"FROM lineage_work FINAL WHERE {work_where(build, target, source_round)} AND cause != 'orphan') "
        f"SELECT {ids}, toUInt32(dense_rank() OVER (ORDER BY y, g)), ticker, period_start, period_end, cause, "
        "min(period_start) OVER (PARTITION BY y, g), max(period_end) OVER (PARTITION BY y, g) FROM p"
    )


def work_chunks(client, node: Node, build: str, target: str, round_: int, settings=None) -> List[Tuple[Chunk, int]]:
    """The chunks of a planned round, each with its piece count, in run order."""
    rows = client.query(
        "SELECT chunk_no, min(chunk_start), max(chunk_end), count() FROM lineage_work FINAL "
        f"WHERE {work_where(build, target, round_)} AND chunk_no > 0 GROUP BY chunk_no ORDER BY chunk_no",
        settings=dict(settings or {}),
    ).result_rows
    return [
        (Chunk(start, end, Work(build, target, round_, no), node.scoped), count)
        for no, start, end, count in rows
    ]


def work_counts(client, build: str, target: str, round_: int) -> Dict[str, int]:
    rows = client.query(
        f"SELECT cause, count() FROM lineage_work FINAL WHERE {work_where(build, target, round_)} "
        "GROUP BY cause"
    ).result_rows
    return {cause: n for cause, n in rows}


def next_round(client, build: str, target: str) -> int:
    return int(client.query(
        f"SELECT max(round) FROM lineage_work WHERE build_id = {quote_string(build)} "
        f"AND target = {quote_string(target)}"
    ).result_rows[0][0]) + 1


def mark_done(client, where: str) -> None:
    """Re-insert the work rows of ``where``, a finished chunk's or deleted orphans', with ``done_at``:
    the populate never deletes them (rule 1)."""
    client.command(
        f"INSERT INTO lineage_work ({WORK_COLUMNS}, planned_at, done_at) "
        f"SELECT {WORK_COLUMNS}, planned_at, now64(3) FROM lineage_work WHERE {where}"
    )


def done_count(client, builds: Sequence[int]) -> int:
    """How many pieces the runs ``builds`` rebuilt or deleted, whether or not each run ended."""
    if not builds:
        return 0
    ids = ", ".join(quote_string(build_id_text(build)) for build in builds)
    return int(client.query(
        f"SELECT count() FROM lineage_work FINAL WHERE build_id IN ({ids}) AND done_at > toDateTime64(0, 3, 'UTC')"
    ).result_rows[0][0])


# --- writing state ---------------------------------------------------------------------------

STATE_COLUMNS = ["table", "kind", "ticker", "period_start", "period_end", "fp", "fp_cols",
                 "code_fp", "input_fp", "build_id"]


def empty_fingerprint(client) -> int:
    """``fp`` of a piece with no rows: the hash of an empty array of row hashes."""
    return client.query("SELECT cityHash64(CAST([], 'Array(UInt64)'))").result_rows[0][0]


def drop_unscheduled_state(client, keep: Iterable[str], log: Callable[[str], None]) -> List[str]:
    """Delete the state rows of tables not in ``keep``: the scheduled targets, their sources and the
    tables on hold, whose rows and state stay as they are.

    The ticker gate's shell days and IDs by date are kept: no transform declares them by these
    names (ADR 0135 rule 11).
    """
    keep = set(keep) | {ticker_gate.GATE_VIEW, fpm.ADMITTED_IDS}
    stored = [row[0] for row in client.query("SELECT DISTINCT `table` FROM build_state").result_rows]
    gone = sorted(t for t in stored if t not in keep)
    if gone:
        client.command(f"DELETE FROM build_state WHERE `table` IN ({_in_list(gone)})")
        log(f"🧹 Lineage: deleted the build_state rows of {len(gone)} table(s) no longer in the schedule: "
            f"{', '.join(gone)}")
    return gone


class RunHeld(RuntimeError):
    """Raised by the ``admit`` callback of :meth:`Driver.run` to stop the run before more work.

    The transform it stops is held, not failed: what the run rebuilt is complete, with its state,
    and the rest stays stale for the next run.
    """


class PopulateLockHeld(RuntimeError):
    """Another populate holds the lock: this run skips, which is not a data failure."""

    def __init__(self, path: Path, since: Optional[float]) -> None:
        super().__init__(f"another populate holds the lock {path}")
        self.path = path
        #: When the holder started (epoch seconds), or None when its lock file does not say.
        self.since = since


def _lock_start(text: str) -> Optional[float]:
    try:
        return float(text.strip())
    except ValueError:
        return None


@contextmanager
def populate_lock(path: Path) -> Iterator[None]:
    """One populate writes at a time (rule 7). Fails at once when another run holds the lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            handle.seek(0)
            raise PopulateLockHeld(path, _lock_start(handle.read())) from error
        handle.seek(0)
        handle.truncate()
        handle.write(f"{time.time():.0f}\n")
        handle.flush()
        yield
    finally:
        handle.close()


# --- the driver ------------------------------------------------------------------------------


@dataclass
class NodeResult:
    target: str
    counts: Dict[str, int]
    chunks: int = 0
    pieces: int = 0
    #: Orphan pieces deleted.
    orphans: int = 0
    seconds: float = 0.0
    #: Statements run again after a memory failure, in the driver's own statements.
    retries: int = 0
    #: The transform stopped on an error before it finished.
    failed: bool = False


class Driver:
    """Rebuilds stale pieces, transform by transform, in schedule order (rule 9).

    ``populator`` is a :class:`sigmarail.populate.DataPopulator`: the driver uses its client,
    settings, ``build_id`` and chunk runner (memory splits, server restarts). Tests set
    ``populator._lineage_hook(step, node, chunk)`` to stop at a write step.
    """

    #: Off unless ``__init__`` turns it on, so a driver built without it still writes rows.
    record_only: bool = False
    #: Slices of each transform's check, counted once a run for its unscoped chunks.
    _parts: Optional[Dict[str, int]] = None
    #: ``run``'s ``admit`` callback, while it has one.
    _admit: Optional[Callable[[str, int, int], None]] = None

    def __init__(self, populator, specs, all_specs, effective: date, today: date, *, bodies=None, log=None,
                 record_only: bool = False):
        self.pop = populator
        #: Record the state of rows already built under this run's build_id, without writing rows:
        #: ``--rebuild`` built them in a new table and swapped it in (#1309). Its chunks are years
        #: (:func:`plan_record_sql`).
        self.record_only = record_only
        # The driver's own statements (key deletes, state rows, fingerprint reads) wait out a
        # memory failure and run again; the view inserts keep the populator's chunk recovery.
        if not hasattr(populator, "retries"):
            populator.retries = 0
        self.client = RetryingClient(lambda: populator.client, on_retry=self._count_retry)
        #: One result per transform this run reached, the one that stopped included.
        self.results: List[NodeResult] = []
        #: Per table, the stretches before a chunk whose rows of earlier runs took this run's
        #: ``build_id``. The ticker gate check can't tell there which rows this run wrote.
        self.restamped: Dict[str, List[Tuple[date, date]]] = {}
        self.specs = list(specs)
        self.all_specs = list(all_specs)
        self.effective = effective
        self.today = today
        self.log = log or (lambda line: (logger.info(line), print(line, flush=True)))
        self.nodes = build_nodes(self.client, self.specs, self.all_specs, bodies)
        self.settings = populator._populate_query_settings()
        self.build_id = populator.build_id
        self.build_text = build_id_text(populator.build_id)
        self._empty: Optional[int] = None

    # -- helpers --

    def _count_retry(self) -> None:
        self.pop.retries += 1

    def _hook(self, step: str, node: Optional[Node], chunk: Optional[Chunk] = None) -> None:
        hook = getattr(self.pop, "_lineage_hook", None)
        if hook:
            hook(step, node, chunk)

    def _empty_fp(self) -> int:
        if self._empty is None:
            self._empty = empty_fingerprint(self.client)
        return self._empty

    def _inputs(self, node: Node) -> List[SourceInput]:
        return source_inputs(self.client, node, table_kinds(self.client))

    def _fingerprint(self, node: Node, where: str, kind: Optional[str] = None) -> Dict[Key, tuple]:
        sql = fpm.fingerprint_query(
            node.target, kind or node.kind, node.columns, node.keys,
            today=self.effective, column_sets=node.column_sets,
            date_column=node.date_column or "date", final=node.final, where=where,
            where_on_key=where_on_key(node),
        )
        return {key[2:]: value for key, value in fpm.piece_fingerprints(self.client, sql, self.settings).items()}

    # -- plan --

    def plan(self) -> List[NodeResult]:
        """Stale-piece counts by cause per transform; writes nothing (``--plan``)."""
        self.log(f"🧭 Lineage plan (periods as of {self.effective}):")
        results = []
        for node in self.nodes:
            counts = stale_counts(self.client, node, self._inputs(node), self.settings)
            self.log(f"🧭   {node.target}: {summarise(counts)}")
            results.append(NodeResult(node.target, counts))
        self.log("🧭 Counts are what build_state shows now: a transform below one that rebuilds "
                 "becomes stale too when that rebuild changes the columns it reads.")
        return results

    # -- run --

    def run(self, manual: Optional[Tuple[date, date, Optional[Sequence[str]]]] = None,
            since: Optional[date] = None,
            admit: Optional[Callable[[str, int, int], None]] = None) -> List[NodeResult]:
        """Rebuild what is stale, or with ``manual`` (start, end, tickers) the pieces that range
        overlaps, widened to whole pieces, whether stale or not. A cascade through a table's own
        rows keeps to the range as well: a piece outside it stays stale for a later run.

        With ``since``, only the stale pieces that reach that date or a later one: older stale
        pieces, and every orphan whatever its date, keep their rows and state, so the next run
        without ``since`` finds them.

        ``admit(target, done, about)`` is called before each transform with stale pieces, and
        before each round of a self-reach cascade: ``done`` pieces are rebuilt or deleted so far
        in the run and ``about`` are next. It raises :class:`RunHeld` to stop the run there.

        ``self.results`` keeps what each transform did; when one stops on an error, it keeps what
        that transform did so far, marked failed, and the error goes on to the caller."""
        results = self.results = []
        self._admit = admit
        for node in self.nodes:
            started = time.monotonic()
            retries_before = self.pop.retries
            result = NodeResult(node.target, {}, failed=True)
            results.append(result)
            try:
                self._run_node(node, manual, result, since)
            except RunHeld:
                result.failed = False
                raise
            finally:
                result.seconds = time.monotonic() - started
                result.retries = self.pop.retries - retries_before
            result.failed = False
            if result.chunks:
                self.log(f"🧱 {node.target}: {result.pieces:,} pieces in {result.chunks} chunk(s), "
                         f"{result.seconds:.1f}s" + (f", {result.retries} retried" if result.retries else ""))
            self._hook("transform_done", node)
        return results

    def _run_node(self, node: Node, manual, result: NodeResult, since: Optional[date] = None) -> None:
        """One transform's stale pieces, chunk by chunk; ``result`` counts as it goes.

        The pieces and the chunks are rows of ``lineage_work`` (ADR 0127): a survey round holds
        what the staleness query found, the round after it the planned chunks. Python reads
        only one summary row per chunk.
        """
        if node.markers or list(node.keys) == [STOCK_KEY, "date"]:
            refuse_repeated_rows(self.client, node.target, node.keys, self.settings)
        inputs = self._inputs(node)
        date_ranges: List[Tuple[date, date]] = []
        survey = next_round(self.client, self.build_text, node.target)
        restrict = f"period_end >= {date_literal(since)}" if since and node.kind != "table" else None
        if manual is None:
            self._survey_stale(node, inputs, survey, restrict=restrict)
            counts = {c: n for c, n in work_counts(self.client, self.build_text, node.target, survey).items() if c}
        else:
            start, end, tickers = manual
            where = dates = f"period_end >= {date_literal(start)} AND period_start <= {date_literal(end)}"
            if tickers:
                # A few tickers the person typed on the command line.
                where += f" AND ticker IN ({_in_list(tickers)})"
            self._survey(node, manual_pieces_sql(node, inputs, where), survey)
            # The self-reach rounds keep to the dates too; they follow only the tickers rebuilt.
            restrict = dates
            counts = work_counts(self.client, self.build_text, node.target, survey)
        result.counts = counts
        self.log(f"🧱 {node.target}: {summarise(counts)}")
        self._ask_to_go_on(node, sum(counts.values()))
        try:
            if manual is None and counts.get("orphan"):
                date_ranges += self._delete_orphans(node, survey, counts["orphan"])
                result.orphans = counts["orphan"]
                survey += 1
                self._survey_stale(node, inputs, survey, orphans=False)
                # Deleting an orphan can stale a piece that was current: count again.
                left = work_counts(self.client, self.build_text, node.target, survey)
                self._ask_to_go_on(node, sum(left.values()))
            planned = self._run_round(node, inputs, survey, result, date_ranges)
            if node.lineage.self_reach and node.per_ticker and planned:
                self._follow_self_reach(node, inputs, planned, result, date_ranges, restrict)
            if manual is None and not self.record_only and node.markers and STOCK_KEY in node.keys:
                date_ranges += self._drop_old_ticker_rows(node, since)
        except RunHeld:
            # The chunks took the date pieces of what they rebuilt out of build_state: put them
            # back, so the readers of this table see finished pieces.
            if node.date_pieces:
                self._refresh_date_pieces(node, date_ranges)
            raise
        if node.date_pieces:
            self._refresh_date_pieces(node, date_ranges)

    def _ask_to_go_on(self, node: Node, about: int) -> None:
        """Call ``run``'s ``admit`` before ``about`` more pieces of ``node``; it may raise RunHeld."""
        if self._admit and about:
            self._admit(node.target, sum(r.pieces + r.orphans for r in self.results), about)

    def _survey(self, node: Node, source_sql: str, round_: int, cause: Optional[str] = None) -> None:
        self.client.command(
            survey_sql(source_sql, self.build_text, node.target, round_, cause),
            settings={**dict(self.settings), **QUERY_SETTINGS},
        )

    def _survey_stale(self, node: Node, inputs, round_: int, *, orphans: bool = True,
                      tickers: Optional[str] = None, restrict: Optional[str] = None) -> None:
        """Store a node's stale pieces as a survey round, slice by slice (ADR 0141 rule 3).

        A slice cut in two after a memory failure may store a piece again: the row replaces
        itself. ``tickers`` keeps the check to those tickers (rule 4), and ``restrict`` to those
        expected pieces, without orphans.
        """
        settings = {**dict(self.settings), **QUERY_SETTINGS}

        def run(client, part):
            sql = staleness_sql(node, inputs, orphans=orphans, part=part, tickers=tickers, restrict=restrict)
            client.command(survey_sql(sql, self.build_text, node.target, round_), settings=settings)

        each_slice(self.client, node, inputs, run, self.settings, tickers=tickers)

    def _chunk_check(self, node: Node, inputs, chunk: Chunk, **options) -> List[tuple]:
        """Every piece of a chunk with its inputs, by the chunk's tickers or in slices (rule 4).

        A scoped chunk reads the state of its own tickers and of the benchmarks only. An
        unscoped chunk rewrites every ticker of its period, so every ticker is read, in slices.
        """
        if chunk.scoped and chunk.work is not None:
            return query_staleness(self.client, node, inputs, self.settings, parts=1,
                                   tickers=chunk.work.tickers(), **options)
        if self._parts is None:
            self._parts = {}
        if node.target not in self._parts:
            self._parts[node.target] = slice_parts(self.client, node, inputs, self.settings)
        return query_staleness(self.client, node, inputs, self.settings, parts=self._parts[node.target], **options)

    def _run_round(self, node: Node, inputs, survey: int, result: NodeResult,
                   ranges: List[Tuple[date, date]]) -> Optional[int]:
        """Plan a survey round's pieces into chunks (the next round) and build them, adding each
        chunk's written range to ``ranges``; the planned round, or None when there was nothing."""
        planned = survey + 1
        chunk_days = self.pop._get_chunk_size_for_transform(node.spec)
        scoped_days = self.pop._scoped_chunk_days(node.spec, chunk_days or 0) if node.scoped else None
        if self.record_only and node.ranged:
            plan = plan_record_sql(node, self.build_text, node.target, survey, planned)
        else:
            plan = plan_work_sql(node, self.build_text, node.target, survey, planned, self.effective,
                                 chunk_days=chunk_days, scoped_days=scoped_days,
                                 ticker_batch=self.pop.SCOPED_TICKER_BATCH)
        self.client.command(plan, settings=dict(self.settings))
        chunks = work_chunks(self.client, node, self.build_text, node.target, planned, self.settings)
        if not chunks:
            return None
        for chunk, count in chunks:
            written = self._build_chunk(node, inputs, chunk)
            mark_done(self.client, chunk.work.where())
            result.chunks += 1
            result.pieces += count
            ranges.append((written.start, written.end))
        return planned

    def _follow_self_reach(self, node: Node, inputs, planned: int, result: NodeResult,
                           ranges: List[Tuple[date, date]], restrict: Optional[str] = None) -> None:
        """Rebuild the pieces a rebuilt piece stales through the view's own previous row.

        Each pass surveys the staleness of the tickers the round before rebuilt and rebuilds what
        it finds, in date order: a piece whose stored values changed stales the next piece, and
        one whose values did not ends its ticker's cascade (ADR 0124 rule 3, ADR 0068 rule 6).
        ``restrict`` keeps a date-limited run to its own pieces.
        """
        carried = f"input:{node.target}"
        for _ in range(SELF_REACH_ROUNDS):
            rebuilt = (f"SELECT ticker FROM lineage_work WHERE "
                       f"{work_where(self.build_text, node.target, planned)} AND chunk_no > 0")
            survey = planned + 1
            self._survey_stale(node, inputs, survey, orphans=False, tickers=rebuilt, restrict=restrict)
            found = work_counts(self.client, self.build_text, node.target, survey)
            if not found:
                return
            for cause, n in found.items():
                result.counts[cause] = result.counts.get(cause, 0) + n
            tickers = self.client.query(
                f"SELECT uniqExact(ticker) FROM lineage_work WHERE {work_where(self.build_text, node.target, survey)}"
            ).result_rows[0][0]
            self.log(f"🧱 {node.target}: {sum(found.values()):,} piece(s) of {tickers:,} "
                     f"ticker(s) carried forward ({carried})")
            self._ask_to_go_on(node, sum(found.values()))
            planned = self._run_round(node, inputs, survey, result, ranges)
            if planned is None:
                return
        self.log(f"🧱 {node.target}: the cascade stopped after {SELF_REACH_ROUNDS} rounds; "
                 "what is left stays stale for the next run")

    def _build_chunk(self, node: Node, inputs: Sequence[SourceInput], chunk: Chunk) -> Chunk:
        """One chunk in rule 7's order: inputs, rows, dropped keys, fingerprints, state."""
        # 1. The input fingerprints, read before the computation.
        restrict = chunk_restrict(chunk) if node.ranged else None
        rows = self._chunk_check(node, inputs, chunk, restrict=restrict, all_rows=True, orphans=False)
        recorded_inputs = {tuple(row[:3]): dict(row[4]) for row in rows}
        if node.date_pieces:
            # Until the refresh rewrites them, readers of this table's date pieces see them change.
            # From CHUNK_EARLY_DAYS before the chunk: the view may write rows dated before it, and
            # a stop before the refresh must leave those dates missing, so the next run refreshes them.
            early = chunk.start - timedelta(days=CHUNK_EARLY_DAYS)
            self.client.command(
                f"DELETE FROM build_state WHERE `table` = {quote_string(node.target)} AND kind = 'date' "
                f"AND period_start BETWEEN {date_literal(early)} AND {date_literal(chunk.end)}"
            )
        if node.markers and not self.record_only:
            # 2 and 3 in one: the rows, then a marker for each key the chunk no longer produces.
            self._hook("insert", node, chunk)
            self._replace_chunk(node, chunk)
        elif not self.record_only:  # a record-only run's rows are built (#1309)
            # 2. The rows, through the view.
            self._hook("insert", node, chunk)
            self.pop._work = chunk.work.params() if chunk.scoped and chunk.work is not None else None
            try:
                if node.ranged:
                    ok = self.pop._execute_transform_for_chunk_with_recovery(
                        node.spec, chunk.start.isoformat(), chunk.end.isoformat(),
                        (chunk.end - chunk.start).days + 1, merge_table=node.target,
                    )
                else:
                    # A view without date parameters writes its whole target in one INSERT. It is not
                    # split. After a memory failure the populator runs it again only when the copies
                    # cannot stay: a ReplacingMergeTree target replaces them, and other targets first
                    # lose the rows this run's build_id wrote. A stop leaves the pieces stale and the
                    # next run inserts again under its own build_id.
                    ok = self.pop._execute_transform_without_params(node.spec)
            finally:
                self.pop._work = None
            if not ok:
                raise RuntimeError(f"{node.target}: chunk {chunk.start} to {chunk.end} failed")
            # 3. Keys the chunk no longer produces: rows in its range whose key this run did not write.
            self._hook("delete", node, chunk)
            if node.snapshot:
                # The view wrote only a date with no snapshot yet; earlier runs' rows are the record.
                self._check_snapshot(node, chunk)
            elif node.has_build_id:
                self._delete_rows(node, self._not_rewritten(node, chunk_rows(node, chunk)))
        # 4. Fingerprints of what was stored, from the first piece this run wrote into: a view
        # may write rows dated before the chunk (a weekly row dated on its week's Monday).
        self._hook("fingerprint", node, chunk)
        written = self._written_range(node, chunk)
        if written.start < chunk.start and not node.snapshot:  # a snapshot's rows keep the build that wrote them
            # The earlier piece now holds rows of two runs: give the rest of it this run's
            # build_id, so its state row names the build of every row it covers (rule 7).
            # build_id is not fingerprinted; a stop here leaves this chunk stale, and the
            # rerun stamps the piece again.
            early = Chunk(written.start, chunk.start - timedelta(days=1), chunk.work, chunk.scoped)
            others = self._not_rewritten(node, chunk_rows(node, early))
            # Usually the previous chunk of this run wrote the piece: then there is nothing to stamp.
            count = self.client.query(
                f"SELECT count() FROM {quote_identifier(node.target)} WHERE {others}", settings=dict(self.settings)
            ).result_rows[0][0]
            if count:
                self.restamped.setdefault(node.target, []).append((early.start, early.end))
                self.client.command(
                    f"ALTER TABLE {quote_identifier(node.target)} UPDATE {BUILD_ID_COLUMN} = {int(self.build_id)} "
                    f"WHERE {others}",
                    settings={"mutations_sync": 2},
                )
        stored = self._fingerprint(node, chunk_rows(node, written))
        # Pieces the view wrote into before the chunk, which this chunk did not rebuild. One with a
        # state row keeps the inputs and code recorded there: if it was stale it stays stale, so a
        # date-limited run does not hide it from the next run.
        earlier = {key for key in stored if key not in recorded_inputs}
        kept = self._recorded(node, chunk, written) if earlier else {}
        if not earlier <= set(kept):
            # Those without one: an expected piece was never built, and stays out of build_state. Any
            # other (its ticker's first week, or an orphan whose state was deleted) holds only what
            # this run wrote, so its inputs are read now. The keys are those of the stored rows.
            before = (f"period_end >= {date_literal(written.start)} AND period_start < {date_literal(chunk.start)}")
            unbuilt = {tuple(row[:3]) for row in self._chunk_check(node, inputs, chunk, restrict=before, orphans=False)}
            keys = fpm._piece_keys_sql(node.target, node.kind, self.effective, node.date_column,
                                       node.markers, chunk_rows(node, written))
            written_pieces = ("SELECT _ticker AS ticker, _period_start AS period_start, "
                              f"_period_end AS period_end FROM ({keys})")
            for row in self._chunk_check(node, inputs, chunk, pieces=written_pieces, all_rows=True):
                key = tuple(row[:3])
                if key in earlier and key not in kept:
                    if key in unbuilt:
                        del stored[key]
                    else:
                        recorded_inputs[key] = dict(row[4])
        # 5. The state rows, in two inserts so that a test can stop between them.
        empty = self._empty_fp()
        empty_cols = {fpm.column_set_key(s): empty for s in node.column_sets}
        state = []
        for key in sorted(set(recorded_inputs) | set(stored)):
            fp, fp_cols = stored.get(key) or (empty, empty_cols)
            build = self.build_text if key in stored else ""
            code, inputs_read = kept.get(key) or (node.code_fp, recorded_inputs.get(key, {}))
            state.append([node.target, node.kind, *key, fp, fp_cols, code, inputs_read, build])
        half = len(state) // 2
        for part, batch in enumerate((state[:half], state[half:])):
            if part == 1:
                self._hook("state", node, chunk)
            if batch:
                self.client.insert("build_state", batch, column_names=STATE_COLUMNS)
        if node.lineage.self_reach and node.per_ticker:
            self._record_self_inputs(node, inputs, [row for row in state if tuple(row[2:5]) not in kept], written)
        return written

    def _replace_chunk(self, node: Node, chunk: Chunk) -> None:
        """Replace the chunk's rows by inserts only (#1682). When it returns, the markers are in.

        A failure starts the whole chunk again, so no marker is written before all of its rows are.
        The view must read the chunk's part of the stocks: another would return them all for each part."""
        if chunk.work is None or not {"work_chunk", "work_part"} <= set(node.spec.param_names or ()):
            raise ValueError(f"{node.target} is replaced with deletion markers, so its view must limit its stocks "
                             "to the parameters work_chunk and work_part")
        def attempt(parts: int) -> None:
            replace_rows(
                self.pop.client, node.target, scope=chunk_rows(node, chunk), key=node.keys,
                columns=output_columns(node.spec), build_id=self.build_id,
                settings=self.pop._populate_query_settings(node.spec),
                selects=[f"SELECT * FROM {view_call(node.spec, {**params, 'work_parts': parts, 'work_part': part})}"
                         for part in range(parts)])

        params = {"chunk_start_date": chunk.start.isoformat(), "chunk_end_date": chunk.end.isoformat(),
                  **chunk.work.params()}
        name = f"{node.target}, {chunk.start} to {chunk.end}"
        for _ in range(SERVER_RESTARTS):
            try:
                in_parts(name, attempt, on_retry=self._count_retry)
                return
            except Exception as error:  # noqa: BLE001 - re-raised unless the server went away
                if not self.pop._is_server_down_error(error) or not self.pop._wait_for_server():
                    raise
                self._count_retry()
        in_parts(name, attempt, on_retry=self._count_retry)

    def _recorded(self, node: Node, chunk: Chunk, written: Chunk) -> Dict[Key, Tuple[int, Dict[str, int]]]:
        """The code and input fingerprints recorded for the pieces from ``written`` up to ``chunk``."""
        where = (f"kind = {quote_string(node.kind)} AND period_end >= {date_literal(written.start)} "
                 f"AND period_start < {date_literal(chunk.start)}")
        if chunk.scoped and chunk.work is not None:
            where += f" AND ticker IN ({chunk.work.tickers()})"
        return {tuple(row[:3]): (row[3], dict(row[4])) for row in self.client.query(
            f"SELECT ticker, period_start, period_end, code_fp, input_fp FROM build_state FINAL "
            f"WHERE `table` = {quote_string(node.target)} AND {where}", settings=dict(self.settings),
        ).result_rows}

    def _record_self_inputs(self, node: Node, inputs, state: List[list], written: Chunk) -> None:
        """Record, for each piece of the chunk, the previous piece the chunk itself just stored.

        Step 1 read every input before the computation, but the view computed each piece after
        the first from the rows the chunk wrote for the piece before it: that piece's new
        fingerprint is the input. Only that self input is replaced: the other inputs keep the
        fingerprints step 1 read, which are the rows the view actually read. The state rows whose
        self input differs are written again.
        """
        restrict = chunk_restrict(written) if node.ranged else None
        current = {
            tuple(row[:3]): dict(row[4])
            for row in self._chunk_check(node, inputs, written, restrict=restrict, all_rows=True, orphans=False)
        }
        again = []
        for row in state:
            inputs_now = current.get(tuple(row[2:5]))
            if inputs_now is None or node.target not in inputs_now:
                continue
            recorded = dict(row[8])
            if recorded.get(node.target) != inputs_now[node.target]:
                recorded[node.target] = inputs_now[node.target]
                again.append([*row[:8], recorded, row[9]])
        if again:
            self.client.insert("build_state", again, column_names=STATE_COLUMNS)

    def _not_rewritten(self, node: Node, where: str) -> str:
        """Rows matching ``where`` that this run did not replace.

        On a ReplacingMergeTree target an earlier row whose key this run wrote again needs
        no delete when the new row wins the merge: its version is at least as high, or the
        table has no version, where the last insert wins. ClickHouse drops the earlier row
        when it merges the parts, and every read the driver makes uses FINAL. What is left
        is the keys this run did not write (ADR 0068 rule 7) and rows that would outrank
        this run's. On any other engine an insert replaces nothing, so every earlier row is.
        """
        this = int(self.build_id)
        rows = f"{where} AND {BUILD_ID_COLUMN} != {this}"
        if not node.replacing:
            return rows
        target = quote_identifier(node.target)
        key = ", ".join(quote_identifier(k) for k in node.keys)
        if not node.version:
            return f"{rows} AND ({key}) NOT IN (SELECT {key} FROM {target} WHERE {where} AND {BUILD_ID_COLUMN} = {this})"
        version = quote_identifier(node.version)
        return (
            f"{rows} AND ({key}, {version}) NOT IN (SELECT {key}, old.v FROM "
            f"(SELECT {key}, {version} AS v FROM {target} WHERE {rows}) AS old "
            f"INNER JOIN (SELECT {key}, max({version}) AS v FROM {target} "
            f"WHERE {where} AND {BUILD_ID_COLUMN} = {this} GROUP BY {key}) AS new USING ({key}) "
            f"WHERE old.v <= new.v)"
        )

    def _delete_rows(self, node: Node, where: str) -> None:
        """Delete the target's rows matching ``where``, when there are any.

        A DELETE is a mutation over the table's parts even when it matches nothing (about
        30 s a chunk on daily_prices), and a rebuilt chunk usually leaves nothing to delete.
        """
        self._delete_in_partitions(node, where)

    def _delete_in_partitions(self, node: Node, where: str) -> None:
        """``DELETE ... WHERE where``, named to the partitions that hold the matching rows when
        that is cheaper; nothing is sent when no row matches.

        A DELETE without a partition runs over every part of the table, and a subquery in its
        condition is built again for each one: 109 s a delete on daily_metrics_derived's 2,500
        parts, where the same condition counts in 0.18 s (#1308); named to one partition it
        builds the subquery only for that partition's parts. Each DELETE is also a mutation of
        its own that the server waits for, about 2 s even on a small table, so on a table of
        few parts a delete over several partitions is not split into one a partition: 48 of
        them took 101 s where one took 5 s, and that ran the lineage tests past CI's limit
        (#1308).

        On a table of many parts the one delete is what costs: the server builds the subquery
        for many parts at once, each build holding its own copy. A six-month chunk of
        sata_score (398 parts) held about 330 MiB a part and stopped the rebuild on the
        server's memory limit three times; on a copy of three years of that table one delete
        over the table used 21 GiB across its parts and the same delete named to a partition
        0.85 GiB (#1531). So a delete over a few partitions of such a table is sent once for
        each. An unpartitioned table has the one partition ``all``.
        """
        target = quote_identifier(node.target)
        partitions = [
            str(row[0])
            for row in self.client.query(
                f"SELECT DISTINCT _partition_id FROM {target} WHERE {where} LIMIT {SPLIT_DELETE_PARTITIONS + 1}",
                settings=dict(self.settings),
            ).result_rows
        ]
        if not partitions:
            return
        if len(partitions) > 1 and (
            len(partitions) > SPLIT_DELETE_PARTITIONS or self._active_parts(node) <= SPLIT_DELETE_PARTS
        ):
            self.client.command(f"DELETE FROM {target} WHERE {where}")
            return
        for partition in sorted(partitions):
            self.client.command(f"DELETE FROM {target} IN PARTITION ID {quote_string(partition)} WHERE {where}")

    def _active_parts(self, node: Node) -> int:
        """How many parts the target has now: what a DELETE without a partition runs over."""
        return int(
            self.client.query(
                "SELECT count() FROM system.parts WHERE database = currentDatabase() "
                f"AND `table` = {quote_string(node.target)} AND active",
                settings=dict(self.settings),
            ).result_rows[0][0]
        )

    def _written_range(self, node: Node, chunk: Chunk) -> Chunk:
        """The chunk, widened to the whole piece of any row this run wrote before its start."""
        if not node.ranged or not node.has_build_id or node.markers:
            return chunk  # a replaced chunk holds only its own dates
        dc = quote_identifier(node.date_column)
        rows = self.client.query(
            f"SELECT min(toDate({dc})), count() FROM {quote_identifier(node.target)} "
            f"WHERE {chunk_rows(node, Chunk(chunk.start - timedelta(days=CHUNK_EARLY_DAYS), chunk.start - timedelta(days=1), chunk.work, chunk.scoped))} "
            f"AND {BUILD_ID_COLUMN} = {int(self.build_id)}",
            settings=dict(self.settings),
        ).result_rows[0]
        first, count = rows
        if not count:
            return chunk
        start = fpm.piece_period(first, self.effective)[0] if node.per_ticker else first
        self.log(f"🧱 {node.target}: the chunk from {chunk.start} also wrote rows from {first}")
        return Chunk(start, chunk.end, chunk.work, chunk.scoped)

    def _delete_orphans(self, node: Node, survey: int, count: int) -> List[Tuple[date, date]]:
        """Delete the survey's orphan pieces' rows, then their state rows and any state row of
        the same ticker that overlaps one.

        The orphans are rows of ``lineage_work``: the deletes read them by subquery."""
        where = f"{work_where(self.build_text, node.target, survey)} AND cause = 'orphan'"
        orphans = f"FROM lineage_work WHERE {where}"
        if not node.snapshot:  # a snapshot's rows outlive their pieces (SNAPSHOT_TABLES)
            if node.kind == "table":
                cond = "1"
            else:
                day = f"toDate({quote_identifier(node.date_column)})"
                if node.per_ticker:
                    cond = (f"(toString(`ticker`), {fpm.period_start_sql(day, self.effective)}) IN "
                            f"(SELECT ticker, period_start {orphans})")
                else:
                    cond = f"{day} IN (SELECT period_start {orphans})"
            if node.markers:
                if node.per_ticker:  # through the sort key, so that only the orphans' stocks are read
                    stocks = f"ticker IN (SELECT ticker {orphans})"
                    if STOCK_KEY in node.keys:  # a former ticker's rows stay until _drop_old_ticker_rows
                        stocks = (f"{STOCK_KEY} IN (SELECT {STOCK_KEY} FROM {quote_identifier(node.target)} "
                                  f"WHERE {stocks}) AND NOT ({OLD_TICKER})")
                    cond = f"{stocks} AND {cond}"
                replace_rows(self.client, node.target, scope=cond, selects=[], columns=[], key=node.keys,
                             build_id=self.build_id, settings=self.settings)
            else:
                self._delete_in_partitions(node, cond)
        state = f"`table` = {quote_string(node.target)} AND kind = {quote_string(node.kind)}"
        # The orphans' state rows and any of the same ticker whose period overlaps one (a month
        # inside a merged year): ClickHouse selects them with a join on the work rows.
        overlapping = (
            f"SELECT s.ticker, s.period_start, s.period_end FROM build_state AS s FINAL "
            f"INNER JOIN (SELECT ticker, period_start, period_end {orphans}) AS o ON o.ticker = s.ticker "
            f"WHERE s.`table` = {quote_string(node.target)} AND s.kind = {quote_string(node.kind)} "
            "AND s.period_end >= o.period_start AND s.period_start <= o.period_end"
        )
        self.client.command(
            f"DELETE FROM build_state WHERE {state} AND (ticker, period_start, period_end) IN ({overlapping})"
        )
        mark_done(self.client, where)
        if node.snapshot:
            self.log(f"🧹 {node.target}: deleted the build state of {count:,} orphan piece(s); "
                     "its rows are kept (snapshot)")
        else:
            self.log(f"🧹 {node.target}: deleted {count:,} orphan piece(s)")
        return [tuple(row) for row in self.client.query(
            f"SELECT DISTINCT period_start, period_end {orphans} ORDER BY period_start"
        ).result_rows]

    def _drop_old_ticker_rows(self, node: Node, since: Optional[date]) -> List[Tuple[date, date]]:
        """Mark the rows still under a renamed stock's former ticker; returns the dates they span.

        It runs after the pieces of the current ticker are built. Those replaced every row that is
        still calculated, so what is left is on dates the calculation no longer returns."""
        days = f"{quote_identifier(node.date_column)} >= {date_literal(since)}" if since else "1"
        scope = old_ticker_rows(node.target, days)
        rows, first, last = self.client.query(
            f"SELECT count(), min({quote_identifier(node.date_column)}), max({quote_identifier(node.date_column)}) "
            f"FROM {quote_identifier(node.target)} FINAL WHERE {scope}", settings=dict(self.settings)).result_rows[0]
        if not rows:
            return []
        replace_rows(self.client, node.target, scope=scope, selects=[], columns=[], key=node.keys,
                     build_id=self.build_id, settings=self.settings)
        self.log(f"🧹 {node.target}: marked {rows:,} row(s) under a former ticker, {first} to {last}")
        return [(first, last)]

    def _check_snapshot(self, node: Node, chunk: Chunk) -> None:
        """Fail when the newest data date's snapshot, if in this chunk, misses many tickers (#996).

        The classification view writes one row per ticker of the newest ``daily_metrics`` date that
        is also in today's TICKERS, leaving out index symbols (``^``), once. A snapshot far below that count was cut short or deleted,
        and no later run rewrites it, so the run stops for the operator.
        """
        if node.target != "ticker_classification_daily" or not node.ranged:
            return
        rows = self.client.query(
            "WITH (SELECT max(date) FROM daily_metrics) AS newest "
            "SELECT newest, "
            "(SELECT count() FROM ticker_classification_daily FINAL WHERE date = newest), "
            "(SELECT uniqExact(dm.ticker) FROM daily_metrics AS dm FINAL INNER JOIN "
            "(SELECT ticker FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds')) AS t "
            "ON dm.ticker = t.ticker WHERE dm.date = newest AND NOT startsWith(dm.ticker, '^'))",
            settings=dict(self.settings),
        ).result_rows
        newest, have, want = rows[0]
        if not (chunk.start <= newest <= chunk.end) or not want:
            return
        if have < SNAPSHOT_MIN_SHARE * want:
            raise RuntimeError(
                f"{node.target}: the snapshot of {newest} has {have:,} rows for {want:,} tickers. "
                "The view writes a date only while it has no snapshot, so this one stays short, and "
                "this check stops later transforms until the next data date. To keep this date's "
                f"labels, delete the short rows while {newest} is still newest, then rerun: the Lead "
                f"runs ALTER TABLE {node.target} DELETE WHERE date = '{newest}' SETTINGS mutations_sync = 2, "
                "and the rerun writes the date whole from tonight's TICKERS (#996)"
            )

    def _refresh_date_pieces(self, node: Node, ranges: Sequence[Tuple[date, date]]) -> None:
        """Fingerprint a per-ticker target's date pieces where they may have changed or are missing."""
        dc = quote_identifier(node.date_column)
        rows = quote_identifier(node.target) + (" FINAL" if node.markers else "")
        first, last, count = self.client.query(
            f"SELECT min(toDate({dc})), max(toDate({dc})), count() FROM {rows}",
            settings=dict(self.settings),
        ).result_rows[0]
        if count:
            ranges = [(max(lo, first), min(hi, last)) for lo, hi in ranges if lo <= last and hi >= first]
        else:
            ranges = []
        missing = [row[0] for row in self.client.query(
            f"SELECT DISTINCT toDate({dc}) AS d FROM {rows} "
            f"WHERE d NOT IN (SELECT period_start {_state(node.target, 'date')})",
            settings=dict(self.settings),
        ).result_rows]
        for start, end in merge_ranges(list(ranges) + [(d, d) for d in missing], DATE_GAP_DAYS):
            for lo, hi in split_range(start, end, DATE_PIECE_SLICE_DAYS, per_ticker=False, today=self.effective):
                fresh = self._fingerprint(node, f"{dc} BETWEEN {date_literal(lo)} AND {date_literal(hi)}", "date")
                stored = fpm._stored_pieces(
                    self.client, node.target, "date",
                    f"period_start BETWEEN {date_literal(lo)} AND {date_literal(hi)}",
                )
                changed = [k for k, v in fresh.items() if stored.get(k) != v]
                if changed:
                    self.client.insert(
                        "build_state",
                        [[node.target, "date", *k, fresh[k][0], fresh[k][1]] for k in changed],
                        column_names=list(fpm.FINGERPRINT_COLUMNS),
                    )
                if any(k not in fresh for k in stored):
                    fpm._delete_vanished(
                        self.client, node.target, "date", self.effective, node.date_column, node.markers,
                        f"{dc} BETWEEN {date_literal(lo)} AND {date_literal(hi)}",
                        f"period_start BETWEEN {date_literal(lo)} AND {date_literal(hi)}",
                    )

    # -- rollover (rule 11) --

    def all_current(self) -> bool:
        for node in self.nodes:
            counts = stale_counts(self.client, node, self._inputs(node), self.settings)
            if counts:
                self.log(f"🗓️ Rollover waits: {node.target} has {summarise(counts)}")
                return False
        return True

    def rollover(self) -> Optional[date]:
        """Merge each aged-out year's month pieces into year pieces, without a rebuild.

        Runs only while nothing is stale. Sources are fingerprinted with the new cut; each
        per-ticker target's year pieces are fingerprinted from its rows, which take this run's
        ``build_id``; then every piece's input fingerprints are rewritten from the merged keys.
        Returns the new cut, or None when something was stale.
        """
        while rollover_due(self.effective, self.today):
            if not self.all_current():
                return None
            # A source written since this run fingerprinted it (a splice, the healer) must not be
            # taken as merged input: fingerprint again with the current cut and check once more.
            fpm.fingerprint_sources(self.client, self.all_specs, self.effective, settings=self.settings, log=self.log)
            if not self.all_current():
                return None
            year = fpm.month_pieces_from(self.effective).year
            step = min(date(year + 2, 12, 31), self.today)
            self.log(f"🗓️ Rollover: merging {year}'s month pieces into year pieces")
            fpm.fingerprint_sources(self.client, self.all_specs, step, settings=self.settings, log=self.log)
            self.effective = step
            first, last = date(year, 1, 1), date(year, 12, 31)
            for node in self.nodes:
                if node.per_ticker:
                    self._merge_year(node, first, last)
                self._hook("rollover_merged", node)
                self._rewrite_inputs(node)
            # A table on hold keeps its state but is not merged. Its month pieces would hold every
            # later run at the old cut (effective_today), so they go, and are built again off hold.
            self.client.command(
                f"DELETE FROM build_state WHERE kind = 'ticker_period' AND code_fp != 0 "
                f"AND `table` NOT IN ({_in_list([node.target for node in self.nodes])}) "
                f"AND period_start >= {date_literal(first)} AND period_end <= {date_literal(last)} "
                "AND dateDiff('day', period_start, period_end) < 31")
        return self.effective

    def _merge_year(self, node: Node, first: date, last: date) -> None:
        in_year = f"{quote_identifier(node.date_column)} BETWEEN {date_literal(first)} AND {date_literal(last)}"
        if node.has_build_id:
            self.client.command(
                f"ALTER TABLE {quote_identifier(node.target)} UPDATE {BUILD_ID_COLUMN} = {int(self.build_id)} "
                f"WHERE {in_year}",
                settings={"mutations_sync": 2},
            )
        merged = self._fingerprint(node, in_year)
        month_where = (
            f"period_start >= {date_literal(first)} AND period_end <= {date_literal(last)} "
            "AND dateDiff('day', period_start, period_end) < 31"
        )
        months = list(fpm._stored_pieces(self.client, node.target, "ticker_period", month_where))
        rows = [[node.target, "ticker_period", *k, fp, cols, node.code_fp, {}, self.build_text]
                for k, (fp, cols) in merged.items()]
        # A ticker whose month pieces were all empty (the view writes no rows for it) keeps an
        # empty year piece, so that it is not new on the next run.
        empty = self._empty_fp()
        empty_cols = {fpm.column_set_key(s): empty for s in node.column_sets}
        have = {k[0] for k in merged}
        for ticker in sorted({k[0] for k in months} - have):
            rows.append([node.target, "ticker_period", ticker, first, last, empty, empty_cols, node.code_fp, {}, ""])
        if rows:
            self.client.insert("build_state", rows, column_names=STATE_COLUMNS)
        if months:
            fpm._delete_pieces(self.client, node.target, "ticker_period", month_where)

    def _rewrite_inputs(self, node: Node) -> None:
        """Rewrite the recorded inputs of a node's pieces from the merged keys, keeping the rest.

        Slice by slice for a per-ticker node (ADR 0141 rule 3): a slice run again writes the
        same rows.
        """
        inputs = self._inputs(node)
        settings = {**dict(self.settings), **QUERY_SETTINGS}

        def run(client, part):
            client.command(rewrite_inputs_sql(node, inputs, part), settings=settings)

        each_slice(self.client, node, inputs, run, self.settings)
