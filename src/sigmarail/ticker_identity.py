"""Which security each stored vendor row belongs to: a report that changes nothing (ADR 0142, step 1).

Only TICKERS carries ``permaticker``. This module works out, in one query and with nothing stored,
which security held each ticker over which dates (``identity_sql``), from the ticker list, the
renames ACTIONS records and the vendor's numbered keys. The command then reads each of the nine
vendor tables and counts what ADR 0142 rule 4 says of every row:

- ``one_owner``: one known security could own it;
- ``proven_backup``, ``proven_stamp``: more than one could, and a rename backup or the vendor's
  stamp says which;
- ``two_could_own``: more than one could, and nothing says which;
- ``proofs_disagree``: the backup and the stamp name different securities;
- ``no_owner``: no known security could own it;
- ``placeholder``: it is already stored under an ``UNKNOWN:`` name (ADR 0145).

An owner that isn't proven is never guessed: those rows are counted as unmatched, and the report
says how many unbroken runs they would form (rule 5). Where a delisted security's prices carry on
after its last price in TICKERS, its life ends with them (rule 4): the report works those out first,
from the stored rows, afresh on every run (``carried_on_sql``). The rename tests of rule 6 are not repeated
here; ``sigmarail-price-renames`` and ``sigmarail-fundamentals-renames`` report them.

The command cannot write: every query carries ClickHouse's ``readonly`` setting, so the server
refuses a write, and the client it uses has no write call. Each table is read in pieces, a share
of its tickers at a time, under a memory limit below the server's own.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sigmarail.fundamentals_renames import (
    ALWAYS,
    COMPANY_LISTS,
    COVERED_TABLES,
    LATE_DAYS,
    NEVER,
    NUMBERED_KEY,
    REFUSED,
    RENAMES_PER_BATCH,
    START_MARGIN_YEARS,
    Candidate,
    FundamentalsRenamer,
    FundamentalsResult,
    hold_steps,
    owners_sql,
)
from sigmarail.price_reassign import PLACEHOLDER
from sigmarail.price_renames import PRICE_TABLES, PriceRenamer, ReadOnlyClient, is_memory_limit_error

#: A gap in a ticker's price rows longer than this ends a run (ADR 0142 rules 4 and 5).
GAP_DAYS = 10
#: A carry-on's first price is within this many times, either way, of the one before it (rule 4, **Life**).
MOST_MOVE = 10
#: The gap rule 5 proposes for the fundamentals tables, enough to bridge a quarter. The owner has not answered yet.
PROPOSED_GAP_DAYS = 100
#: Gaps the report counts runs of unmatched rows at: rule 5's for prices, the one it proposes for the
#: fundamentals tables, and one that bridges a year.
RUN_GAPS = (GAP_DAYS, PROPOSED_GAP_DAYS, 400)
#: Bytes one query may use. The server stops a query at about 1.86 GiB.
MEMORY_LIMIT = 1_500_000_000
#: Threads one query may use. Each holds its own part of the names and their holders, so the server's own
#: number (12 on staging) can put a piece of ``daily`` over ``MEMORY_LIMIT``.
THREADS = 2
PIECES = 32
EXAMPLES = 5
#: The most holders of one name the report works with. A name with more is listed and its rows
#: are counted as not worked out, so no query grows with the square of a name's holders.
MOST_HOLDERS = 64
#: The most refused renames one query is told of; they travel as one parameter. A piece is told only of
#: those its own tickers need. Where one piece needs more, none is applied to the table and the report says so.
MOST_REFUSED = 1000
#: Refused renames the text report lists for one check; the JSON has them all.
REFUSED_SHOWN = 20
#: Names and holders the JSON lists in full; a longer list is cut here, in ticker order, and the text says so.
MOST_SPANS = 200_000
#: What each fundamentals refusal was decided on. The check refuses the whole rename, for every table it covers.
DECIDED_ON = {
    "no_shared_period": "sf1", "values_disagree": "sf1",
    "company_not_listed": "actions and tickers", "old_symbol_shared": "actions and tickers",
    "old_rows_unexplained": "the tables the check covers, together",
    "later_rename_applied": "fundamentals_rename_log",
    "later_step_refused": "a later rename of the same company",
    "waits_for_step": "an earlier rename of the same company",
}
RULE_6 = "Rule 6: rows under the old name of a refused rename get a placeholder name."
UNCOUNTED = "refused_rename is too low, and the other outcomes (the proven ones included) too high, by the same rows"

OUTCOMES = (
    "one_owner", "one_owner_life_unknown", "proven_backup", "proven_stamp", "refused_rename", "two_could_own",
    "proofs_disagree", "no_owner", "not_worked_out", "placeholder",
)
#: Rows a known security receives at the re-key.
OWNED = ("one_owner", "one_owner_life_unknown", "proven_backup", "proven_stamp")
UNMATCHED = ("two_could_own", "proofs_disagree", "no_owner")
#: Rows that get a placeholder name: the unmatched ones and a refused rename's (rules 5 and 6).
TO_PLACEHOLDER = (*UNMATCHED, "refused_rename")

RENAME, TICKERS, NUMBERED = "rename", "tickers", "numbered_key"


@dataclass(frozen=True)
class VendorTable:
    name: str
    #: Its key after ``ticker``.
    key: Tuple[str, ...]
    #: Prices and valuation: a life runs from the first to the last price. Otherwise a fundamentals table.
    prices: bool
    #: It has ``lastupdated``.
    stamped: bool
    backup: str
    log: str
    #: The backup and log hold several tables' rows, told apart by ``source_table``.
    shared_backup: bool = False


def _tables() -> Tuple[VendorTable, ...]:
    found = [
        VendorTable(name, ("date",), True, True, "price_history_backup", "price_rename_log", shared_backup=True)
        for name in PRICE_TABLES
    ]
    for covered in COVERED_TABLES:
        found.append(VendorTable(
            covered.name, tuple(covered.key), covered.name in ("daily", "metrics"),
            covered.name in ("sf1", "daily", "metrics"), covered.backup, "fundamentals_rename_log",
        ))
    return tuple(found)


TABLES = _tables()
TABLE_NAMES = tuple(t.name for t in TABLES)


def identity_ctes() -> str:
    """``owners_sql`` with two more parts: ``lives`` and ``spans``. It needs the parameter ``today``.

    ``lives`` has one row per security: its first price (``first_price``), the day its fundamentals
    can start (``first_fund``: two years before its first price or quarter, a fund at its first
    price), that first price or quarter itself (``recorded``), its last price if it is delisted
    (``last``), and the last day it is known to have been alive if it is delisted (``alive``: that last
    price, or its last quarter where TICKERS has no last price). An unknown start is 1970-01-01 and an
    unknown or open end 2149-06-06.

    ``spans`` has one row per security (``p``), name (``s``) and the day it gave the name up
    (``held_to``, not included; open is 2149-06-06). ``held_from`` is the day a rename gave it the
    name, or 1970-01-01 where none is recorded. A rename gives the symbol taken that day, which can
    differ from the ticker it is filed under (``n``). ``p`` is empty where a rename's company is not
    known: somebody held the name, and nobody can say who. A rename whose name taken can't be read
    leaves such a holder under every name it may have given (``perhaps``).
    """
    never, always = NEVER, ALWAYS
    return f"""{owners_sql()},
lives AS (
    SELECT p, coalesce(min(fp), {always}) AS first_price, coalesce(min(ff), {always}) AS first_fund,
           if(min(gone), coalesce(max(lp), {never}), {never}) AS last, coalesce(min(fr), {always}) AS recorded,
           if(min(gone), coalesce(max(lp), max(lq), {never}), {never}) AS alive
    FROM (
        SELECT toString(permaticker) AS p, toDateOrNull(toString(firstpricedate)) AS fp,
               toDateOrNull(toString(firstquarter)) AS fq, toDateOrNull(toString(lastpricedate)) AS lp,
               toDateOrNull(toString(lastquarter)) AS lq,
               toString(isdelisted) = 'Y' AS gone,
               if(`table` IN ('SFP', 'funds'), fp, coalesce(least(fp, fq), fp, fq)) AS fr,
               if(`table` IN ('SFP', 'funds'), fp,
                  subtractYears(coalesce(least(fp, fq), fp, fq), {START_MARGIN_YEARS})) AS ff
        FROM (SELECT * FROM tickers FINAL WHERE `table` IN ({COMPANY_LISTS})) AS t
        WHERE ticker != '' AND permaticker != ''
    ) GROUP BY p
),
spans AS (
    SELECT p, s, max(f) AS held_from, t AS held_to, max(e = '{TICKERS}') AS current,
           if(max(e = '{RENAME}') AND t != {never}, t, {never}) AS gave_up,
           arrayStringConcat(arraySort(groupUniqArray(e)), '+') AS evidence
    FROM (
        SELECT p, s, {always} AS f, {never} AS t, '{TICKERS}' AS e FROM listed
        UNION ALL
        SELECT p, x.1 AS s, x.2 AS f, x.3 AS t, '{RENAME}' AS e
        FROM (
            SELECT c.p AS p, arrayJoin([
                (c.path[1].2, c.d, if(length(c.path) > 1, c.path[2].1, {never})), (c.o, {always}, c.d),
                -- The bare name of a numbered key: the key itself says so below when the security is known.
                (if(c.p = '' AND c.path[1].2 != c.took, c.took, ''), c.d, {never})
            ]) AS x
            FROM owned AS c
        ) WHERE s != ''
        UNION ALL
        SELECT '', arrayJoin(perhaps), d, {never}, '{RENAME}' FROM taken
        UNION ALL
        SELECT toString(permaticker), extract(toString(ticker), '{NUMBERED_KEY}'), {always},
               coalesce(max(toDateOrNull(toString(lastpricedate))) + 1, {never}), '{NUMBERED}'
        FROM (SELECT * FROM tickers FINAL WHERE `table` IN ({COMPANY_LISTS})) AS k
        WHERE permaticker != '' AND toString(isdelisted) = 'Y' AND match(toString(ticker), '{NUMBERED_KEY}')
        GROUP BY 1, 2
    ) GROUP BY p, s, t
)"""


def _carried(sql: str) -> str:
    """``sql`` joined, as ``e`` on ``s.p``, to the carry-ons the query is told of (``carried_on_sql``)."""
    return f"""{sql} LEFT JOIN (
        SELECT x.1 AS p, max(x.2) AS until
        FROM (SELECT arrayJoin(arrayZip({{carried_p:Array(String)}}, {{carried_to:Array(Date)}})) AS x) GROUP BY p
    ) AS e ON e.p = s.p"""


def identity_sql() -> str:
    """Which security held each ticker, and when: one row per ``permaticker``, ``ticker`` and span.

    ``held_from`` is NULL where no rename records the day the security took the name, ``held_to``
    (the first day it no longer held it) where it still holds it. ``evidence`` names what the row
    rests on: ``tickers`` (its name on the ticker list), ``rename`` (ACTIONS), ``numbered_key`` (a
    delisted security's key is the name with a number added; it held the name through its last price,
    or through the end of its carry-on). An empty ``permaticker`` is a holder ACTIONS shows and no list identifies.
    """
    return f"""{identity_ctes()}
SELECT s.p AS permaticker, s.s AS ticker, nullIf(s.held_from, {ALWAYS}) AS held_from,
       nullIf(if(s.evidence = '{NUMBERED}', greatest(s.held_to, e.until + 1), s.held_to), {NEVER}) AS held_to, s.evidence AS evidence
FROM {_carried("spans AS s")} ORDER BY ticker, held_to, permaticker"""


def conflicts_sql() -> str:
    """Tickers two securities held on one day. ADR 0142 rule 2 expects none.

    A span starts the day a rename gave the name, or at the security's first price, and ends before
    the day it gave the name up, or at its last price. ``kind`` is ``current`` where both are on
    the ticker list under the name today, ``overlap`` otherwise. Each name's spans are paired
    inside one array, so the work is bounded by ``MOST_HOLDERS``; a name with more spans is not
    paired here (``crowded_sql`` lists it).
    """
    never, always = NEVER, ALWAYS
    return f"""{identity_ctes()},
dated AS (
    SELECT s.p AS p, s.s AS s, s.current AS current, s.evidence AS evidence,
           if(s.held_from != {always}, s.held_from, l.first_price) AS day_from,
           least(s.held_to, if(l.last = {never}, {never}, l.last + 1)) AS day_to
    FROM spans AS s INNER JOIN lives AS l ON l.p = s.p
),
per AS (
    SELECT s, count() AS m, arraySort(groupArray({MOST_HOLDERS})((p, current, evidence, day_from, day_to))) AS h
    FROM dated GROUP BY s HAVING m > 1 AND m <= {MOST_HOLDERS}
)
SELECT ticker, a.1 AS permaticker, b.1 AS other_permaticker,
       if(a.2 AND b.2, 'current', 'overlap') AS kind,
       greatest(a.4, b.4) AS first_day, nullIf(least(a.5, b.5), {never}) - 1 AS last_day,
       a.3 AS evidence, b.3 AS other_evidence
FROM (
    SELECT s AS ticker, h[ij.1] AS a, h[ij.2] AS b
    FROM (
        SELECT s, h, arrayJoin(arrayFlatten(arrayMap(i -> arrayMap(j -> (i, j), range(i + 1, m + 1)), range(1, m + 1)))) AS ij
        FROM per
    )
)
WHERE a.1 < b.1 AND ((a.2 AND b.2) OR (a.4 != {always} AND b.4 != {always} AND a.4 < b.5 AND b.4 < a.5))
ORDER BY ticker, permaticker, other_permaticker, first_day"""


def crowded_sql() -> str:
    """Names with more spans than the report works with (``MOST_HOLDERS``): none is expected."""
    return f"""{identity_ctes()}
SELECT s AS ticker, count() AS spans FROM spans GROUP BY s HAVING spans > {MOST_HOLDERS} ORDER BY spans DESC, ticker"""


def unchecked_sql() -> str:
    """How many spans the conflict check can't place: no rename and no first price dates their start."""
    return f"""{identity_ctes()}
SELECT count() FROM spans AS s INNER JOIN lives AS l ON l.p = s.p
WHERE s.held_from = {ALWAYS} AND l.first_price = {ALWAYS}"""


def set_aside_sql() -> str:
    """Renames not given to today's holder of the ticker they are filed under: it started after them."""
    return f"""{identity_ctes()}
SELECT c.d AS rename_date, c.o AS old_ticker, c.n AS new_ticker, c.listed_p AS not_given_to,
       c.listed_as AS todays_name
FROM owned AS c WHERE c.early ORDER BY rename_date, old_ticker, new_ticker"""


def summary_sql() -> str:
    return f"""{identity_ctes()}
SELECT evidence, count() AS spans, uniqExactIf(p, p != '') AS securities, countIf(p = '') AS unidentified
FROM spans GROUP BY evidence ORDER BY evidence"""


def _backup_join(table: VendorTable) -> str:
    """Rows a rename moved to this name, where that rename is logged, or a reviewed list moved here."""
    keys = ", ".join(f"`{k}`" for k in table.key)
    on = " AND ".join(f"b.`{k}` = r.`{k}`" for k in table.key)
    source = f"source_table = '{table.name}' AND " if table.shared_backup else ""
    return f"""
        LEFT JOIN (
            SELECT toString(new_ticker) AS t, {keys}, max(rename_date) AS b_day,
                   argMax(toString(reason), rename_date) AS b_kind
            FROM {table.backup}
            WHERE {source}modulo(cityHash64(toString(new_ticker)), {{pieces:UInt32}}) = {{piece:UInt32}}
              AND (reason = 'reassigned' OR (reason = 'moved' AND (toString(ticker), toString(new_ticker), rename_date) IN (
                  SELECT toString(old_ticker), toString(new_ticker), rename_date FROM {table.log}
                  WHERE source_table = '{table.name}')))
            GROUP BY t, {keys}
        ) AS b ON b.t = r.t AND {on}"""


def _twin_join(table: VendorTable) -> str:
    """For each row: the securities that have a row of the same key under another of their names.

    ``other_names`` pairs each name of a security with its names later in the alphabet, so of the
    rows one security has under one key, whatever names they are under, all but the last count.
    A row dated more than 92 days after either name was given up is not read: it can't be that security's.
    """
    keys = ", ".join(f"`{k}`" for k in table.key)
    grouped = ", ".join(f"y.`{k}` AS `{k}`" for k in table.key)
    on = " AND ".join(f"w.`{k}` = r.`{k}`" for k in table.key)
    return f"""
        LEFT JOIN (
            SELECT m.t AS t, {grouped}, arraySort(groupUniqArray(m.p)) AS twin
            FROM (
                SELECT toString(ticker) AS n, {keys} FROM {table.name} FINAL
                WHERE toString(ticker) IN (SELECT n FROM other_names)
            ) AS y
            INNER JOIN other_names AS m ON m.n = y.n
            WHERE toDate(y.`date`) <= m.reach
            GROUP BY t, {keys}
        ) AS w ON w.t = r.t AND {on}"""


def _names_cte(name: str, carried: bool) -> str:
    """``name``: each name with its holders (``held``) and the dates each could own a row between.

    ``h.6`` is a delisted security's last price and ``h.10`` the last day of its prices, ``h.11`` of its
    fundamentals. The last two rest on ``taken``: the day another security first took the name after the
    last day this one is known to have been alive. With ``carried``, the end of a carry-on replaces TICKERS' last price.
    """
    joined = "spans AS s LEFT JOIN lives AS l ON l.p = s.p"
    last, alive = "l.last", "l.alive"
    if carried:
        joined, last, alive = _carried(joined), "greatest(l.last, e.until)", "greatest(l.alive, e.until)"
    never, always = NEVER, ALWAYS
    return f"""{name} AS (
    SELECT h0.s AS s, h0.solo AS solo, h0.crowded AS crowded, m.moves AS moves,
           arrayMap((h, taken) -> (h.1, h.2, h.3, h.4, h.5, h.6, h.7, h.8, h.9,
                                   multiIf(h.6 != {never}, h.6, taken = {never}, {never}, taken - 1),
                                   if(taken = {never}, {never}, taken + {LATE_DAYS})),
                    held0, arrayMap(h -> arrayMin(arrayPushBack(
                        arrayMap(x -> x.7, arrayFilter(x -> x.1 != h.1 AND x.7 > h.10, held0)), {never})), held0)) AS held
    FROM (
        SELECT s.s AS s, uniqExact(s.p) = 1 AS solo, count() > {MOST_HOLDERS} AS crowded,
               groupArray({MOST_HOLDERS})((s.p, s.held_from, s.gave_up, if(l.p = '', {always}, l.first_price),
                           if(l.p = '', {always}, l.first_fund), if(l.p = '', {never}, {last}),
                           if(s.held_from != {always}, s.held_from, if(l.p = '', {always}, l.first_price)),
                           s.current, if(l.p = '', {always}, l.recorded), if(l.p = '', {never}, {alive}))) AS held0
        FROM {joined} GROUP BY s
    ) AS h0 LEFT JOIN filed AS m ON m.s = h0.s
)"""


def carried_on_sql(prices: Sequence[str]) -> str:
    """The delisted securities whose prices carry on after their last price in TICKERS (rule 4, **Life**).

    Parameter: ``today``. The report asks this once, from ``prices`` (those of ``sep`` and ``sfp`` that
    exist), and tells every other query the answer: the end counts for all nine tables, under every name
    the security held. A carry-on is the rows in one of the two tables that follow that last price with no gap
    over ten days, under the name TICKERS lists the security by, or the bare name of its numbered key.
    There is none where the security gave that name up and no rename had given it back by the first of
    those rows (``back``; one that never gave it up may have taken it later, because the vendor files a
    company's older prices under its new name), where another
    holder could own a price from the first of those rows to ten days after the last (``others``, by the
    dates TICKERS and ACTIONS give it: from its first price or the day it took the name, whichever is
    earlier), where a row stored under a placeholder lies among them, or where the price moves more than
    ten times from the row on that last day to the next one. The two tables are judged together, since the
    end counts for both: what refuses one table's run refuses the other's.
    """
    never, always = NEVER, ALWAYS
    stored = " UNION ALL ".join(
        f"SELECT '{name}' AS source, toString(ticker) AS t, `date` AS day, toFloat64(ifNull(close, 0)) AS adjusted, "
        f"toFloat64(ifNull(closeunadj, 0)) AS unadjusted FROM {name} FINAL "
        f"WHERE ticker LIKE '{PLACEHOLDER}%' OR ticker IN (SELECT s FROM delisted_names)"
        for name in prices
    )
    level = " OR ".join(
        f"(before.{i} > 0 AND after.{i} > 0 AND after.{i} <= {MOST_MOVE} * before.{i} AND before.{i} <= {MOST_MOVE} * after.{i})"
        for i in (1, 2)
    )
    return f"""{identity_ctes()},
filed AS (SELECT n AS s, groupArray((d, p)) AS moves FROM owned GROUP BY n),
{_names_cte("tickers_held", False)},
delisted_names AS (
    SELECT p, arrayJoin([s, extract(s, '{NUMBERED_KEY}')]) AS s FROM listed
    WHERE p IN (SELECT p FROM lives WHERE last != {never})
),
ending AS (
    SELECT s, p, mine[1].6 AS last, arrayMax(h -> if(h.3 = {never}, {always}, h.3), mine) AS given,
           arrayMax(h -> if(h.3 = {never}, h.2, {always}), mine) AS taken, if(given = {always}, {always}, taken) AS back,
           arrayMap(x -> (if(x.2 = {always}, x.4, least(x.4, x.2)), if(x.3 = {never}, x.10, least(x.10, x.3 + {LATE_DAYS}))),
                    arrayFilter(x -> x.1 != p, held)) AS others
    FROM (
        SELECT s, held, arrayJoin(arrayDistinct(arrayMap(h -> h.1, arrayFilter(h -> h.3 = {never} AND h.6 != {never}, held)))) AS p,
               arrayFilter(h -> h.1 = p, held) AS mine
        FROM tickers_held WHERE NOT crowded
    )
    WHERE (p, s) IN (SELECT p, s FROM delisted_names)
      -- The last day it gave the name up is no later than the last day it took it.
      AND given <= taken
)
SELECT p AS permaticker, name AS ticker, last AS last_price, run_end AS carried_to, arrayCount(d -> d <= run_end, days) AS prices
FROM (
    SELECT *, length(days) > 0 AND stop != 1 AS runs,
           min(if(runs, days[1], {never})) OVER both AS starts, max(if(runs, run_end, {always})) OVER both AS ends,
           max(runs AND NOT ({level})) OVER both AS jumps,
           min(if(placed = {always}, {never}, placed)) OVER both AS first_placed
    FROM (
        SELECT e.p AS p, e.s AS name, e.last AS last, any(e.back) AS back, any(e.others) AS others,
               arraySort(groupUniqArrayIf(r.day, r.day > e.last AND NOT r.unknown)) AS days,
               arrayFirstIndex((day, prior) -> day - prior > {GAP_DAYS}, days, arrayPopBack(arrayPushFront(days, e.last))) AS stop,
               if(stop = 0, days[-1], days[stop - 1]) AS run_end,
               arraySort(groupArrayIf(r.day, r.unknown AND r.day > e.last))[1] AS placed,
               -- 0 where there is no such row, or the vendor sent no price: within ten times of nothing.
               anyIf((r.adjusted, r.unadjusted), r.day = e.last AND NOT r.unknown) AS before,
               argMinIf((r.adjusted, r.unadjusted), r.day, r.day > e.last AND NOT r.unknown) AS after
        FROM (
            SELECT source, startsWith(t, '{PLACEHOLDER}') AS unknown, if(unknown, splitByChar(':', t)[3], t) AS s,
                   day, adjusted, unadjusted
            FROM ({stored})
        ) AS r INNER JOIN ending AS e ON e.s = r.s
        WHERE r.day >= e.last
        GROUP BY p, name, last, r.source
    )
    WINDOW both AS (PARTITION BY p, name)
)
WHERE runs AND NOT jumps AND first_placed > ends AND back <= starts
  AND NOT arrayExists(x -> x.1 <= ends + {GAP_DAYS} AND x.2 >= starts, others)
ORDER BY ticker, permaticker"""


def _held_ctes(table: VendorTable, prices: Sequence[str]) -> str:
    """``names``: each name of this piece's table with its holders (``_names_cte``).

    For a fundamentals table, a delisted security's later rows also stop being its own where prices no
    known security explains appear under the name (rule 4, **Life**). ``stops`` has the first such day after
    each last price or carry-on, from the ``prices`` tables (those of ``sep`` and ``sfp`` that exist): a row that no
    identified holder could own by the price tables' rule, or that was moved from this name to a placeholder
    (ADR 0145). A security with no last price has no stop: those prices could be its own.
    """
    never = NEVER
    held = _names_cte("names" if table.prices or not prices else "holders_of", True)
    if table.prices or not prices:
        return held
    stored = " UNION ALL ".join(f"SELECT toString(ticker) AS t, `date` AS day FROM {name}" for name in prices)
    return f"""{held},
names AS (
    -- ``stops``: for each holder in ``held``, in that order, the first unexplained day after its last price.
    SELECT s, any(solo) AS solo, any(crowded) AS crowded, any(moves) AS moves,
           minForEach(arrayMap(h -> if(unexplained AND h.6 != {never} AND day > h.6, day, {never}), held0)) AS stops,
           arrayMap((h, stop) -> (h.1, h.2, h.3, h.4, h.5, h.6, h.7, h.8, h.9, h.10,
                                  if(stop = {never}, h.11, least(h.11, stop - 1))), any(held0), stops) AS held
    FROM (
        SELECT k.s AS s, k.solo AS solo, k.crowded AS crowded, k.moves AS moves, k.held AS held0, r.day AS day,
               r.unknown OR NOT arrayExists(
                   h -> h.1 != '' AND day >= h.4 AND day <= h.10 AND (h.3 = {never} OR day <= h.3 + {LATE_DAYS}), k.held
               ) AS unexplained
        FROM (
            SELECT startsWith(t, '{PLACEHOLDER}') AS unknown, if(unknown, splitByChar(':', t)[3], t) AS s, day
            FROM ({stored})
            WHERE t LIKE '{PLACEHOLDER}%' OR t IN (
                SELECT s FROM spans WHERE modulo(cityHash64(s), {{pieces:UInt32}}) = {{piece:UInt32}}
                AND p IN (SELECT p FROM lives WHERE last != {never})
            )
        ) AS r RIGHT JOIN holders_of AS k ON k.s = r.s
    ) GROUP BY s
)"""


def piece_sql(table: VendorTable, backup: bool = True, prices: Sequence[str] = PRICE_TABLES) -> str:
    """One piece of one table, as one row of counts.

    Parameters: ``today``, ``pieces``, ``piece``, ``examples``, and the refused renames this piece
    needs (``refused_pieces_sql``) as ``refused_old`` and ``refused_day`` (old name and rename date, in step),
    and the carry-ons (``carried_on_sql``) as ``carried_p`` and ``carried_to`` (security and last day, in step).

    A piece is the tickers whose hash leaves ``piece`` when divided by ``pieces``, so a ticker's
    whole history is read together and ClickHouse picks the tickers itself. ``backup`` is whether
    the table's rename backup and log exist, and ``prices`` which of ``sep`` and ``sfp`` do.

    Who could own a row (rule 4): a security known to have held the name whose life covers the
    row's date and which had not given the name up more than 92 days before it. In ``sep``,
    ``sfp``, ``daily`` and ``metrics`` a life runs from the first price to the last, or to the end of
    its carry-on; where no other security held the name, it reaches back over earlier rows with no
    gap over ten days. In the other tables it starts at ``first_fund`` and, for a delisted security, ends 92 days after
    another security takes the name, or the day before prices no known security explains appear
    under it (``_held_ctes``). A delisted security with no last price in TICKERS ends when
    another first takes the name after its last quarter: the day before in the four price and
    valuation tables, 92 days after in the others. With no such taking, or no last quarter, its end
    is unknown and it could own any later row.

    A proof only chooses among those who could own the row. A backup row says a logged rename
    moved the row here on its rename date: it proves the owner where the renames filed under
    this ticker on that date are exactly one identified security's. A reviewed list's row (``reassigned``) names today's
    holder. A proof that names nobody who could own the row proves nothing.

    No lambda here captures an array column: ClickHouse copies a captured array once per element.
    """
    never, always = NEVER, ALWAYS
    stamp = f"if(lastupdated = toStartOfDay(lastupdated), toDate(lastupdated), {always})" if table.stamped else always
    keys = "".join(f", `{k}`" for k in table.key if k != "date")
    columns = f"toString(ticker) AS t, `date`{keys}, {stamp} AS stamp"
    kept = "modulo(cityHash64(toString(ticker)), {pieces:UInt32}) = {piece:UInt32}"
    proof = "b.b_kind AS b_kind, b.b_day AS b_day" if backup else f"'' AS b_kind, {always} AS b_day"
    rows = f"""
        SELECT r.t AS t, toDate(r.`date`) AS day, r.stamp AS stamp, {proof}, w.twin AS twin, count() AS c
        FROM (SELECT {columns} FROM {table.name} FINAL WHERE {kept}) AS r{_backup_join(table) if backup else ''}{_twin_join(table)}
        GROUP BY t, day, stamp, b_kind, b_day, twin"""
    if table.prices:
        # ``back``: the start of the unbroken block of rows that ends at the security's first price.
        names = f"""(
            SELECT t, held, moves, solo, crowded,
                   if(solo AND start != {always}, ds[arrayMax(arrayFilter(
                       (i, gap) -> i <= pos AND (i = 1 OR gap > {GAP_DAYS}), arrayEnumerate(ds),
                       arrayDifference(arrayMap(d -> toInt32(d), ds))
                   ))], {always}) AS back
            FROM (
                SELECT x.t AS t, k.held AS held, k.moves AS moves, k.solo AS solo, k.crowded AS crowded, k.held[1].4 AS start,
                       arraySort(arrayDistinct(arrayPushBack(x.days, start))) AS ds, indexOf(ds, start) AS pos
                FROM (
                    SELECT toString(ticker) AS t, groupUniqArray(toDate(`date`)) AS days
                    FROM {table.name} FINAL WHERE {kept} GROUP BY t
                ) AS x
                LEFT JOIN names AS k ON k.s = x.t
            )
        ) AS n ON n.t = g.t"""
        covers = f"g.day >= if(n.solo AND n.back != {always}, least(h.4, n.back), h.4) AND g.day <= h.10"
        start = "4"
    else:
        names = "names AS n ON n.s = g.t"
        covers = "g.day >= h.5 AND g.day <= h.11"
        start = "5"
    sums = ",\n       ".join(
        f"sum(n_{o}) AS rows_{o}, countIf(n_{o} > 0) AS tickers_{o}, "
        f"arraySlice(arraySort(x -> (-toInt64(x.1), x.2), groupArrayIf("
        f"(n_{o}, t, first_{o}, last_{o}, who_{o}, could_{o}), n_{o} > 0)), 1, {{examples:UInt32}}) AS examples_{o}"
        for o in OUTCOMES
    )
    per_ticker = ",\n           ".join(
        f"sumIf(c, outcome = '{o}') AS n_{o}, minIf(day, outcome = '{o}') AS first_{o}, "
        f"maxIf(day, outcome = '{o}') AS last_{o}, "
        f"arraySort(groupUniqArrayIf(owner, outcome = '{o}' AND owner != '')) AS who_{o}, "
        f"arraySort(groupUniqArrayArrayIf(could, outcome = '{o}')) AS could_{o}"
        for o in OUTCOMES
    )
    runs = ", ".join(
        f"sum(arrayCount((x, y) -> x.2 AND (NOT y.2 OR x.1 - y.1 > {gap}), seq, "
        f"arrayResize(arrayPushFront(seq, ({always}, toUInt8(0))), length(seq)))) AS runs_{gap}"
        for gap in RUN_GAPS
    )
    to_placeholder = ", ".join(f"'{o}'" for o in TO_PLACEHOLDER)
    owned = ", ".join(f"'{o}'" for o in OWNED)
    margin = "0" if table.prices else f"outcome IN ({owned}) AND mine.9 != {always} AND day < mine.9"
    return f"""{identity_ctes()},
filed AS (SELECT n AS s, groupArray((d, p)) AS moves FROM owned GROUP BY n),
{_held_ctes(table, prices)},
other_names AS (
    SELECT p, a.1 AS t, b.1 AS n, least(a.2, b.2) AS reach
    FROM (
        SELECT p, a, arrayJoin(names) AS b
        FROM (
            SELECT p, names, arrayJoin(names) AS a
            FROM (
                SELECT p, groupArray((s, reach)) AS names
                FROM (
                    SELECT p, s, max(if(gave_up = {never}, {never}, gave_up + {LATE_DAYS})) AS reach
                    FROM spans WHERE p != '' GROUP BY p, s
                    HAVING max(current) OR NOT max(has(
                        arrayZip({{refused_old:Array(String)}}, {{refused_day:Array(Date)}}), (s, gave_up)))
                )
                GROUP BY p HAVING length(names) > 1
            )
        )
    )
    WHERE modulo(cityHash64(t), {{pieces:UInt32}}) = {{piece:UInt32}} AND t < n
)
SELECT count() AS tickers, sum(n) AS rows, sum(n_margin) AS in_start_margin, sum(n_pair) AS same_key_pairs,
       countIf(n_pair > 0) AS tickers_same_key_pairs, {runs},
       {sums}
FROM (
    SELECT t, sum(c) AS n, sum(mc) AS n_margin, sum(pc) AS n_pair,
           arraySort(groupArrayIf((day, unmatched), NOT ph)) AS seq,
           {per_ticker}
    FROM (
        SELECT t, day, ph, outcome, could, owner, sum(c) AS c, sum(mc) AS mc, sum(pc) AS pc,
               toUInt8(max(outcome IN ({to_placeholder})) OVER (PARTITION BY t, day)) AS unmatched
        FROM (
            SELECT t, day, c, ph, could, owner,
                   multiIf(
                       owner = '', found,
                       NOT arrayExists(h -> h.1 = owner AND h.8, held) AND arrayExists(
                           h -> h.1 = owner AND has(
                               arrayZip({{refused_old:Array(String)}}, {{refused_day:Array(Date)}}), (t, h.3)),
                           held), 'refused_rename',
                       found = 'one_owner' AND mine.{start} = {always}, 'one_owner_life_unknown',
                       found) AS outcome,
                   c * ({margin}) AS mc,
                   c * (outcome IN ({owned}) AND has(twin, owner)) AS pc
            FROM (
                SELECT t, day, c, ph, could, held, twin, found,
                       multiIf(found = 'proven_backup', by_backup, found = 'proven_stamp', by_stamp,
                               found = 'one_owner', could[1], '') AS owner,
                       arrayFirst(h -> h.1 = owner, held) AS mine
                FROM (
                    SELECT t, day, c, ph, could, held, twin, by_backup, by_stamp,
                           multiIf(
                               ph, 'placeholder',
                               crowded, 'not_worked_out',
                               by_backup != '' AND by_stamp != '' AND by_stamp != by_backup, 'proofs_disagree',
                               by_backup != '' AND length(could) > 1, 'proven_backup',
                               length(could) = 1 AND could[1] != '', 'one_owner',
                               length(could) > 1 AND by_stamp != '', 'proven_stamp',
                               length(could) > 1, 'two_could_own',
                               'no_owner') AS found
                    FROM (
                        SELECT t, day, c, ph, could, held, twin, crowded,
                               if(holder != '' AND length(could) > 1 AND has(could, holder) AND took != {always}
                                  AND stamp > took, holder, '') AS by_stamp,
                               -- Which backup rows prove anything is said once, in the join's WHERE: a
                               -- logged move names the one security renamed that day under this ticker, and
                               -- the reviewed list names the holder it moved the row to.
                               multiIf(b_kind = '', '', b_kind = 'moved', if(length(movers) = 1, movers[1], ''),
                                       holder) AS named,
                               if(named != '' AND has(could, named), named, '') AS by_backup
                        FROM (
                            SELECT g.t AS t, g.day AS day, g.c AS c, g.stamp AS stamp, g.b_kind AS b_kind,
                                   g.twin AS twin, n.held AS held, n.crowded AS crowded,
                                   startsWith(g.t, '{PLACEHOLDER}') AS ph,
                                   arraySort(arrayDistinct(arrayMap(h -> h.1, arrayFilter(
                                       h -> {covers} AND (h.3 = {never} OR g.day <= h.3 + {LATE_DAYS}), n.held
                                   )))) AS could,
                                   arrayDistinct(arrayMap(h -> h.1, arrayFilter(h -> h.8, n.held))) AS holders,
                                   if(length(holders) = 1, holders[1], '') AS holder,
                                   arrayFirst(h -> h.8 AND h.1 = holder, n.held).7 AS took,
                                   arrayDistinct(arrayMap(x -> x.2, arrayFilter(x -> x.1 = g.b_day, n.moves))) AS movers
                            FROM ({rows}
                            ) AS g
                            LEFT JOIN {names}
                        )
                    )
                )
            )
        )
        GROUP BY t, day, ph, outcome, could, owner
    )
    GROUP BY t
)"""


def refused_pieces_sql() -> str:
    """The pieces that need each refused rename: one row per old name and rename date.

    Parameters: ``today``, ``pieces``, and the renames as ``refused_old`` and ``refused_day``.
    ``piece_sql`` looks a refused rename up in two places, so two kinds of piece need it: the one
    that reads the old name's rows, and the one that reads another, earlier-sorting name of a security
    that gave the old name up that day, where ``other_names`` leaves the old name out of the pairs.
    """
    return f"""{identity_ctes()}
SELECT x.1 AS old, x.2 AS day, arraySort(groupUniqArray(modulo(cityHash64(t), {{pieces:UInt32}}))) AS needed_by
FROM (
    SELECT arrayJoin(arrayZip({{refused_old:Array(String)}}, {{refused_day:Array(Date)}})) AS x, x.1 AS t
    UNION ALL
    SELECT x, t FROM (
        SELECT x, arrayJoin(names) AS t
        FROM (
            SELECT groupUniqArray(s) AS names, arrayJoin(groupUniqArrayIf((s, gave_up), has(
                       arrayZip({{refused_old:Array(String)}}, {{refused_day:Array(Date)}}), (s, gave_up)))) AS x
            FROM spans WHERE p != '' GROUP BY p
        )
    ) WHERE t < x.1
)
GROUP BY old, day ORDER BY old, day"""


def read_only(client: Any) -> ReadOnlyClient:
    """A client that can't write: the server refuses (``readonly``), and no write call is offered.

    ``readonly = 2`` lets a query set its own limits and nothing else: no insert, no delete, no
    table change, and the setting can't be taken off again.
    """
    client.set_client_setting("readonly", "2")
    return ReadOnlyClient(client)


def _settings(memory: int) -> Dict[str, Any]:
    return {
        "max_memory_usage": memory,
        "max_threads": THREADS,
        "max_bytes_before_external_group_by": memory // 3,
        "max_bytes_before_external_sort": memory // 3,
        # A row with no backup or no known holder must read as an empty value, not NULL: the
        # outcomes compare with ''. The session's own setting must not change the counts.
        "join_use_nulls": 0,
    }


def _present(client: Any, names: Sequence[str]) -> set:
    found = client.query(
        "SELECT name FROM system.tables WHERE database = currentDatabase() AND name IN {names:Array(String)}",
        parameters={"names": list(names)},
    )
    return {row[0] for row in found.result_rows}


def _example(row: Sequence[Any]) -> Dict[str, Any]:
    rows, ticker, first, last, owners, could = row
    return {
        "ticker": ticker, "rows": int(rows), "first_date": str(first), "last_date": str(last),
        "owner": list(owners), "could_own": ["unidentified" if p == "" else p for p in could],
    }


COUNTS = ("rows", "tickers", "in_start_margin", "same_key_pairs", "tickers_same_key_pairs")


def merge_pieces(pieces: Sequence[Dict[str, Any]], examples: int) -> Dict[str, Any]:
    """Add up a table's pieces. Each ticker is in one piece, so counts add and the examples are the largest."""
    outcomes = {}
    for outcome in OUTCOMES:
        found = [e for piece in pieces for e in piece[f"examples_{outcome}"]]
        found.sort(key=lambda e: (-e["rows"], e["ticker"]))
        outcomes[outcome] = {
            "rows": sum(piece[f"rows_{outcome}"] for piece in pieces),
            "tickers": sum(piece[f"tickers_{outcome}"] for piece in pieces),
            "examples": found[:examples],
        }
    return {
        **{name: sum(piece[name] for piece in pieces) for name in COUNTS},
        "outcomes": outcomes,
        "stored_placeholders": outcomes["placeholder"]["tickers"],
        "unmatched_runs": {str(gap): sum(piece[f"runs_{gap}"] for piece in pieces) for gap in RUN_GAPS},
    }


def carried_parameters(carried: Sequence[Tuple[str, str]]) -> Dict[str, List[str]]:
    return {"carried_p": [p for p, _ in carried], "carried_to": [until for _, until in carried]}


def read_piece(
    client: Any, table: VendorTable, backup: bool, parameters: Dict[str, Any], memory: int,
    prices: Sequence[str] = PRICE_TABLES, carried: Sequence[Tuple[str, str]] = (),
) -> Dict[str, Any]:
    """One piece's counts. ``carried`` is each carry-on's security and last day; with none, TICKERS' last prices stand."""
    result = client.query(
        piece_sql(table, backup, prices), parameters={**parameters, **carried_parameters(carried)}, settings=_settings(memory)
    )
    (row,) = result.result_rows
    piece = dict(zip(result.column_names, row))
    for outcome in OUTCOMES:
        piece[f"examples_{outcome}"] = [_example(e) for e in piece[f"examples_{outcome}"]]
    for name, value in piece.items():
        if not name.startswith("examples_"):
            piece[name] = int(value or 0)
    summary = getattr(result, "summary", None) or {}
    piece["read_rows"] = int(summary.get("read_rows", 0) or 0)
    piece["read_bytes"] = int(summary.get("read_bytes", 0) or 0)
    return piece


def _refusal(rename: Any, check: str, decided_on: str, applied_for: Sequence[str] = ()) -> Dict[str, Any]:
    """One refused rename: the test it failed (``check``), what that test read, and the tables it is logged as applied for."""
    return {
        "rename_date": rename.date.isoformat(), "old_ticker": rename.old, "new_ticker": rename.new,
        "check": check, "decided_on": decided_on, "applied_for": sorted(applied_for),
    }


def _decided_on(result: Any) -> str:
    """The tables one fundamentals refusal was decided on."""
    by_table = {"new_symbol_shared": "shared", "rows_differ": "differing", "backup_outdated": "stale", "started_unfinished": "moved"}
    if result.check in by_table:
        return ", ".join(sorted(getattr(result, by_table[result.check]))) or "the tables the check covers"
    return DECIDED_ON.get(result.check or "", "the tables the check covers, together")


def _why(error: Exception) -> str:
    return f"{type(error).__name__}: {str(error)[:300]}"


def refused_by_piece(
    client: Any, refused: Sequence[Dict[str, Any]], today: str, pieces: int, memory: int,
) -> List[List[Tuple[str, str]]]:
    """For each piece, the refused renames (old name, rename date) it needs. ClickHouse does the assigning."""
    renames = sorted({(r["old_ticker"], r["rename_date"]) for r in refused})
    told: List[List[Tuple[str, str]]] = [[] for _ in range(pieces)]
    for at in range(0, len(renames), MOST_REFUSED):
        some = renames[at:at + MOST_REFUSED]
        rows = client.query(
            refused_pieces_sql(), settings=_settings(memory),
            parameters={
                "today": today, "pieces": pieces, "refused_old": [old for old, _ in some], "refused_day": [day for _, day in some],
            },
        ).result_rows
        if len(rows) != len(some):
            raise RuntimeError(f"{len(some):,} refused renames were asked about and {len(rows):,} were given a piece")
        for old, day, needed_by in rows:
            for piece in needed_by:
                told[int(piece)].append((str(old), str(day)))
    return told


def check_in_batches(renamer: FundamentalsRenamer, items: Sequence[Candidate]) -> List[FundamentalsResult]:
    """``renamer.check`` on a few renames at a time, and on half as many wherever a query runs out of memory.

    ``check`` decides each rename from its own old name's rows and those under every later name of
    its company, which it looks up for each rename whatever else is in the batch. So a batch splits
    renames, never the rows one decision reads. The one decision that needs several renames,
    ``hold_steps``, is the caller's, over every result. A rename that does not fit alone raises.
    """
    results: List[FundamentalsResult] = []
    waiting = [items[at:at + RENAMES_PER_BATCH] for at in range(0, len(items), RENAMES_PER_BATCH)][::-1]
    while waiting:
        batch = waiting.pop()
        try:
            results += renamer.check(batch)
        except Exception as error:
            if len(batch) == 1 or not is_memory_limit_error(error):
                raise
            half = len(batch) // 2
            waiting += [batch[half:], batch[:half]]
    return results


def refused_renames(client: Any, today: date, memory: int, tables: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """The renames the two existing checks refuse today, for each of ``tables`` (ADR 0142 rule 6).

    Nothing is typed here: ``PriceRenamer`` decides for ``sep`` and ``sfp``, each on its own rows;
    ``FundamentalsRenamer`` decides once for the other seven, since it refuses a whole rename, and
    each refusal says which test it failed and what that test read. It is asked about a few renames
    at a time (``check_in_batches``), to stay within ``memory``, and about the same ones the command
    checks: those a stopped run left unfinished too (``to_check``, ``unfinished``). Both run as their dry runs do,
    through this report's own client, which cannot write. A check that cannot run leaves ``ran``
    false and says why; the report then counts those tables without it and is not complete.
    """
    settings = _settings(memory)
    try:
        here = _present(client, ["actions", "tickers", *TABLE_NAMES])
    except Exception as error:  # neither check can say what it would read
        return {
            name: {
                "ran": False, "why": _why(error), "refused": [],
                "check": "sigmarail-price-renames" if name in PRICE_TABLES else "sigmarail-fundamentals-renames",
            }
            for name in tables
        }
    found: Dict[str, Dict[str, Any]] = {}
    prices = [name for name in tables if name in PRICE_TABLES]
    if prices:
        missing = sorted({"actions", "tickers", *PRICE_TABLES} - here)
        try:
            if missing:
                raise LookupError(f"the price rename check reads {', '.join(missing)}, which this database lacks")
            results = PriceRenamer(client, settings=settings).run()
            for name in prices:
                refused = [
                    _refusal(r.rename, r.check or "", name) for r in results if r.status == REFUSED and r.table == name
                ]
                found[name] = {"ran": True, "check": "sigmarail-price-renames", "refused": refused}
        except Exception as error:  # the report goes on without the check, and says so
            for name in prices:
                found[name] = {"ran": False, "check": "sigmarail-price-renames", "why": _why(error), "refused": []}
    others = [name for name in tables if name not in PRICE_TABLES]
    if others:
        covered = [t for t in COVERED_TABLES if t.name in here]
        try:
            if not {"actions", "tickers"} <= here or not covered:
                raise LookupError("the fundamentals rename check reads actions and tickers, which this database lacks")
            renamer = FundamentalsRenamer(client, settings=settings, tables=covered, today=today)
            candidates = renamer.candidates()
            checked = check_in_batches(renamer, renamer.to_check(candidates))
            results = {(r.rename.date, r.rename.old, r.rename.new): r for r in checked}
            hold_steps(candidates, results)
            # The command lists a rename its checks refuse and a stopped run left twice; here its check says why.
            for r in renamer.unfinished(results):
                key = (r.rename.date, r.rename.old, r.rename.new)
                if key not in results or results[key].status != REFUSED:
                    results[key] = r
            logged = renamer.logged()
            refused = [
                _refusal(r.rename, r.check or "", _decided_on(r), logged.get(key, ()))
                for key, r in results.items() if r.status == REFUSED
            ]
            refused.sort(key=lambda r: (r["rename_date"], r["old_ticker"], r["new_ticker"]))
            for name in others:
                found[name] = {"ran": True, "check": "sigmarail-fundamentals-renames", "refused": refused}
        except Exception as error:
            for name in others:
                found[name] = {"ran": False, "check": "sigmarail-fundamentals-renames", "why": _why(error), "refused": []}
    return found


def not_applied(
    table: VendorTable, checked: Optional[Dict[str, Any]], merged: Dict[str, Any], over: str = "",
    prices: Sequence[str] = PRICE_TABLES,
) -> List[Dict[str, str]]:
    """What ADR 0142 asks that these counts leave out, and which count that makes too high or too low.

    ``over`` says which piece needs more refused renames than one query is told of, if one does, and
    ``prices`` which of ``sep`` and ``sfp`` exist.
    """
    notes = []
    if checked is None or not checked["ran"]:
        why = "the rename check was not run" if checked is None else f"the rename check failed ({checked['why']})"
        notes.append({"rule": RULE_6, "effect": f"Not applied, because {why}: {UNCOUNTED}."})
    elif over:
        notes.append({"rule": RULE_6, "effect": f"Not applied: {over}. {UNCOUNTED}."})
    elif table.name not in PRICE_TABLES and checked["refused"]:
        refused = checked["refused"]
        here = sum(1 for r in refused if table.name in r["decided_on"].split(", "))
        applied = sum(1 for r in refused if table.name in r["applied_for"])
        logged = f"None is logged as already applied for {table.name}, so no row is counted as refused that was moved."
        if applied:
            logged = (
                f"Logged as already applied for {table.name}: {applied:,}. For those, refused_rename is too high, "
                f"and the other outcomes too low, by {table.name}'s rows under their old names."
            )
        notes.append({
            "rule": "Rule 6: a refused rename is refused for every table, whichever table its test failed on.",
            "effect": (
                f"Applied. Renames refused: {len(refused):,}, each decided once for the whole rename, on the table "
                f"and by the test the list of refused renames gives; decided on {table.name}'s own rows: {here:,}. "
                + logged
            ),
        })
    unread = [name for name in PRICE_TABLES if name not in prices]
    if unread:
        notes.append({
            "rule": "Rule 4: a delisted security's life ends with the prices that carry on after its last price in TICKERS.",
            "effect": (
                f"Not applied to prices in {' and '.join(unread)}, which this database lacks: no_owner may be too high, "
                "and one_owner and two_could_own too low; the report can't say by how many rows."
            ),
        })
    if not table.prices:
        notes.append({
            "rule": "Rule 4: a row only the two-year start covers also needs ADR 0132 rule 2's ownership terms.",
            "effect": (
                f"Not applied: one_owner and the proven outcomes are too high, and the unmatched outcomes too low, "
                f"by at most the {merged['in_start_margin']:,} rows counted as only the two-year start covering them."
            ),
        })
        if unread:
            notes.append({
                "rule": (
                    "Rule 4: a delisted security's later rows stop being its own where prices no known security "
                    "explains appear under the name."
                ),
                "effect": (
                    f"Not applied to prices in {' and '.join(unread)}, which this database lacks: one_owner and "
                    "two_could_own may be too high and no_owner too low; the report can't say by how many rows."
                ),
            })
    if table.name == "sf3":
        notes.append({
            "rule": "Rule 6: an old holding missing from a quarter the vendor sent again goes to the backup (not_resent).",
            "effect": "Not applied: such rows are counted with their owner, so one_owner is too high.",
        })
    notes.append({
        "rule": "Rule 5: a listing, delisting or rename of the name in ACTIONS ends a run of unmatched rows.",
        "effect": "Not applied: only a gap or an owned row ends a run, so the runs counted are too few.",
    })
    notes.append({
        "rule": "Rule 3: two rows of one security with the same remaining key become one row at the re-key.",
        "effect": (
            "Counted as same_key_pairs: of the rows one security has under one key, whatever names they are under, "
            "all but one. Only the row counted is checked to be the security's own; the others are only known to be "
            "under another of its names (not a refused one) and no later than 92 days after it gave that name up. "
            "So same_key_pairs may be too high and is never too low; the rows after the re-key are fewer than the "
            "rows here by that count."
        ),
    })
    return notes


def read_table(
    client: Any, table: VendorTable, backup: bool, checked: Optional[Dict[str, Any]], day: Dict[str, Any],
    pieces: int, examples: int, memory: int, say: Any, prices: Sequence[str] = PRICE_TABLES,
    carried: Sequence[Tuple[str, str]] = (),
) -> Dict[str, Any]:
    """Read one table piece by piece, then check the pieces' rows against the table's own count."""
    refused = checked["refused"] if checked and checked["ran"] else []
    told = refused_by_piece(client, refused, day["today"], pieces, memory) if refused else [[]] * pieces
    most = max(range(pieces), key=lambda piece: len(told[piece]))
    over = ""
    if len(told[most]) > MOST_REFUSED:
        over = (
            f"piece {most + 1} of {pieces} needs {len(told[most]):,} refused renames, more than the {MOST_REFUSED:,} "
            "one query is told of"
        )
        told = [[]] * pieces
    done, started, most_rows, most_bytes = [], time.monotonic(), 0, 0
    for piece in range(pieces):
        parameters = {
            **day, "pieces": pieces, "piece": piece, "examples": examples,
            "refused_old": [old for old, _ in told[piece]], "refused_day": [on for _, on in told[piece]],
        }
        read = read_piece(client, table, backup, parameters, memory, prices, carried)
        most_rows, most_bytes = max(most_rows, read["read_rows"]), max(most_bytes, read["read_bytes"])
        done.append(read)
        say(f"{table.name}: piece {piece + 1} of {pieces}, {round(time.monotonic() - started, 1)}s")
    merged = merge_pieces(done, examples)
    stored = int(client.query(f"SELECT count() FROM {table.name} FINAL", settings=_settings(memory)).result_rows[0][0])
    merged.update({
        "stored_rows": stored, "rows_match": stored == merged["rows"],
        "backup_read": table.backup if backup else None, "stamped": table.stamped,
        "rename_check": None if checked is None else {k: v for k, v in checked.items() if k != "refused"},
        "refused_renames": None if checked is None or not checked["ran"] else len(checked["refused"]),
        "refused_renames_not_told": over or None,
        "not_applied": not_applied(table, checked, merged, over, prices),
        "seconds": round(time.monotonic() - started, 1),
        "largest_piece": {"read_rows": most_rows, "read_bytes": most_bytes},
    })
    return merged


def report(
    client: Any, today: date, tables: Sequence[str] = TABLE_NAMES, pieces: int = PIECES,
    examples: int = EXAMPLES, memory: int = MEMORY_LIMIT, progress: Any = None, rename_checks: bool = True,
    spans: bool = False,
) -> Dict[str, Any]:
    """Read everything and return the report. ``client`` only ever gets ``query`` calls.

    A table that fails is kept as failed and the tables read before it stay in the report, which
    then has ``complete`` false. So does a table whose pieces do not add up to its own row count, a
    rename check that fails, a piece that needs more refused renames than one query is told of, and
    an identity query that fails (nothing is counted then). ``incomplete`` says why, a line each.
    ``spans`` adds the whole list of names and holders, to ``MOST_SPANS`` rows.
    """
    say = progress or (lambda message: None)
    day = {"today": today.isoformat()}
    settings = _settings(memory)
    wanted = [t for t in TABLES if t.name in tables]
    found: Dict[str, Any] = {
        "today": today.isoformat(), "pieces": pieces, "memory_limit": memory, "complete": True, "incomplete": [],
        "rename_checks_run": rename_checks,
    }

    def stop(why: str) -> None:
        found["complete"] = False
        found["incomplete"].append(why)

    def ask(sql: str, more: Optional[Dict[str, Any]] = None) -> Any:
        return client.query(sql, parameters={**day, **(more or {})}, settings=settings)

    def strings(result: Any) -> List[Dict[str, Optional[str]]]:
        return [{k: (None if v is None else str(v)) for k, v in zip(result.column_names, row)} for row in result.result_rows]

    started = time.monotonic()
    try:
        present = _present(client, [*PRICE_TABLES, *(n for t in wanted for n in (t.name, t.backup, t.log))])
        priced = [name for name in PRICE_TABLES if name in present]
        evidence = ask(summary_sql()).result_rows
        identity_seconds = round(time.monotonic() - started, 1)
        conflicts, aside = ask(conflicts_sql()), ask(set_aside_sql())
        shared = strings(conflicts)
        carried = strings(ask(carried_on_sql(priced))) if priced else []
        until = [(str(c["permaticker"]), str(c["carried_to"])) for c in carried]
        crowded = [{"ticker": t, "spans": int(n)} for t, n in ask(crowded_sql()).result_rows]
        unchecked = int(ask(unchecked_sql()).result_rows[0][0])
        listed = strings(ask(
            f"SELECT * FROM ({identity_sql()}) ORDER BY ticker, held_to, permaticker LIMIT {MOST_SPANS}", carried_parameters(until),
        )) if spans else None
    except Exception as error:  # nothing can be counted without the names and their holders
        stop(f"The queries for the names and the securities that held them failed, so nothing is counted. {_why(error)}")
        say(f"identity: FAILED, {_why(error)}")
        return found
    say(f"identity: read in {round(time.monotonic() - started, 1)}s; each query works it out again ({identity_seconds}s)")
    found.update({
        "identity": [
            {"evidence": e, "spans": int(n), "securities": int(s), "unidentified_holders": int(u)}
            for e, n, s, u in evidence
        ],
        "identity_seconds": identity_seconds,
        "renames_not_given_to_todays_holder": {"count": len(aside.result_rows), "all": strings(aside)},
        "held_by_two": {
            "count": len(shared), "all": shared, "spans_not_checked": unchecked, "names_not_paired": crowded,
        },
        "carry_ons": {
            "count": len({p for p, _ in until}), "prices": sum(int(c["prices"] or 0) for c in carried), "all": carried,
        },
        "refused_renames": {},
        "tables": {},
    })
    if listed is not None:
        total = sum(int(n) for _, n, _, _ in evidence)
        found["identity_spans"] = {"count": total, "listed": len(listed), "all": listed}
    checks: Dict[str, Dict[str, Any]] = {}
    if rename_checks:
        started = time.monotonic()
        checks = refused_renames(client, today, memory, [t.name for t in wanted if t.name in present])
        say(f"rename checks: read in {round(time.monotonic() - started, 1)}s")
        found["refused_renames"] = {
            name: {**{k: v for k, v in check.items() if k != "refused"}, "all": check["refused"]}
            for name, check in checks.items()
        }
        for label in sorted({check["check"] for check in checks.values()}):
            names = [name for name, check in checks.items() if check["check"] == label]
            failed = [name for name in names if not checks[name]["ran"]]
            if failed:
                stop(
                    f"The rename check {label} failed ({checks[failed[0]]['why']}). For {', '.join(failed)}, rows under "
                    "the old name of a refused rename are counted under the other outcomes, including the proven ones."
                )
    for table in wanted:
        if table.name not in present:
            found["tables"][table.name] = {"missing": True}
            say(f"{table.name}: no such table")
            continue
        backup = table.backup in present and table.log in present
        try:
            merged = read_table(client, table, backup, checks.get(table.name), day, pieces, examples, memory, say, priced, until)
        except Exception as error:  # the tables already read are kept; the report says it is incomplete
            found["tables"][table.name] = {"failed": _why(error)}
            stop(f"{table.name} failed: nothing is counted for it.")
            say(f"{table.name}: FAILED, {_why(error)}")
            continue
        found["tables"][table.name] = merged
        if merged["refused_renames_not_told"]:
            stop(
                f"{table.name}: {merged['refused_renames_not_told']}, so none was applied. Rows under the old name of a "
                "refused rename are counted under the other outcomes, including the proven ones. Raise --pieces."
            )
        if not merged["rows_match"]:
            stop(f"{table.name}: the pieces do not add up to the table's rows.")
        say(f"{table.name}: {merged['rows']:,} rows in {merged['seconds']}s")
    return found


LABELS = {
    "one_owner": "one security could own them",
    "one_owner_life_unknown": "one security could own them, only because nothing dates its start",
    "proven_backup": "more than one could; a rename backup says which",
    "proven_stamp": "more than one could; the vendor's stamp says which",
    "refused_rename": "under the old name of a refused rename: a placeholder name, not their security's",
    "two_could_own": "more than one could; nothing says which",
    "proofs_disagree": "the backup and the stamp name different securities",
    "no_owner": "no known security could own them",
    "not_worked_out": f"not worked out: the name has more than {MOST_HOLDERS} holders",
    "placeholder": "already under a placeholder name",
}


def _refused_lines(checks: Dict[str, Dict[str, Any]]) -> List[str]:
    """The refused renames with the test each failed. One list for a check that decides for several tables."""
    lines: List[str] = []
    groups: Dict[Tuple[str, str], List[str]] = {}
    for name, check in checks.items():
        groups.setdefault((check["check"], name if name in PRICE_TABLES else ""), []).append(name)
    for (label, _), names in groups.items():
        check = checks[names[0]]
        if not check["ran"]:
            lines += ["", f"Renames {label} refuses today, for {', '.join(names)}: unknown, the check failed."]
            continue
        refused = check["all"]
        lines += ["", f"Renames {label} refuses today, for {', '.join(names)}: {len(refused):,}."]
        for r in refused[:REFUSED_SHOWN]:
            applied = f"; logged as applied for {', '.join(r['applied_for'])}" if r["applied_for"] else ""
            lines.append(
                f"  {r['rename_date']} {r['old_ticker']} to {r['new_ticker']}: {r['check']}, "
                f"decided on {r['decided_on']}{applied}"
            )
        if len(refused) > REFUSED_SHOWN:
            lines.append(f"  and {len(refused) - REFUSED_SHOWN:,} more, in the JSON (refused_renames).")
    return lines


def as_text(found: Dict[str, Any], examples: int = EXAMPLES) -> str:
    lines = []
    if not found["complete"]:
        lines.append("INCOMPLETE: do not approve from these counts.")
        lines += [f"  - {why}" for why in found["incomplete"]] + [""]
    if not found["rename_checks_run"]:
        lines += [
            "The rename checks were not run (--skip-rename-checks): rows under the old name of a refused rename "
            "are counted under the other outcomes, including the proven ones.", "",
        ]
    lines += [f"Which security each stored row belongs to, as of {found['today']}. Nothing was changed.", ""]
    if "identity" not in found:
        return "\n".join(lines) + "\n"
    lines.append("Names and the securities that held them:")
    for row in found["identity"]:
        lines.append(
            f"  {row['evidence']:<24} {row['spans']:>9,} spans  {row['securities']:>8,} securities"
            f"  {row['unidentified_holders']:>6,} with no known security"
        )
    aside = found["renames_not_given_to_todays_holder"]
    lines += ["", (
        f"Renames not given to the security that holds the name today, because it started after them: "
        f"{aside['count']:,}. Their holder reads as unidentified."
    )]
    for e in aside["all"][:examples]:
        lines.append(f"  {e['rename_date']} {e['old_ticker']} to {e['new_ticker']}: not {e['not_given_to']}'s")
    carry = found["carry_ons"]
    lines += ["", (
        f"Delisted securities whose prices carry on after their last price in TICKERS: {carry['count']:,}, with "
        f"{carry['prices']:,} prices. Each one's life ends with them."
    )]
    for e in carry["all"][:examples]:
        lines.append(f"  {e['ticker']} ({e['permaticker']}): {e['last_price']} to {e['carried_to']}, {int(e['prices']):,} prices")
    two = found["held_by_two"]
    lines += ["", f"Tickers two securities held on one day: {two['count']:,} (none expected)."]
    for e in two["all"][:examples]:
        lines.append(
            f"  {e['ticker']}: {e['permaticker']} and {e['other_permaticker']}, {e['first_day']} to "
            f"{e['last_day'] or 'today'} ({e['kind']})"
        )
    lines.append(f"  Not checked, because nothing dates their start: {two['spans_not_checked']:,} spans.")
    crowded = two["names_not_paired"]
    lines.append(
        f"  Not checked, because the name has more than {MOST_HOLDERS} holders: {len(crowded):,} names"
        + (f" ({', '.join(c['ticker'] for c in crowded[:examples])})" if crowded else "") + "."
    )
    listing = found.get("identity_spans")
    if listing:
        cut = "" if listing["listed"] == listing["count"] else (
            f" The list is cut there: it is in ticker order and {listing['count'] - listing['listed']:,} rows are left out."
        )
        lines += ["", f"The JSON lists {listing['listed']:,} of the {listing['count']:,} names and holders (identity_spans).{cut}"]
    lines += _refused_lines(found["refused_renames"])
    for name, table in found["tables"].items():
        lines.append("")
        if table.get("missing"):
            lines.append(f"{name}: no such table.")
            continue
        if "failed" in table:
            lines.append(f"{name}: FAILED, nothing is counted for it. {table['failed']}")
            continue
        proof = []
        if not table["backup_read"]:
            proof.append("no rename backup to read")
        if not table["stamped"]:
            proof.append("no vendor stamp, so only a backup proves an owner")
        lines.append(
            f"{name}: {table['rows']:,} rows under {table['tickers']:,} tickers"
            + (f" ({'; '.join(proof)})" if proof else "") + "."
        )
        if not table["rows_match"]:
            lines.append(
                f"  FAILED: the pieces counted {table['rows']:,} rows and the table holds {table['stored_rows']:,}. "
                "The table changed while it was read, or a piece was missed; run it again."
            )
        for outcome in OUTCOMES:
            got = table["outcomes"][outcome]
            lines.append(f"  {got['rows']:>13,} rows, {got['tickers']:>7,} tickers: {LABELS[outcome]}")
            for e in got["examples"]:
                who = f" -> {', '.join(e['owner'])}" if e["owner"] else ""
                could = f"; could own: {', '.join(e['could_own'])}" if outcome in UNMATCHED and e["could_own"] else ""
                lines.append(
                    f"      {e['ticker']}: {e['rows']:,} rows, {e['first_date']} to {e['last_date']}{who}{could}"
                )
        # Rule 5's gap for this table. For a fundamentals table it is proposed and not yet accepted.
        ruled = {str(GAP_DAYS): " (rule 5)"} if table_prices(name) else {str(PROPOSED_GAP_DAYS): " (proposed)"}
        runs = ", ".join(
            f"{n:,} if a gap over {gap} days{ruled.get(str(gap), '')} ends a run" for gap, n in table["unmatched_runs"].items()
        )
        lines.append(f"  Placeholder names stored today: {table['stored_placeholders']:,}.")
        lines.append(f"  Runs the rows needing a placeholder name would form: {runs}.")
        if table["refused_renames"] is not None:
            lines.append(f"  Renames the rename check refuses today: {table['refused_renames']:,}.")
        if not table_prices(name):
            lines.append(f"  Owned rows only the two-year start covers: {table['in_start_margin']:,}.")
        lines.append(
            f"  Owned rows with the same key under another of the security's names: {table['same_key_pairs']:,}, "
            f"under {table['tickers_same_key_pairs']:,} tickers."
        )
        lines.append("  Not in these counts:")
        for note in table["not_applied"]:
            lines.append(f"    - {note['rule']} {note['effect']}")
        lines.append(
            f"  Read in {table['seconds']}s; the largest piece read {table['largest_piece']['read_rows']:,} rows."
        )
    return "\n".join(lines) + "\n"


def table_prices(name: str) -> bool:
    return next(t.prices for t in TABLES if t.name == name)


def main(argv: Optional[List[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args
    from sigmarail.database import get_client

    parser = argparse.ArgumentParser(
        description=(
            "Report which security each stored vendor row belongs to (ADR 0142, step 1). It only reads: "
            "every query runs with ClickHouse's readonly setting."
        ),
        parents=[create_shared_parser()],
    )
    parser.add_argument(
        "--tables", nargs="+", choices=TABLE_NAMES, default=list(TABLE_NAMES), help="The tables to read (default: all nine)",
    )
    parser.add_argument(
        "--pieces", type=int, default=PIECES,
        help=f"Read each table in this many pieces, a share of its tickers each (default {PIECES}). Raise it if a query runs out of memory",
    )
    parser.add_argument("--examples", type=int, default=EXAMPLES, help=f"Example tickers per outcome (default {EXAMPLES})")
    parser.add_argument(
        "--max-memory", type=int, default=MEMORY_LIMIT,
        help=f"Bytes one query may use (default {MEMORY_LIMIT:,}); keep it below the server's own limit",
    )
    parser.add_argument("--today", type=date.fromisoformat, default=None, help="Read renames up to this day (default: today)")
    parser.add_argument(
        "--skip-rename-checks", action="store_true",
        help="Do not run the two rename checks. Rows under a refused rename's old name are then counted under the other outcomes, and the report says so at the top",
    )
    parser.add_argument("--json", type=Path, help="Also write the whole report here, as JSON. It must be a new file")
    args = parser.parse_args(argv)
    process_shared_args(args)
    if args.pieces < 1 or args.examples < 0:
        print("--pieces must be at least 1 and --examples at least 0.", flush=True)
        return 2
    if args.json and args.json.exists():
        print(f"{args.json} exists already. Give a new file: a report is never replaced.", flush=True)
        return 2

    client = read_only(get_client())
    found = report(
        client, args.today or date.today(), args.tables, args.pieces, args.examples, args.max_memory,
        progress=lambda message: print(message, flush=True), rename_checks=not args.skip_rename_checks,
        spans=bool(args.json),
    )
    if args.json:
        args.json.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    print(as_text(found, args.examples), flush=True)
    return 0 if found["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
