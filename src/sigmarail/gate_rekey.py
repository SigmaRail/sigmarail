"""The one-off re-key of gate readers' code hashes (ADR 0135 rule 12, ADR 0068 rule 5).

Rule 12 changed what a gate reader's code hash takes from the gate's schema file: the
definition and the mapping seed, no longer the whole file. No row changed, so one re-key
replaces the old hash with the new in ``build_state`` instead of a full rebuild. The Lead
runs it once on staging, with the nightly stopped: ``python -m sigmarail.gate_rekey --copy <table>``.

It moves only rows whose recorded hash equals the old hash exactly, and refuses, writing
nothing, when any precondition of rule 12 fails.

One precondition is that every row it moves was built by a run that started after the newest load
of ``actions``, ``tickers`` and ``security_type_map``, the tables the gate reads. So the gate the
row was built through is the gate as it stands.

A moved row with no shell-day entry (code before rule 11 recorded none) takes the one a populate
would record now. The entry means "built with these shell days in effect", not "this SQL drops
every shell day": the same SQL on the same gate is what a rebuild would run. Every other input
entry is copied as it was, so a piece that is new, an orphan or stale by another input stays so;
it is reported, and the next populate rebuilds it.

Two more preconditions keep the order of rule 12. The schema of rule 12 is loaded: the gate is a
stored table with its definition beside it, which the ``--rebuild`` of the two restated tables
does. And a copy of ``build_state``, named on the command line, is a stored table of its shape
that holds every row the re-key would move, as it is. Replacing ``build_state``'s contents with
the copy's (:func:`restore_sql`) undoes the re-key, at the cost of a rebuild; inserting the copy's
rows back would not, as the moved rows are newer.

``screener_price_tech_daily`` is the one table moved though its SQL changed since: rule 6 gives
``unknown`` to a row with no dated category. It is moved only when no stored row would change.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from dataclasses import dataclass
from datetime import date
from typing import Callable, List, Optional

from sigmarail import fingerprints, lineage, ticker_gate
from sigmarail.sql_script import normalise_sql

logger = logging.getLogger(__name__)

#: The commit whose gate file the old hashes were made from.
OLD_GATE_COMMIT = "1c234724"

#: ``src/sigmarail/sql/schema/011-schema-admitted_tickers.sql`` as it stood at OLD_GATE_COMMIT,
#: byte for byte: the text a gate reader's code hash included before rule 12.
OLD_GATE_FILE = r"""-- The ticker gate (ADR 0135). Every derived table takes its tickers from `admitted_tickers`.
--
-- security_type_map names every vendor `category` (ADR 0021) and the one `siccode` rule, by
-- mapping version (ADR 0016 rule 1). The newest version is the one in force; a new vendor
-- category is a new version, never an edit of an old one. A blank category, or one the newest
-- version does not name, falls to its fallback row (ADR 0135 rule 5).
CREATE TABLE IF NOT EXISTS security_type_map
(
    `mapping_version` UInt16 COMMENT 'Mapping version; the newest one is in force (ADR 0016 rule 1).',
    `match_on` LowCardinality(String) COMMENT 'What the row matches: category (tickers.category), siccode (tickers.siccode, compared as a number) or fallback (any category the version does not name, or a blank one).',
    `value` String COMMENT 'The category or siccode matched; empty on the fallback row.',
    `security_type` LowCardinality(String) COMMENT 'The security type the row gives.',
    `admitted` UInt8 COMMENT '1 when derived tables keep the type, 0 when the gate holds it out (ADR 0135).',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written.'
)
ENGINE = ReplacingMergeTree(lastupdated)
ORDER BY (mapping_version, match_on, value)
SETTINGS index_granularity = 8192
COMMENT 'Vendor category and siccode to security type, by mapping version, and whether derived tables keep the type (ADR 0016, ADR 0135).';

-- Mapping version 2 (ADR 0135 rules 2, 3 and 5). Written once: the schema load runs this on
-- every apply, and it inserts nothing when version 2 exists.
INSERT INTO security_type_map (mapping_version, match_on, value, security_type, admitted)
SELECT 2, match_on, value, security_type, admitted
FROM values(
    'match_on String, value String, security_type String, admitted UInt8',
    ('category', 'Domestic Common Stock', 'common_stock', 1),
    ('category', 'Domestic Common Stock Primary Class', 'common_stock', 1),
    ('category', 'Domestic Common Stock Secondary Class', 'common_stock', 1),
    ('category', 'Canadian Common Stock', 'common_stock', 1),
    ('category', 'Canadian Common Stock Primary Class', 'common_stock', 1),
    ('category', 'Canadian Common Stock Secondary Class', 'common_stock', 1),
    ('category', 'ADR Common Stock', 'adr', 1),
    ('category', 'ADR Common Stock Primary Class', 'adr', 1),
    ('category', 'ADR Common Stock Secondary Class', 'adr', 1),
    ('category', 'ETF', 'etf', 1),
    ('category', 'ETMF', 'etf', 1),
    ('category', 'ETN', 'etn', 1),
    ('category', 'CEF', 'cef', 1),
    ('category', 'IDX', 'index', 1),
    ('category', 'UNIT', 'unit', 1),
    ('category', 'MF', 'other', 1),
    ('category', 'ETD', 'etd', 0),
    ('category', 'Domestic Preferred Stock', 'preferred', 0),
    ('category', 'ADR Preferred Stock', 'preferred', 0),
    ('category', 'CEF Preferred', 'preferred', 0),
    ('category', 'Canadian Preferred Stock', 'preferred', 0),
    ('category', 'Domestic Common Stock Warrant', 'warrant', 0),
    ('category', 'ADR Common Stock Warrant', 'warrant', 0),
    ('category', 'Canadian Common Stock Warrant', 'warrant', 0),
    ('category', 'CEF Warrant', 'warrant', 0),
    ('siccode', '6770', 'blank_check', 0),
    ('fallback', '', 'unknown', 0)
)
WHERE (SELECT count() FROM security_type_map WHERE mapping_version = 2) = 0;

-- The gate (ADR 0135 rule 1): the ticker-list rows of the price tables, admitted types only,
-- with each ticker's security_type and its shell window. A reader joins on ticker and drops
-- rows dated in [shell_from, admitted_from); both are NULL for a ticker with no window.
--
-- Shell window (rule 3): the merger date is the ticker's first `spacmerger` action; failing
-- that, its first `tickerchangefrom` after its first unit split (a same-day `tickerchangefrom`
-- a unit symbol, base || 'U' or base || '.U', and `tickerchangeto` the base) and within 1,100
-- days of it. The window runs from its latest `listed` action on or before the merger date to
-- the day before. No `listed` row, no window.
DROP VIEW IF EXISTS admitted_tickers;

CREATE VIEW IF NOT EXISTS admitted_tickers AS
WITH
map AS (
    SELECT match_on, value, security_type, admitted
    FROM security_type_map FINAL
    WHERE mapping_version = (SELECT max(mapping_version) FROM security_type_map)
),
merger_by_action AS (
    SELECT ticker, min(date) AS merger_date
    FROM actions FINAL
    WHERE action = 'spacmerger'
    GROUP BY ticker
),
unit_split AS (
    SELECT f.ticker AS ticker, min(f.date) AS split_date
    FROM (SELECT ticker, date, contraticker FROM actions FINAL WHERE action = 'tickerchangefrom') AS f
    INNER JOIN (SELECT ticker, date, contraticker FROM actions FINAL WHERE action = 'tickerchangeto') AS b
        ON b.ticker = f.ticker AND b.date = f.date
    WHERE f.contraticker IN (concat(b.contraticker, 'U'), concat(b.contraticker, '.U'))
    GROUP BY f.ticker
),
merger_by_split AS (
    SELECT s.ticker AS ticker, min(c.date) AS merger_date
    FROM unit_split AS s
    INNER JOIN (SELECT ticker, date FROM actions FINAL WHERE action = 'tickerchangefrom') AS c
        ON c.ticker = s.ticker
    WHERE c.date > s.split_date AND c.date <= s.split_date + 1100
    GROUP BY s.ticker
),
merger AS (
    SELECT
        if(a.ticker != '', a.ticker, s.ticker) AS ticker,
        if(a.ticker != '', a.merger_date, s.merger_date) AS merger_date
    FROM merger_by_split AS s
    FULL OUTER JOIN merger_by_action AS a ON a.ticker = s.ticker
),
shell_window AS (
    SELECT m.ticker AS ticker, max(l.date) AS shell_from, any(m.merger_date) AS admitted_from
    FROM merger AS m
    INNER JOIN (SELECT ticker, date FROM actions FINAL WHERE action = 'listed') AS l
        ON l.ticker = m.ticker
    WHERE l.date <= m.merger_date
    GROUP BY m.ticker
),
typed AS (
    SELECT
        t.*,
        multiIf(
            sic.security_type != '', sic.security_type,
            cat.security_type != '', cat.security_type,
            (SELECT any(security_type) FROM map WHERE match_on = 'fallback')
        ) AS security_type,
        multiIf(
            sic.security_type != '', sic.admitted,
            cat.security_type != '', cat.admitted,
            (SELECT any(admitted) FROM map WHERE match_on = 'fallback')
        ) AS admitted
    FROM (SELECT * FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds')) AS t
    LEFT JOIN (SELECT value, security_type, admitted FROM map WHERE match_on = 'category') AS cat
        ON cat.value = t.category
    LEFT JOIN (
        SELECT toFloat64(value) AS siccode_number, security_type, admitted FROM map WHERE match_on = 'siccode'
    ) AS sic
        ON sic.siccode_number = toFloat64OrZero(t.siccode)
)
SELECT
    typed.* EXCEPT (admitted),
    if(w.ticker = '', CAST(NULL, 'Nullable(Date)'), CAST(w.shell_from, 'Nullable(Date)')) AS shell_from,
    if(w.ticker = '', CAST(NULL, 'Nullable(Date)'), CAST(w.admitted_from, 'Nullable(Date)')) AS admitted_from
FROM typed
LEFT JOIN shell_window AS w ON w.ticker = typed.ticker
WHERE typed.admitted = 1;
"""


SCREENER = "screener_price_tech_daily"

#: The one change to the screener's SQL since OLD_GATE_COMMIT (rule 6), as normalised text: now, then.
SCREENER_TYPE_NOW = ("multiIf( c.category = '', 'unknown', stc.admitted = 1, stc.security_type, "
                     "t.security_type ) AS security_type")
SCREENER_TYPE_THEN = "if(stc.admitted = 1, stc.security_type, t.security_type) AS security_type"

#: The screener's code hash at OLD_GATE_COMMIT: its SQL there with OLD_GATE_FILE.
OLD_SCREENER_CODE_FP = 9988442051097609217

#: The stored rows the new SQL gives another type: no dated category, and not already ``unknown``.
SCREENER_CHANGED_ROWS_SQL = f"SELECT count() FROM {SCREENER} FINAL WHERE category = '' AND security_type != 'unknown'"

#: The tables the gate's definition reads: a load of any can change who is admitted or a shell window.
GATE_SOURCES = ("actions", "tickers", "security_type_map")


class RekeyRefused(RuntimeError):
    """A precondition of the re-key failed: nothing was written to ``build_state``."""


@dataclass(frozen=True)
class TableCount:
    """One gate reader's ``build_state`` rows: rewritten, already at the new hash, left."""

    table: str
    rewritten: int
    already: int
    left: int

    def line(self) -> str:
        return (f"{self.table}: {self.rewritten:,} rewritten, {self.already:,} already at the new hash, "
                f"{self.left:,} left at another hash")


def old_code_fingerprint(body: str) -> int:
    """A gate reader's code hash as it was before rule 12: its SQL with the whole old gate file."""
    return lineage.hash_sql(normalise_sql(f"{body}\n{OLD_GATE_FILE}"))


def old_screener_body(body: str) -> Optional[str]:
    """The screener's SQL as it was at OLD_GATE_COMMIT, or None when ``body`` differs from it by
    more than the type rule, so its old hash is not known."""
    text = normalise_sql(body)
    if text.count(SCREENER_TYPE_NOW) != 1:
        return None
    old = text.replace(SCREENER_TYPE_NOW, SCREENER_TYPE_THEN)
    return old if old_code_fingerprint(old) == OLD_SCREENER_CODE_FP else None


def old_gate_statements() -> List[str]:
    """The old file's view and seeds, the view under the definition's name, as rule 12 hashes them."""
    return ticker_gate.gate_statements(OLD_GATE_FILE, view=ticker_gate.GATE_VIEW)


def _same_definition_and_seed() -> Optional[str]:
    old = old_gate_statements()
    new = ticker_gate.gate_statements(ticker_gate.GATE_SCHEMA_FILE.read_text(encoding="utf-8"))
    if old == new:
        return None
    return (f"the gate file's definition or mapping seed differs from the file at {OLD_GATE_COMMIT}: "
            "its readers' rows are stale by changed SQL, and a populate rebuilds them")


def _schema_not_loaded(client) -> Optional[str]:
    """None when the gate is a stored table with its definition beside it (rule 12)."""
    if ticker_gate.gate_is_stored(client):
        return None
    return (f"{ticker_gate.GATE_VIEW} is not a stored table with its definition beside it, so the "
            "schema of the stored gate is not loaded. Run --rebuild of ary_derived_restated and "
            "art_derived_restated first, which loads it")


#: How the copy is made, as the refusals say it.
COPY_HOW = "Make one with CREATE TABLE <name> AS build_state, then INSERT INTO <name> SELECT * FROM build_state"

def _shape(client, name: str) -> Optional[tuple]:
    """A table's engine, keys and columns, or None when this database has no such table."""
    table = client.query(
        "SELECT engine, sorting_key, partition_key FROM system.tables "
        f"WHERE database = currentDatabase() AND name = '{name}'").result_rows
    if not table:
        return None
    columns = client.query(
        "SELECT name, type FROM system.columns "
        f"WHERE database = currentDatabase() AND `table` = '{name}' ORDER BY position").result_rows
    return (*table[0], tuple(tuple(column) for column in columns))


def restore_sql(copy: str) -> str:
    """The statement that undoes a re-key: ``build_state``'s contents replaced by the copy's.

    Inserting the copy's rows back would do nothing: a moved row has a later ``built_at`` than the
    row it replaced, so it wins (ReplacingMergeTree). The copy keeps its rows.
    """
    return f"ALTER TABLE build_state REPLACE PARTITION tuple() FROM {copy}"


def _check_copy(client, copy: str) -> None:
    """Refuse unless ``copy`` is a stored table of build_state's shape, and not build_state.

    The shape (engine, keys and columns) is what lets :func:`restore_sql` put it back; a view over
    ``build_state`` would hold every row and keep none.
    """
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", copy or "") or copy == "build_state":
        raise RekeyRefused(f"{copy!r} does not name a copy of build_state. {COPY_HOW}")
    shape = _shape(client, copy)
    if shape is None:
        raise RekeyRefused(f"there is no table {copy}. {COPY_HOW}")
    if shape != _shape(client, "build_state"):
        raise RekeyRefused(
            f"{copy} ({shape[0]}) is not a stored table with build_state's engine, keys and columns, "
            f"so build_state could not be put back from it. {COPY_HOW}")


#: What makes a row of the copy the row as it is: its key, and everything the re-key copies unchanged.
COPY_COLUMNS = ("`table`", "kind", "ticker", "period_start", "period_end", "fp", "code_fp", "build_id",
                "toString(mapSort(fp_cols)) AS fp_cols_text", "toString(mapSort(input_fp)) AS input_fp_text")


def _not_in_copy(client, copy: str, table: str, code_fp: int, settings=None) -> int:
    """The table's rows at ``code_fp`` that ``copy`` does not hold as they are."""
    columns = ", ".join(COPY_COLUMNS)
    using = ", ".join(column.split(" AS ")[-1] for column in COPY_COLUMNS)
    return _count(client, f"""
        SELECT count()
        FROM (SELECT {columns} FROM build_state FINAL WHERE `table` = '{table}' AND code_fp = {code_fp}) AS r
        LEFT ANTI JOIN (SELECT {columns} FROM {copy} WHERE `table` = '{table}') AS c
        USING ({using})""", settings)


def _count(client, sql: str, settings=None) -> int:
    return int(client.query(sql, settings=dict(settings or {})).result_rows[0][0])


def _load_limit(client) -> tuple:
    """The first millisecond a run may have started in, to have read all the gate reads, and why.

    From the active parts of GATE_SOURCES: every insert or mutation makes a new part, so the
    newest part's time is never before the newest load. A merge moves it later, which can only
    refuse a row that was fine. It is not read from ``build_state``, whose source rows are written
    when a run fingerprints the table: a load since then does not show. A part's time is in whole
    seconds, so the load's own second is excluded.

    The other two values name the tables whose newest part sets the limit, with its time: those a
    merge wrote, and those a load wrote. A load's part holds one block at level 0, or at level 1
    where the insert itself dropped replaced rows (``optimize_on_insert``, ReplacingMergeTree). A
    merged part holds several blocks or a higher level. It hides the times of the loads it holds,
    so a merge cannot be told from a load followed by a merge: the refusal stands, and its message
    says which it saw. When both were written in the newest second, the load is the one named.
    """
    newest = {table: (int(seconds), bool(load), str(when)) for table, seconds, load, when in client.query(
        "SELECT `table`, toUnixTimestamp(max(modification_time)) AS newest, "
        "maxIf(toUnixTimestamp(modification_time), min_block_number = max_block_number AND level <= 1) = newest, "
        "toString(max(modification_time)) FROM system.parts "
        f"WHERE database = currentDatabase() AND `table` IN {GATE_SOURCES} AND active GROUP BY `table`").result_rows}
    for table in GATE_SOURCES:
        if table not in newest:
            raise RekeyRefused(f"{table} has no rows, so the time of its newest load is not known")
    last = max(seconds for seconds, _, _ in newest.values())
    merged = [f"{table} at {when}" for table, (seconds, load, when) in newest.items() if seconds == last and not load]
    loaded = [f"{table} at {when}" for table, (seconds, load, when) in newest.items() if seconds == last and load]
    return (last + 1) * 1000, merged, loaded


def _load_refusal(early: dict, merged: list, loaded: list) -> str:
    tables = ", ".join(f"{table} ({n:,} pieces)" for table, n in early.items() if n)
    said = f"These pieces were built by a run that started before the newest part of a table the ticker gate reads: {tables}. "
    if loaded:
        return (said + f"That part is a load ({', '.join(loaded)}), so the ticker gate may have changed since. "
                "Rebuild these tables with --rebuild first")
    return (said + f"That part was written by a background merge ({', '.join(merged)}), which hides the time of the "
            "loads it holds, so a load since the build cannot be ruled out. A rebuild is not the first step: see "
            "whether a load of actions, tickers or security_type_map ran since the build (the loader's log, or "
            "system.part_log). If one ran, rebuild these tables with --rebuild. If none ran, the tables are right as "
            "they are, and this check cannot pass until it is changed: report it instead of rebuilding")


def _built_before(client, table: str, code_fp: int, limit: int, settings=None) -> int:
    """The table's rows at ``code_fp`` whose run started before ``limit`` (milliseconds).

    ``build_id`` holds the run's start (``build_id.new_build_id``). ``built_at`` is later than
    the rows it records, so it would miss a load during the run. A later run that gives an
    earlier run's rows its own ``build_id`` (the year merge, and the rest of a piece a chunk wrote
    into) records them as its own, and nothing in ``build_state`` tells them apart: rule 12's
    order keeps a year rollover and any populate out of the time between a load and the re-key. An empty piece has no
    ``build_id``: its run is the last recorded one that started by its ``built_at``.
    """
    started = "toInt64(bitShiftRight(toUInt64OrZero(build_id), 20))"
    return _count(client, f"""
        SELECT countIf(if(p.build_id = '', r.started, p.started) < {limit})
        FROM (
            SELECT 1 AS k, build_id, {started} AS started, toUnixTimestamp64Milli(built_at) AS built
            FROM build_state FINAL WHERE `table` = '{table}' AND code_fp = {code_fp}
        ) AS p
        ASOF LEFT JOIN (
            SELECT DISTINCT 1 AS k, {started} AS started FROM build_state WHERE build_id != ''
        ) AS r ON r.k = p.k AND p.built >= r.started""", settings)


def _move_sql(client, node, was: int, kinds) -> str:
    """Writes the table's rows at hash ``was`` again at the node's hash, with their shell-day entry.

    The entry is the one the staleness query computes for the piece (``lineage.staleness_sql``), so
    it is what a populate would record. Only the pieces that query reads (``node.kind``) take one,
    and one already recorded is kept.
    """
    rows = f"FROM build_state FINAL WHERE `table` = '{node.target}' AND code_fp = {was}"
    gate = [i for i in lineage.source_inputs(client, node, kinds) if i.source == ticker_gate.GATE_VIEW]
    entries = lineage.staleness_sql(
        node, gate, all_rows=True,
        pieces=f"SELECT ticker, period_start, period_end {rows} AND kind = '{node.kind}'")
    name = f"'{ticker_gate.GATE_VIEW}'"
    return (
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, "
        "code_fp, input_fp, build_id, built_at) "
        "SELECT r.`table`, r.kind, r.ticker, r.period_start, r.period_end, r.fp, r.fp_cols, "
        f"{node.code_fp}, if(s.found = 0 OR mapContains(r.input_fp, {name}), r.input_fp, "
        f"mapUpdate(r.input_fp, CAST(map({name}, s.entry), 'Map(String, UInt64)'))), "
        "r.build_id, greatest(now64(3), addMilliseconds(r.built_at, 1)) "
        f"FROM (SELECT * {rows}) AS r LEFT JOIN ("
        f"SELECT '{node.kind}' AS kind, ticker, period_start, period_end, inputs[{name}] AS entry, 1 AS found "
        f"FROM ({entries})) AS s USING (kind, ticker, period_start, period_end)")


def rekey(populator, *, copy: str, log: Optional[Callable[[str], None]] = None) -> List[TableCount]:
    """Move every gate reader's rows at the old code hash to the new, with their shell days.

    ``populator`` is a :class:`sigmarail.populate.DataPopulator`: its client, transform specs,
    view bodies and populate lock are the ones a populate uses. ``copy`` names the copy of
    ``build_state`` taken before the re-key. Raises :class:`RekeyRefused`,
    or ``lineage.PopulateLockHeld``, having written nothing to ``build_state``.
    """
    log = log or (lambda line: (logger.info(line), print(line, flush=True)))
    with lineage.populate_lock(populator._lineage_lock_path()):
        client = populator.client
        problem = _same_definition_and_seed()
        problem = problem or _schema_not_loaded(client)
        if problem:
            raise RekeyRefused(problem)
        _check_copy(client, copy)
        specs = populator._get_transform_specs(None)
        bodies = populator._view_bodies()
        nodes = [node for node in lineage.build_nodes(client, specs, specs, bodies) if node.gated]
        sql = {node.target: bodies.get(node.spec.view_name) or node.spec.body for node in nodes}
        changed = 0
        if SCREENER in sql:
            sql[SCREENER] = old_screener_body(sql[SCREENER]) or sql[SCREENER]
            changed = _count(client, SCREENER_CHANGED_ROWS_SQL)
        old = {table: old_code_fingerprint(body) for table, body in sql.items()}
        moved = [node for node in nodes if not (node.target == SCREENER and changed)]
        reads = dict(lineage.QUERY_SETTINGS)
        missing = {node.target: _not_in_copy(client, copy, node.target, old[node.target], reads) for node in moved}
        if any(missing.values()):
            raise RekeyRefused(
                f"{copy} does not hold every row the re-key would move, as it is now: "
                + ", ".join(f"{table} ({n:,} pieces)" for table, n in missing.items() if n)
                + f". Copy build_state again first. {COPY_HOW}")
        limit, merged, loaded = _load_limit(client)
        early = {node.target: _built_before(client, node.target, old[node.target], limit, reads) for node in moved}
        if any(early.values()):
            raise RekeyRefused(_load_refusal(early, merged, loaded))
        ticker_gate.write_gate(client)
        differing = _count(client, ticker_gate.STORED_GATE_DIFFERENCE_SQL)
        if differing:
            raise RekeyRefused(f"the stored gate differs from its definition in {differing:,} rows after the write")
        message = ticker_gate.report_and_guard(client, {spec.target for spec in specs if spec.target}, write=False)
        if message:
            raise RekeyRefused(message)
        # Nothing below refuses: the shell days as a populate records them, then the rows.
        settings = {**populator._populate_query_settings(), **lineage.QUERY_SETTINGS}
        today = lineage.effective_today(client, getattr(populator, "_lineage_today", None) or date.today())
        fingerprints.record_shell_days(client, specs, today, settings=settings, log=log)
        kinds = lineage.table_kinds(client)
        log(f"Re-key of {len(nodes)} gate readers (ADR 0135 rule 12):")
        undo = (f"To undo it, replace build_state's contents with the copy's: {restore_sql(copy)}. "
                "Inserting the copy's rows back does nothing, as the moved rows are newer. After it every gated "
                "piece is stale by its hash, and the next populate rebuilds it.")
        log(f"The move starts. If it stops partway, run the re-key again to finish it. {undo}")
        results = []
        for node in nodes:
            was, now = old[node.target], node.code_fp
            table = f"`table` = '{node.target}'"
            rewritten = _count(client, f"SELECT count() FROM build_state FINAL WHERE {table} AND code_fp = {was}")
            already = _count(client, f"SELECT count() FROM build_state FINAL WHERE {table} AND code_fp = {now}")
            left = _count(client, f"SELECT count() FROM build_state FINAL WHERE {table} AND code_fp NOT IN ({was}, {now})")
            if node not in moved:
                log(f"  {node.target}: {changed:,} rows would take type unknown (rule 6), so it is not moved")
                rewritten, left = 0, left + rewritten
            elif rewritten:
                client.command(_move_sql(client, node, was, kinds), settings=settings)
            result = TableCount(node.target, rewritten, already, left)
            log("  " + result.line())
            results.append(result)
        log(f"The move is finished. {undo}")
        try:
            for node in nodes:
                stale = lineage.stale_counts(client, node, lineage.source_inputs(client, node, kinds), settings)
                if sum(stale.values()):
                    log(f"  {node.target}: {lineage.summarise(stale)}, left for the next populate")
        except Exception as error:  # the rows are moved: a failed report is not a failed move
            log(f"The move is finished and stands. Only the report of the pieces left for the next populate "
                f"failed ({type(error).__name__}: {error}). A populate with --plan gives that report; do not run "
                "the re-key again for it.")
        return results


def main(argv: Optional[List[str]] = None) -> int:
    from sigmarail.populate import DataPopulator

    parser = argparse.ArgumentParser(prog="python -m sigmarail.gate_rekey", description=__doc__.splitlines()[0])
    parser.add_argument("--copy", required=True, metavar="TABLE",
                        help="the copy of build_state taken before this run; it must hold every row the re-key moves")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    try:
        rekey(DataPopulator(), copy=args.copy)
    except lineage.PopulateLockHeld as error:
        print(f"Not run: {error}", file=sys.stderr)
        return 75
    except RekeyRefused as error:
        print(f"Refused, nothing written to build_state: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
