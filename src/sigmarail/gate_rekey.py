"""The one-off re-key of gate readers' code hashes (ADR 0135 rule 12, ADR 0068 rule 5).

Rule 12 changed what a gate reader's code hash takes from the gate's schema file: the
definition and the mapping seed, no longer the whole file. No row changed, so one re-key
replaces the old hash with the new in ``build_state`` instead of a full rebuild. The Lead
runs it once on staging, with the nightly stopped: ``python -m sigmarail.gate_rekey``.

It writes ``code_fp`` only in rows whose recorded hash equals the old hash exactly, and
refuses, writing nothing, when any precondition of rule 12 fails.

One precondition is that every row it moves was built by a run that started after the newest load
of ``actions``. Code before rule 11 recorded no shell-day entry, and a missing entry reads as none,
so a load that shrinks a shell window would leave that window's rows missing with nothing stale.

A piece stale for another cause (new, an orphan, an input) does not stop it. The re-key moves
only the hash, so the piece stays stale for that cause; it is reported, and the next populate
rebuilds it.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import Callable, List, Optional

from sigmarail import lineage, ticker_gate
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


def _count(client, sql: str) -> int:
    return int(client.query(sql).result_rows[0][0])


def _load_limit(client) -> int:
    """The first millisecond a run may have started in, to have read all of ``actions``.

    From the table's active parts: every insert or mutation makes a new part, so the newest
    part's time is never before the newest load. A merge moves it later, which can only refuse
    a row that was fine. It is not read from ``build_state``, whose ``actions`` rows are written
    when a run fingerprints the table: a load since then does not show. A part's time is in whole
    seconds, so the load's own second is excluded.
    """
    ((parts, newest),) = client.query(
        "SELECT count(), toUnixTimestamp(max(modification_time)) FROM system.parts "
        "WHERE database = currentDatabase() AND `table` = 'actions' AND active").result_rows
    if not parts:
        raise RekeyRefused("actions has no rows, so the time of its newest load is not known")
    return (int(newest) + 1) * 1000


def _built_before(client, table: str, code_fp: int, limit: int) -> int:
    """The table's rows at ``code_fp`` whose run started before ``limit`` (milliseconds).

    ``build_id`` holds the run's start (``build_id.new_build_id``). ``built_at`` is later than
    the rows it records, so it would miss a load during the run. An empty piece has no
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
        ) AS r ON r.k = p.k AND p.built >= r.started""")


def rekey(populator, *, log: Optional[Callable[[str], None]] = None) -> List[TableCount]:
    """Replace the old code hash with the new in every gate reader's rows at the old hash.

    ``populator`` is a :class:`sigmarail.populate.DataPopulator`: its client, transform specs,
    view bodies and populate lock are the ones a populate uses. Raises :class:`RekeyRefused`,
    or ``lineage.PopulateLockHeld``, having written nothing to ``build_state``.
    """
    log = log or (lambda line: (logger.info(line), print(line, flush=True)))
    with lineage.populate_lock(populator._lineage_lock_path()):
        client = populator.client
        problem = _same_definition_and_seed()
        if problem:
            raise RekeyRefused(problem)
        specs = populator._get_transform_specs(None)
        bodies = populator._view_bodies()
        nodes = [node for node in lineage.build_nodes(client, specs, specs, bodies) if node.gated]
        old = {node.target: old_code_fingerprint(bodies.get(node.spec.view_name) or node.spec.body) for node in nodes}
        kinds = lineage.table_kinds(client)
        limit = _load_limit(client)
        early = {node.target: _built_before(client, node.target, old[node.target], limit) for node in nodes}
        if any(early.values()):
            raise RekeyRefused(
                "built before the newest load of actions, so a shell window may have changed since: "
                + ", ".join(f"{table} ({n:,} pieces)" for table, n in early.items() if n)
                + ". Rebuild these tables with --rebuild first")
        ticker_gate.write_gate(client)
        differing = _count(client, ticker_gate.STORED_GATE_DIFFERENCE_SQL)
        if differing:
            raise RekeyRefused(f"the stored gate differs from its definition in {differing:,} rows after the write")
        message = ticker_gate.report_and_guard(client, {spec.target for spec in specs if spec.target}, write=False)
        if message:
            raise RekeyRefused(message)
        log(f"Re-key of {len(nodes)} gate readers (ADR 0135 rule 12):")
        results = []
        for node in nodes:
            was, now = old[node.target], node.code_fp
            table = f"`table` = '{node.target}'"
            rewritten = _count(client, f"SELECT count() FROM build_state FINAL WHERE {table} AND code_fp = {was}")
            already = _count(client, f"SELECT count() FROM build_state FINAL WHERE {table} AND code_fp = {now}")
            left = _count(client, f"SELECT count() FROM build_state FINAL WHERE {table} AND code_fp NOT IN ({was}, {now})")
            if rewritten:
                client.command(
                    "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, "
                    "code_fp, input_fp, build_id, built_at) "
                    "SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, "
                    f"{now}, input_fp, build_id, greatest(now64(3), addMilliseconds(built_at, 1)) "
                    f"FROM build_state FINAL WHERE {table} AND code_fp = {was}")
            result = TableCount(node.target, rewritten, already, left)
            log("  " + result.line())
            results.append(result)
        for node in nodes:
            stale = lineage.stale_counts(client, node, lineage.source_inputs(client, node, kinds))
            if sum(stale.values()):
                log(f"  {node.target}: {lineage.summarise(stale)}, left for the next populate")
        return results


def main() -> int:
    from sigmarail.populate import DataPopulator

    logging.basicConfig(level=logging.INFO)
    try:
        rekey(DataPopulator())
    except lineage.PopulateLockHeld as error:
        print(f"Not run: {error}", file=sys.stderr)
        return 75
    except RekeyRefused as error:
        print(f"Refused, nothing written: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
