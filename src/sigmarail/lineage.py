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
piece's key or column fingerprint changes; the sum lets one query join each piece with its input
pieces without building arrays of up to 7,000 date pieces per piece.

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
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from sigmarail import fingerprints as fpm
from sigmarail.build_id import BUILD_ID_COLUMN, build_id_text
from sigmarail.fingerprints import _date_literal as date_literal
from sigmarail.fingerprints import quote_identifier, quote_string
from sigmarail.populate_retry import RetryingClient
from sigmarail.refresh_scope import TransformLineage, transform_lineage
from sigmarail.splice_price_history import query_size_settings

logger = logging.getLogger(__name__)

Key = Tuple[str, date, date]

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

#: Conditions per DELETE statement.
DELETE_BATCH = 200

#: Most rounds a self-reach cascade runs in one run; what is left stays stale for the next run.
SELF_REACH_ROUNDS = 400

QUERY_SETTINGS = {"join_use_nulls": 0}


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
    """Hash of a view's normalised ``SELECT``, without comments or its ``COMMENT`` (rule 5)."""
    body = re.sub(r"--[^\n]*", " ", body or "")
    body = re.sub(r"/\*.*?\*/", " ", body, flags=re.S)
    body = re.sub(r"\s+", " ", body).strip().rstrip(";").strip()
    return int.from_bytes(hashlib.sha256(body.encode("utf-8")).digest()[:8], "big") or 1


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
    #: A per-ticker target that a date-grain or ``by: date`` reader reads keeps date pieces too.
    date_pieces: bool = False
    has_build_id: bool = True
    #: The view skips rows its target already holds at the source's timestamp, and takes no
    #: ``force_refresh``: a chunk's rows and state are deleted before it runs (see _build_chunk).
    gated: bool = False
    #: Written once and never rewritten: the driver deletes none of its rows (SNAPSHOT_TABLES).
    snapshot: bool = False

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
    nodes = []
    for spec in specs:
        lineage = transform_lineage(spec.config, spec.target)
        columns = fpm.table_columns(client, spec.target)
        keys, final = fpm.table_shape(client, spec.target)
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
        by_date = False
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
        stamps = {"lastupdated", "last_populated", str((spec.config or {}).get("target_timestamp_column") or "")}
        self_read = lineage.self_read
        gated = bool(self_read and stamps & set(self_read.columns)) and "force_refresh" not in params
        nodes.append(Node(
            spec=spec, lineage=lineage, target=spec.target, kind=kind, date_column=date_column,
            keys=keys, columns=columns, final=final,
            scoped=kind == "ticker_period" and "scope_tickers" in params,
            ranged=kind != "table" and "chunk_start_date" in params,
            code_fp=code_fingerprint(body), column_sets=sets,
            date_pieces=by_date and kind == "ticker_period",
            has_build_id=BUILD_ID_COLUMN in names, gated=gated,
            snapshot=spec.target in SNAPSHOT_TABLES,
        ))
        if nodes[-1].gated and nodes[-1].snapshot:
            # A gated view's chunk deletes its rows before it runs: that would wipe a snapshot.
            raise ValueError(f"{spec.target}: a snapshot table can't be gated (its rows are never deleted)")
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


def table_kinds(client) -> Dict[str, Set[str]]:
    kinds: Dict[str, Set[str]] = defaultdict(set)
    for table, kind in client.query("SELECT DISTINCT `table`, toString(kind) FROM build_state").result_rows:
        kinds[table].add(kind)
    return kinds


def source_inputs(client, node: Node, kinds: Mapping[str, Set[str]]) -> List[SourceInput]:
    """The pieces each source contributes to a node's inputs (populate-lineage.md §3)."""
    result = []
    for source in node.sources:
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
    return result


def _state(table: str, kind: str) -> str:
    return f"FROM build_state FINAL WHERE `table` = {quote_string(table)} AND kind = {quote_string(kind)}"


def _in_list(values: Iterable[str]) -> str:
    return ", ".join(quote_string(v) for v in values)


def keys_sql(keys: Iterable[Key]) -> str:
    """A subquery of explicit piece keys.

    The keys are an array of tuples of plain strings, which ClickHouse parses as one literal:
    a function call in each tuple (``toDate(...)``) made every key several AST nodes, and a
    few thousand keys passed max_ast_elements (TOO_BIG_AST). The dates are converted after
    the arrayJoin.
    """
    tuples = ", ".join(
        f"({quote_string(t)}, '{s.isoformat()}', '{e.isoformat()}')" for t, s, e in keys
    )
    return (
        "SELECT tupleElement(k, 1) AS ticker, toDate(tupleElement(k, 2)) AS period_start, "
        f"toDate(tupleElement(k, 3)) AS period_end FROM (SELECT arrayJoin([{tuples}]) AS k)"
    )


def expected_sql(node: Node, inputs: Sequence[SourceInput]) -> str:
    """The node's expected piece keys, from its sources' pieces in ``build_state``."""
    rec = f"SELECT ticker, period_start, period_end {_state(node.target, node.kind)}"
    no_period = date_literal(fpm.NO_PERIOD)
    if node.kind == "table":
        if any(i.kind for i in inputs):
            return f"SELECT '' AS ticker, {no_period} AS period_start, {no_period} AS period_end"
        return rec
    if node.per_ticker:
        tables = sorted({i.source for i in inputs if i.ticker_pieces})
        if not tables:
            return rec
        sources = f"FROM build_state FINAL WHERE `table` IN ({_in_list(tables)}) AND kind = 'ticker_period'"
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
    tables = sorted({i.source for i in inputs if i.mode == "date"})
    if not tables:
        return rec
    dates = f"FROM build_state FINAL WHERE `table` IN ({_in_list(tables)}) AND kind = 'date'"
    return (
        f"SELECT DISTINCT ticker, period_start, period_end FROM ("
        f"SELECT '' AS ticker, period_start, period_end {dates} "
        f"UNION ALL {rec} AND period_start BETWEEN (SELECT min(period_start) {dates}) "
        f"AND (SELECT max(period_end) {dates}))"
    )


def staleness_sql(
    node: Node,
    inputs: Sequence[SourceInput],
    *,
    restrict: Optional[str] = None,
    keys: Optional[Iterable[Key]] = None,
    all_rows: bool = False,
    orphans: bool = True,
) -> str:
    """The one query that finds a node's stale pieces from ``build_state`` alone (rule 5).

    Rows are ``(ticker, period_start, period_end, cause, input_fp)``; ``cause`` is ``new``,
    ``code``, ``input:<source>``, ``orphan``, or ``''`` for a current piece (only with
    ``all_rows``). ``restrict`` narrows the expected pieces (a chunk or a manual range) and
    ``keys`` replaces them; neither reports orphans.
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
    base = keys_sql(keys) if keys is not None else expected_sql(node, inputs)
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
    first_diff = f"arrayFirst(x -> (NOT mapContains(rin, x)) OR rin[x] != inputs[x], {name_array})"
    body = (
        f"SELECT ticker, period_start, period_end, cause, inputs FROM ("
        f"SELECT ticker, period_start, period_end, {input_map} AS inputs, {first_diff} AS first_diff, "
        f"multiIf(found = 0, 'new', rcode != {node.code_fp}, 'code', first_diff != '', "
        f"concat('input:', first_diff), '') AS cause FROM e {' '.join(joins)} "
        f"LEFT JOIN rec USING (ticker, period_start, period_end))"
        + ("" if all_rows else " WHERE cause != ''")
    )
    if orphans and restrict is None and keys is None:
        body += (
            " UNION ALL SELECT ticker, period_start, period_end, 'orphan' AS cause, "
            "CAST(map(), 'Map(String, UInt64)') AS inputs FROM rec "
            "WHERE (ticker, period_start, period_end) NOT IN (SELECT ticker, period_start, period_end FROM e)"
        )
    return "WITH " + ", ".join(ctes) + " " + body


@dataclass
class Staleness:
    node: Node
    causes: Dict[Key, str]
    orphans: List[Key]

    def counts(self) -> Dict[str, int]:
        counts: Dict[str, int] = defaultdict(int)
        for cause in self.causes.values():
            counts[cause] += 1
        if self.orphans:
            counts["orphan"] = len(self.orphans)
        return dict(counts)


def query_staleness(client, node: Node, inputs: Sequence[SourceInput], settings=None, **options) -> List[tuple]:
    sql = staleness_sql(node, inputs, **options)
    # Explicit keys are inlined: a chunk of a few thousand pieces passes the default max_query_size.
    return client.query(
        sql, settings={**dict(settings or {}), **QUERY_SETTINGS, **query_size_settings(sql)}
    ).result_rows


def find_stale(client, node: Node, inputs: Sequence[SourceInput], settings=None) -> Staleness:
    causes: Dict[Key, str] = {}
    orphans: List[Key] = []
    for ticker, start, end, cause, _ in query_staleness(client, node, inputs, settings):
        if cause == "orphan":
            orphans.append((ticker, start, end))
        else:
            causes[(ticker, start, end)] = cause
    return Staleness(node, causes, sorted(orphans))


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
class Chunk:
    start: date
    end: date
    tickers: Optional[Tuple[str, ...]] = None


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


def plan_chunks(
    node: Node,
    keys: Iterable[Key],
    today: date,
    *,
    chunk_days: Optional[int],
    scoped_days: Optional[int] = None,
    ticker_batch: int = 250,
) -> List[Chunk]:
    """Group stale pieces into the chunks the view runs (rule 9).

    A scoped per-ticker view runs ticker batches, one batch per stale span, over date chunks of
    ``scoped_days``; an unscoped one runs every ticker over the merged stale spans; a date-grain
    one runs the stale dates, merged across gaps of a week. A view without date parameters
    rewrites its whole target in one chunk.
    """
    keys = list(keys)
    if not keys:
        return []
    if not node.ranged:
        return [Chunk(*WHOLE_RANGE)]
    if node.per_ticker and node.scoped:
        spans: Dict[Tuple[date, date], List[str]] = defaultdict(list)
        by_ticker: Dict[str, List[Key]] = defaultdict(list)
        for key in keys:
            by_ticker[key[0]].append(key)
        for ticker, own in by_ticker.items():
            spans[(min(k[1] for k in own), max(k[2] for k in own))].append(ticker)
        chunks = []
        for (start, end), tickers in sorted(spans.items()):
            tickers = sorted(tickers)
            for lo, hi in split_range(start, end, scoped_days or chunk_days, per_ticker=True, today=today):
                for i in range(0, len(tickers), ticker_batch):
                    chunks.append(Chunk(lo, hi, tuple(tickers[i:i + ticker_batch])))
        return chunks
    gap = 0 if node.per_ticker else DATE_GAP_DAYS
    return [
        Chunk(lo, hi)
        for start, end in merge_ranges(((k[1], k[2]) for k in keys), gap)
        for lo, hi in split_range(start, end, chunk_days, per_ticker=node.per_ticker, today=today)
    ]


def chunk_restrict(chunk: Chunk) -> str:
    """The chunk's pieces among a node's expected pieces."""
    where = f"period_start >= {date_literal(chunk.start)} AND period_end <= {date_literal(chunk.end)}"
    if chunk.tickers is not None:
        where += f" AND ticker IN ({_in_list(chunk.tickers)})"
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
    if chunk.tickers is not None:
        where += f" AND toString(`ticker`) IN ({_in_list(chunk.tickers)})"
    return where


# --- writing state ---------------------------------------------------------------------------

STATE_COLUMNS = ["table", "kind", "ticker", "period_start", "period_end", "fp", "fp_cols",
                 "code_fp", "input_fp", "build_id"]


def empty_fingerprint(client) -> int:
    """``fp`` of a piece with no rows: the hash of an empty array of row hashes."""
    return client.query("SELECT cityHash64(CAST([], 'Array(UInt64)'))").result_rows[0][0]


def delete_where(client, table: str, conditions: Sequence[str]) -> None:
    for start in range(0, len(conditions), DELETE_BATCH):
        batch = conditions[start:start + DELETE_BATCH]
        client.command(f"DELETE FROM {quote_identifier(table)} WHERE " + " OR ".join(f"({c})" for c in batch))


def drop_unscheduled_state(client, keep: Iterable[str], log: Callable[[str], None]) -> List[str]:
    """Delete the state rows of tables that are neither a scheduled target nor one of their sources."""
    keep = set(keep)
    stored = [row[0] for row in client.query("SELECT DISTINCT `table` FROM build_state").result_rows]
    gone = sorted(t for t in stored if t not in keep)
    if gone:
        client.command(f"DELETE FROM build_state WHERE `table` IN ({_in_list(gone)})")
        log(f"🧹 Lineage: deleted the build_state rows of {len(gone)} table(s) no longer in the schedule: "
            f"{', '.join(gone)}")
    return gone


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

    def __init__(self, populator, specs, all_specs, effective: date, today: date, *, bodies=None, log=None):
        self.pop = populator
        # The driver's own statements (key deletes, state rows, fingerprint reads) wait out a
        # memory failure and run again; the view inserts keep the populator's chunk recovery.
        if not hasattr(populator, "retries"):
            populator.retries = 0
        self.client = RetryingClient(lambda: populator.client, on_retry=self._count_retry)
        #: One result per transform this run reached, the one that stopped included.
        self.results: List[NodeResult] = []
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
            counts = find_stale(self.client, node, self._inputs(node), self.settings).counts()
            self.log(f"🧭   {node.target}: {summarise(counts)}")
            results.append(NodeResult(node.target, counts))
        self.log("🧭 Counts are what build_state shows now: a transform below one that rebuilds "
                 "becomes stale too when that rebuild changes the columns it reads.")
        return results

    # -- run --

    def run(self, manual: Optional[Tuple[date, date, Optional[Sequence[str]]]] = None) -> List[NodeResult]:
        """Rebuild what is stale, or with ``manual`` (start, end, tickers) the pieces that range
        overlaps, widened to whole pieces, whether stale or not.

        ``self.results`` keeps what each transform did; when one stops on an error, it keeps what
        that transform did so far, marked failed, and the error goes on to the caller."""
        results = self.results = []
        for node in self.nodes:
            started = time.monotonic()
            retries_before = self.pop.retries
            result = NodeResult(node.target, {}, failed=True)
            results.append(result)
            try:
                self._run_node(node, manual, result)
            finally:
                result.seconds = time.monotonic() - started
                result.retries = self.pop.retries - retries_before
            result.failed = False
            if result.chunks:
                self.log(f"🧱 {node.target}: {result.pieces:,} pieces in {result.chunks} chunk(s), "
                         f"{result.seconds:.1f}s" + (f", {result.retries} retried" if result.retries else ""))
            self._hook("transform_done", node)
        return results

    def _run_node(self, node: Node, manual, result: NodeResult) -> None:
        """One transform's stale pieces, chunk by chunk; ``result`` counts as it goes."""
        inputs = self._inputs(node)
        date_ranges: List[Tuple[date, date]] = []
        if manual is None:
            stale = find_stale(self.client, node, inputs, self.settings)
            counts = stale.counts()
            if stale.orphans:
                date_ranges += self._delete_orphans(node, stale.orphans)
                stale = find_stale(self.client, node, inputs, self.settings)
            keys = list(stale.causes)
        else:
            keys = self._manual_pieces(node, inputs, manual)
            counts = {"manual": len(keys)} if keys else {}
        result.counts, result.pieces = counts, len(keys)
        self.log(f"🧱 {node.target}: {summarise(counts)}")
        for chunk in self._chunks(node, keys):
            written = self._build_chunk(node, inputs, chunk)
            result.chunks += 1
            date_ranges.append((written.start, written.end))
        if node.lineage.self_reach and node.per_ticker and keys:
            date_ranges += self._follow_self_reach(node, inputs, keys, result)
        if node.date_pieces:
            self._refresh_date_pieces(node, date_ranges)

    def _follow_self_reach(self, node: Node, inputs, keys: Sequence[Key], result: NodeResult) -> List[Tuple[date, date]]:
        """Rebuild the pieces a rebuilt piece stales through the view's own previous row.

        Each round reads the staleness of the tickers the round before rebuilt and rebuilds what
        it finds, in date order: a piece whose stored values changed stales the next piece, and
        one whose values did not ends its ticker's cascade (ADR 0124 rule 3, ADR 0068 rule 6).
        """
        ranges: List[Tuple[date, date]] = []
        tickers = sorted({key[0] for key in keys})
        carried = f"input:{node.target}"
        for _ in range(SELF_REACH_ROUNDS):
            restrict = f"ticker IN ({_in_list(tickers)})"
            rows = query_staleness(self.client, node, inputs, self.settings, restrict=restrict, orphans=False)
            found = [tuple(row[:3]) for row in rows]
            if not found:
                return ranges
            for row in rows:
                result.counts[row[3]] = result.counts.get(row[3], 0) + 1
            result.pieces += len(found)
            self.log(f"🧱 {node.target}: {len(found):,} piece(s) of {len({k[0] for k in found}):,} "
                     f"ticker(s) carried forward ({carried})")
            for chunk in self._chunks(node, found):
                written = self._build_chunk(node, inputs, chunk)
                result.chunks += 1
                ranges.append((written.start, written.end))
            tickers = sorted({key[0] for key in found})
        self.log(f"🧱 {node.target}: the cascade stopped after {SELF_REACH_ROUNDS} rounds; "
                 "what is left stays stale for the next run")
        return ranges

    def _manual_pieces(self, node, inputs, manual) -> List[Key]:
        start, end, tickers = manual
        where = f"period_end >= {date_literal(start)} AND period_start <= {date_literal(end)}"
        if tickers:
            where += f" AND ticker IN ({_in_list(tickers)})"
        rows = query_staleness(self.client, node, inputs, self.settings, restrict=where, all_rows=True)
        return [tuple(row[:3]) for row in rows]

    def _chunks(self, node: Node, keys: Sequence[Key]) -> List[Chunk]:
        chunk_days = self.pop._get_chunk_size_for_transform(node.spec)
        scoped_days = self.pop._scoped_chunk_days(node.spec, chunk_days or 0) if node.scoped else None
        return plan_chunks(
            node, keys, self.effective, chunk_days=chunk_days, scoped_days=scoped_days,
            ticker_batch=self.pop.SCOPED_TICKER_BATCH,
        )

    def _build_chunk(self, node: Node, inputs: Sequence[SourceInput], chunk: Chunk) -> Chunk:
        """One chunk in rule 7's order: inputs, rows, dropped keys, fingerprints, state."""
        # 1. The input fingerprints, read before the computation.
        restrict = chunk_restrict(chunk) if node.ranged else None
        rows = query_staleness(self.client, node, inputs, self.settings, restrict=restrict,
                               all_rows=True, orphans=False)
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
        if node.gated and not node.snapshot:
            # The view writes only rows its target lacks or holds older than their source, and
            # the key delete below would then remove the rows it skipped. Its chunk's state rows
            # go first, so that a stop from here on leaves the pieces new, then its rows.
            where = chunk_restrict(chunk) if node.ranged else "1"
            self.client.command(
                f"DELETE FROM build_state WHERE `table` = {quote_string(node.target)} "
                f"AND kind = {quote_string(node.kind)} AND {where}"
            )
            self.client.command(f"DELETE FROM {quote_identifier(node.target)} WHERE {chunk_rows(node, chunk)}")
        # 2. The rows, through the view.
        self._hook("insert", node, chunk)
        self.pop._chunk_scope = list(chunk.tickers) if chunk.tickers is not None else None
        try:
            if node.ranged:
                ok = self.pop._execute_transform_for_chunk_with_recovery(
                    node.spec, chunk.start.isoformat(), chunk.end.isoformat(),
                    (chunk.end - chunk.start).days + 1, merge_table=node.target, force_refresh=True,
                )
            else:
                # A view without date parameters writes its whole target in one INSERT. It is not
                # split. After a memory failure the populator runs it again only when the copies
                # cannot stay: a ReplacingMergeTree target replaces them, and other targets first
                # lose the rows this run's build_id wrote. A stop leaves the pieces stale and the
                # next run inserts again under its own build_id.
                ok = self.pop._execute_transform_without_params(node.spec)
        finally:
            self.pop._chunk_scope = None
        if not ok:
            raise RuntimeError(f"{node.target}: chunk {chunk.start} to {chunk.end} failed")
        # 3. Keys the chunk no longer produces: every row in its range this run did not write.
        self._hook("delete", node, chunk)
        if node.snapshot:
            # The view wrote only a date with no snapshot yet; earlier runs' rows are the record.
            self._check_snapshot(node, chunk)
        elif node.has_build_id:
            self.client.command(
                f"DELETE FROM {quote_identifier(node.target)} WHERE {chunk_rows(node, chunk)} "
                f"AND {BUILD_ID_COLUMN} != {int(self.build_id)}"
            )
        # 4. Fingerprints of what was stored, from the first piece this run wrote into: a view
        # may write rows dated before the chunk (a weekly row dated on its week's Monday).
        self._hook("fingerprint", node, chunk)
        written = self._written_range(node, chunk)
        if written.start < chunk.start:
            # The earlier piece now holds rows of two runs: give the rest of it this run's
            # build_id, so its state row names the build of every row it covers (rule 7).
            # build_id is not fingerprinted; a stop here leaves this chunk stale, and the
            # rerun stamps the piece again.
            early = Chunk(written.start, chunk.start - timedelta(days=1), chunk.tickers)
            others = f"{chunk_rows(node, early)} AND {BUILD_ID_COLUMN} != {int(self.build_id)}"
            # Usually the previous chunk of this run wrote the piece: then there is nothing to stamp.
            count = self.client.query(
                f"SELECT count() FROM {quote_identifier(node.target)} WHERE {others}", settings=dict(self.settings)
            ).result_rows[0][0]
            if count:
                self.client.command(
                    f"ALTER TABLE {quote_identifier(node.target)} UPDATE {BUILD_ID_COLUMN} = {int(self.build_id)} "
                    f"WHERE {others}",
                    settings={"mutations_sync": 2},
                )
        stored = self._fingerprint(node, chunk_rows(node, written))
        extra = [key for key in stored if key not in recorded_inputs]
        if extra:
            for row in query_staleness(self.client, node, inputs, self.settings, keys=extra, all_rows=True):
                recorded_inputs[tuple(row[:3])] = dict(row[4])
        # 5. The state rows, in two inserts so that a test can stop between them.
        empty = self._empty_fp()
        empty_cols = {fpm.column_set_key(s): empty for s in node.column_sets}
        state = []
        for key in sorted(set(recorded_inputs) | set(stored)):
            fp, fp_cols = stored.get(key) or (empty, empty_cols)
            build = self.build_text if key in stored else ""
            state.append([node.target, node.kind, *key, fp, fp_cols, node.code_fp,
                          recorded_inputs.get(key, {}), build])
        half = len(state) // 2
        for part, batch in enumerate((state[:half], state[half:])):
            if part == 1:
                self._hook("state", node, chunk)
            if batch:
                self.client.insert("build_state", batch, column_names=STATE_COLUMNS)
        if node.lineage.self_reach and node.per_ticker:
            self._record_self_inputs(node, inputs, state)
        return written

    def _record_self_inputs(self, node: Node, inputs, state: List[list]) -> None:
        """Record, for each piece of the chunk, the previous piece the chunk itself just stored.

        Step 1 read every input before the computation, but the view computed each piece after
        the first from the rows the chunk wrote for the piece before it: that piece's new
        fingerprint is the input. Only that self input is replaced: the other inputs keep the
        fingerprints step 1 read, which are the rows the view actually read. The state rows whose
        self input differs are written again.
        """
        keys = [tuple(row[2:5]) for row in state]
        current = {
            tuple(row[:3]): dict(row[4])
            for row in query_staleness(self.client, node, inputs, self.settings, keys=keys,
                                       all_rows=True, orphans=False)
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

    def _written_range(self, node: Node, chunk: Chunk) -> Chunk:
        """The chunk, widened to the whole piece of any row this run wrote before its start."""
        if not node.ranged or not node.has_build_id:
            return chunk
        dc = quote_identifier(node.date_column)
        rows = self.client.query(
            f"SELECT min(toDate({dc})), count() FROM {quote_identifier(node.target)} "
            f"WHERE {chunk_rows(node, Chunk(chunk.start - timedelta(days=CHUNK_EARLY_DAYS), chunk.start - timedelta(days=1), chunk.tickers))} "
            f"AND {BUILD_ID_COLUMN} = {int(self.build_id)}",
            settings=dict(self.settings),
        ).result_rows[0]
        first, count = rows
        if not count:
            return chunk
        start = fpm.piece_period(first, self.effective)[0] if node.per_ticker else first
        self.log(f"🧱 {node.target}: the chunk from {chunk.start} also wrote rows from {first}")
        return Chunk(start, chunk.end, chunk.tickers)

    def _delete_orphans(self, node: Node, orphans: Sequence[Key]) -> List[Tuple[date, date]]:
        """Delete orphan pieces' rows, then their state rows and any state row they overlap."""
        ranges, data, state = [], [], []
        for ticker, start, end in orphans:
            if node.kind == "table":
                data.append("1")
            else:
                cond = f"{quote_identifier(node.date_column)} BETWEEN {date_literal(start)} AND {date_literal(end)}"
                if node.per_ticker:
                    cond = f"toString(`ticker`) = {quote_string(ticker)} AND {cond}"
                data.append(cond)
            state.append(
                f"`table` = {quote_string(node.target)} AND kind = {quote_string(node.kind)} AND "
                f"ticker = {quote_string(ticker)} AND period_end >= {date_literal(start)} "
                f"AND period_start <= {date_literal(end)}"
            )
            ranges.append((start, end))
        if not node.snapshot:  # a snapshot's rows outlive their pieces (SNAPSHOT_TABLES)
            delete_where(self.client, node.target, sorted(set(data)))
        delete_where(self.client, "build_state", state)
        if node.snapshot:
            self.log(f"🧹 {node.target}: deleted the build state of {len(orphans):,} orphan piece(s); "
                     "its rows are kept (snapshot)")
        else:
            self.log(f"🧹 {node.target}: deleted {len(orphans):,} orphan piece(s)")
        return ranges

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
        first, last, count = self.client.query(
            f"SELECT min(toDate({dc})), max(toDate({dc})), count() FROM {quote_identifier(node.target)}",
            settings=dict(self.settings),
        ).result_rows[0]
        if count:
            ranges = [(max(lo, first), min(hi, last)) for lo, hi in ranges if lo <= last and hi >= first]
        else:
            ranges = []
        missing = [row[0] for row in self.client.query(
            f"SELECT DISTINCT toDate({dc}) AS d FROM {quote_identifier(node.target)} "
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
                removed = [k for k in stored if k not in fresh]
                if removed:
                    fpm._delete_pieces(self.client, node.target, "date", removed)

    # -- rollover (rule 11) --

    def all_current(self) -> bool:
        for node in self.nodes:
            stale = find_stale(self.client, node, self._inputs(node), self.settings)
            if stale.causes or stale.orphans:
                self.log(f"🗓️ Rollover waits: {node.target} has {summarise(stale.counts())}")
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
        months = list(fpm._stored_pieces(
            self.client, node.target, "ticker_period",
            f"period_start >= {date_literal(first)} AND period_end <= {date_literal(last)} "
            "AND dateDiff('day', period_start, period_end) < 31",
        ))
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
            fpm._delete_pieces(self.client, node.target, "ticker_period", months)

    def _rewrite_inputs(self, node: Node) -> None:
        """Rewrite the recorded inputs of a node's pieces from the merged keys, keeping the rest."""
        sql = staleness_sql(node, self._inputs(node), all_rows=True, orphans=False)
        self.client.command(
            "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, "
            "code_fp, input_fp, build_id) "
            f"SELECT {quote_string(node.target)}, {quote_string(node.kind)}, q.ticker, q.period_start, "
            "q.period_end, r.fp, r.fp_cols, r.code_fp, q.inputs, r.build_id "
            f"FROM ({sql}) AS q INNER JOIN (SELECT ticker, period_start, period_end, fp, fp_cols, code_fp, "
            f"input_fp, build_id {_state(node.target, node.kind)}) AS r "
            "USING (ticker, period_start, period_end) WHERE r.input_fp != q.inputs",
            settings={**dict(self.settings), **QUERY_SETTINGS},
        )
