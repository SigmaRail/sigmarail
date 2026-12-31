"""Which security held each ticker, and which one each stored vendor row belongs to (ADR 0142).

Only TICKERS carries ``permaticker``. This module works out which security held each ticker over
which dates (``identity_sql``), from the ticker list, the renames ACTIONS records and the vendor's
numbered keys. A full daily load stores that in ``ticker_identity`` (``build_table``), the only table
this module writes; no transform reads it.

The command is a report that changes nothing and doesn't read that table. It reads each of the nine
vendor tables and counts what ADR 0142 rule 4 says of every row:

- ``one_owner``: one known security could own it;
- ``proven_backup``, ``proven_elsewhere``, ``proven_prices``, ``proven_stamp``: more than one could, and
  a rename backup says which, or every other one has its own, different row that day, or the prices around
  that date are one security's, or only the vendor's stamp says which;
- ``two_could_own``: more than one could, and nothing says which;
- ``proofs_disagree``: two proofs name different securities;
- ``start_unproven``: its owner is known only by the two years before its first price or quarter, and it fails the
  ownership terms such a row also needs (``_owned_sql``);
- ``no_owner``: no known security could own it, though TICKERS lists one that holds the name;
- ``no_current_holder``: no known security could own it, and TICKERS lists none that holds the name, delisted or not;
- ``placeholder``: it is already stored under an ``UNKNOWN:`` name (ADR 0145).

An owner that isn't proven is never guessed: those rows are counted as unmatched, and the report
says how many unbroken runs they would form (rule 5). Where a delisted security's prices carry on
after its last price in TICKERS, its life ends with them (rule 4): the report works those out first,
from the stored rows, afresh on every run (``carried_on_sql``). Which renames rule 6
refuses is worked out from the rows of one security, not from what the rename commands decided.

The prices are read first, because they prove owners in the fundamentals tables (``price_owners_sql``). Then
each table is read twice: by ticker for the counts (``piece_sql``), and by security for the rows two of its
names share (``joins_sql``).

The command cannot write: every query carries ClickHouse's ``readonly`` setting, so the server
refuses a write, and the client it uses has no write call. Each table is read in pieces, a share
of its tickers at a time, under a memory limit below the server's own.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import time
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sigmarail.fundamentals_renames import (
    ALWAYS,
    COMPANY_LISTS,
    COVERED_TABLES,
    FACTS,
    LATE_DAYS,
    NEVER,
    NUMBERED_KEY,
    START_MARGIN_YEARS,
    FundamentalsRenamer,
    candidates_sql,
    counts_sql,
    facts_params,
    owners_sql,
)
from sigmarail.price_reassign import PLACEHOLDER
from sigmarail.price_renames import (
    CLOSEUNADJ_ABS_TOLERANCE,
    CLOSEUNADJ_REL_TOLERANCE,
    FACTOR_CHECK_TOLERANCE,
    FACTOR_TOLERANCE,
    PRICE_TABLES,
    ReadOnlyClient,
    is_memory_limit_error,
)


#: A gap in a ticker's price rows longer than this ends a run (ADR 0142 rules 4 and 5).
GAP_DAYS = 10
#: A carry-on's first price is within this many times, either way, of the one before it (rule 4, **Life**).
MOST_MOVE = 10
#: The same for the fundamentals tables: enough to bridge a quarter (ADR 0142 rule 5).
FUNDAMENTALS_GAP_DAYS = 100
#: Gaps the report counts runs of unmatched rows at: rule 5's two, and one that bridges a year.
RUN_GAPS = (GAP_DAYS, FUNDAMENTALS_GAP_DAYS, 400)
#: Bytes one query may use. The server stops a query at about 1.86 GiB.
MEMORY_LIMIT = 1_500_000_000
#: Threads one query may use. A second one saves a quarter to a third of the time and takes twice the memory: with it,
#: pieces of ``sep`` and ``daily`` don't fit in ``MEMORY_LIMIT``.
THREADS = 1
#: Seconds one query of the ``ticker_identity`` build may run before the server stops it. Reading the names and their
#: holders took 36 to 38 seconds on staging. Below the client's own wait of 300 (``send_receive_timeout``), so that the
#: server is the one to stop it.
BUILD_QUERY_SECONDS = 240
#: Seconds the whole build may take before its process is stopped. Provisional: it is fixed once a load that brings a
#: quarter of ``sf3`` has been measured (#1531).
BUILD_SECONDS = 900
PIECES = 32
EXAMPLES = 5
#: The most holders of one name the report works with. A name with more is listed and its rows
#: are counted as not worked out, so no query grows with the square of a name's holders.
MOST_HOLDERS = 64
#: The most names or days one query is told of: they travel as parameters, and one holds at most 128 KiB.
MOST_TOLD = 9_000
#: Renames whose unexplained rows are counted at once.
RENAMES_AT_ONCE = 1_000
#: Refused renames the text report lists for one check; the JSON has them all.
REFUSED_SHOWN = 20
#: Names and holders the JSON lists in full; a longer list is cut here, in ticker order, and the text says so.
MOST_SPANS = 200_000
#: The tables each test of rule 6 reads. A refusal holds for ``sep`` and ``sfp`` together, or for the other seven.
DECIDED_ON = {
    ("prices", "values_disagree"): "sep and sfp",
    ("prices", "no_factor"): "sep, sfp and actions",
    ("prices", "splits_disagree"): "sep, sfp and actions",
    ("fundamentals", "values_disagree"): "sf1",
    ("fundamentals", "old_rows_unexplained"): "the seven tables, together",
}
TERMS = "Rule 4: a row only the two-year start covers also needs ADR 0132 rule 2's ownership terms."
RULE_6 = "Rule 6: rows under the old name of a refused rename get a placeholder name."
UNCOUNTED = "refused_rename is too low, and the other outcomes (the proven ones included) too high, by the same rows"

OUTCOMES = (
    "one_owner", "one_owner_life_unknown", "proven_backup", "proven_elsewhere", "proven_prices", "proven_stamp",
    "refused_rename", "two_could_own",
    "proofs_disagree", "start_unproven", "no_owner", "no_current_holder", "not_worked_out", "placeholder",
)
#: Rows a known security receives at the re-key.
OWNED = ("one_owner", "one_owner_life_unknown", "proven_backup", "proven_elsewhere", "proven_prices", "proven_stamp")
UNMATCHED = ("two_could_own", "proofs_disagree", "start_unproven", "no_owner", "no_current_holder")
#: Rows that get a placeholder name: the unmatched ones and a refused rename's (rules 5 and 6).
TO_PLACEHOLDER = (*UNMATCHED, "refused_rename")

RENAME, TICKERS, NUMBERED = "rename", "tickers", "numbered_key"
#: The evidence of a stored placeholder's row in ``ticker_identity`` (ADR 0142 rule 2).
UNIDENTIFIED = "unidentified"

IDENTITY = "ticker_identity"
IDENTITY_NEW = f"{IDENTITY}_new"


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
    #: What tells two securities' rows of one day apart (rule 4, **The others are elsewhere**); empty where nothing does.
    value: str = ""
    #: The backup and log hold several tables' rows, told apart by ``source_table``.
    shared_backup: bool = False


def _tables() -> Tuple[VendorTable, ...]:
    found = [
        VendorTable(name, ("date",), True, True, "price_history_backup", "price_rename_log", "closeunadj", True)
        for name in PRICE_TABLES
    ]
    for covered in COVERED_TABLES:
        found.append(VendorTable(
            covered.name, tuple(covered.key), covered.name in ("daily", "metrics"),
            covered.name in ("sf1", "daily", "metrics"), covered.backup, "fundamentals_rename_log",
            "marketcap" if covered.name == "daily" else "",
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
    price, or its last quarter where TICKERS has no last price). ``delisted`` is 1 if it is. An unknown
    start is 1970-01-01 and an unknown or open end 2149-06-06.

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
           if(min(gone), coalesce(max(lp), max(lq), {never}), {never}) AS alive,
           min(gone) AS delisted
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


def _fetched_facts() -> str:
    """The days windows were fetched, as ``t``, ``known``, ``p`` and ``day``: those stored, and those the load tells of.

    A stored one is its row's security's (``known``). The load tells only the symbol it downloaded.
    """
    return f"""SELECT ticker AS t, 1 AS known, permaticker AS p, assumeNotNull(window_fetched) AS day
               FROM {IDENTITY} WHERE window_fetched IS NOT NULL
               UNION ALL
               SELECT x.1, 0, '', x.2
               FROM (SELECT arrayJoin(arrayZip({{fetched_s:Array(String)}}, {{fetched_day:Array(Date)}})) AS x)"""


def table_sql(prices: Sequence[str]) -> str:
    """The rows of ``ticker_identity`` (ADR 0142 rule 2), one per security, ticker and span.

    They are ``identity_sql``'s spans with ``held_to`` as the last day the name was held: the day before a rename
    took it away, and no later than a delisted security's last price or the end of its carry-on. A security
    ACTIONS says took a name after its last price has no known last day under it. Spans of one security and
    name that end on one day are one row, with the evidence of each. A stored placeholder in ``prices`` (those
    of ``sep`` and ``sfp`` that exist) has a row from its first to its last day.

    One holder has each fetch: the one it was stored with, and otherwise the security whose rename caused it. That
    is the last holder a rename gave the name to by that day, or, where no rename dates one, the security on the
    ticker list under the name. A stored one whose security has no row under the name any more goes to nobody, but
    one of a holder no list identified, which TICKERS has since named, is placed again by its day.

    Parameters: ``today``; the carry-ons (``carried_parameters``); ``fetched_s`` and ``fetched_day``, the symbols
    whose windows the load fetched and the days, in step.
    """
    never, always = NEVER, ALWAYS
    placeholders = "".join(
        f"""
        UNION ALL SELECT toString(ticker), toDate(`date`), toDate(`date`) FROM {name} FINAL
        WHERE ticker LIKE '{PLACEHOLDER}%'"""
        for name in prices
    )
    # ``h`` is a holder and ``f`` a fetch, as ``held`` and ``facts`` have them: the holder with the greatest has the fetch.
    # The security renamed can have been delisted by then, so the ticker list counts as much as a last day after the
    # fetch. No two are equal: a security has one row per name and last day.
    listed = f"has(splitByChar('+', {{h}}.4), '{TICKERS}')"
    fits = "({f}.1 = 1 AND {f}.2 = {h}.1, {h}.2 <= {f}.3, " f"{{h}}.3 >= {{f}}.3 OR {listed}, {{h}}.2, {listed}, {{h}}.3, {{h}}.1)"
    better = f"{fits.format(h='x', f='f')} > {fits.format(h='h', f='f')}"
    return f"""{identity_ctes()},
dated AS (
    SELECT s.p AS p, s.s AS s, s.held_from AS day_from, s.evidence AS evidence,
           if(l.p = '', {never}, greatest(l.last, e.until)) AS last,
           multiIf(s.held_to = {never}, {never}, s.evidence = '{NUMBERED}', last, s.held_to - 1) AS name_to,
           if(last < day_from, name_to, least(name_to, last)) AS day_to
    FROM {_carried("spans AS s LEFT JOIN lives AS l ON l.p = s.p")}
),
holdings AS (
    SELECT p, s, max(day_from) AS day_from, day_to,
           arrayStringConcat(arraySort(groupUniqArrayArray(splitByChar('+', evidence))), '+') AS evidence
    FROM dated GROUP BY p, s, day_to
    UNION ALL
    SELECT t, t, min(first), max(last), '{UNIDENTIFIED}'
    FROM (
        SELECT '' AS t, {always} AS first, {always} AS last WHERE 0{placeholders}
    ) GROUP BY t
),
named AS (SELECT s, groupArray((p, day_from, day_to, evidence)) AS held FROM holdings GROUP BY s),
fetched AS (
    SELECT t, groupArray((known, p, day)) AS facts FROM (
               {_fetched_facts()}
    ) GROUP BY t
)
SELECT h.1 AS permaticker, s AS ticker, nullIf(h.2, {always}) AS held_from, nullIf(h.3, {never}) AS held_to,
       h.4 AS evidence, nullIf(day, {always}) AS window_fetched
FROM (
    SELECT n.s AS s, arrayJoin(n.held) AS h,
           arrayMax(arrayPushBack(arrayMap(f -> f.3, arrayFilter(
               f -> (f.1 = 0 OR f.2 = h.1) AND NOT arrayExists(x -> {better}, n.held), w.facts)), {always})) AS day
    FROM named AS n LEFT JOIN (
        SELECT f.t AS t, arrayMap(x -> if(x.2 = '' AND NOT arrayExists(o -> o.1 = '', o.held), (0, '', x.3), x), f.facts) AS facts
        FROM fetched AS f INNER JOIN named AS o ON o.s = f.t
    ) AS w ON w.t = n.s
)"""


def build_table(client: Any, today: date, fetched: Mapping[str, str]) -> Dict[str, Any]:
    """Bring ``ticker_identity`` up to date (ADR 0142 rule 2), and write nothing else.

    ``fetched`` is the symbols whose windows the load downloaded after a rename, with the days. The rows are
    built in a second table, checked, and swapped in by one statement: a build that fails raises, and the
    rows before it stay. ``not_kept`` in the result has the fetches, stored or told, whose name has no
    row any more: the caller keeps them for the next build. The server stops a query that runs past
    ``BUILD_QUERY_SECONDS``.
    """
    # A server set to end a query at its limit with the rows it has so far would give a table that lacks some.
    settings = {**_settings(MEMORY_LIMIT), "max_execution_time": BUILD_QUERY_SECONDS, "timeout_overflow_mode": "throw"}
    present = _present(client, [*PRICE_TABLES, IDENTITY], settings)
    prices = [name for name in PRICE_TABLES if name in present]
    if IDENTITY not in present:
        raise RuntimeError(f"{IDENTITY} does not exist: apply the schema first")
    carried: List[Tuple[str, str]] = []
    if prices:
        found = client.query(carried_on_sql(prices), parameters={"today": today}, settings=settings).result_rows
        carried = [(row[0], str(row[3])) for row in found]
    told = {"fetched_s": list(fetched), "fetched_day": list(fetched.values())}
    client.command(f"DROP TABLE IF EXISTS {IDENTITY_NEW}", settings=settings)
    client.command(f"CREATE TABLE {IDENTITY_NEW} AS {IDENTITY}", settings=settings)
    client.command(
        f"INSERT INTO {IDENTITY_NEW} (permaticker, ticker, held_from, held_to, evidence, window_fetched)\n{table_sql(prices)}",
        parameters={"today": today, **carried_parameters(carried), **told}, settings=settings,
    )

    def one(sql: str) -> Tuple[Any, ...]:
        (row,) = client.query(sql, settings=settings).result_rows
        return tuple(row)

    rows, securities, spans, windows = one(
        f"SELECT count(), uniqExactIf(permaticker, evidence != '{UNIDENTIFIED}' AND permaticker != ''), "
        f"uniqExact((permaticker, ticker, ifNull(held_to, {NEVER}))), countIf(window_fetched IS NOT NULL) FROM {IDENTITY_NEW}"
    )
    listed, missing = one(
        f"SELECT uniqExact(p), uniqExactIf(p, p NOT IN (SELECT permaticker FROM {IDENTITY_NEW})) FROM ("
        f"SELECT toString(permaticker) AS p FROM (SELECT * FROM tickers FINAL WHERE `table` IN ({COMPANY_LISTS})) AS t "
        "WHERE ticker != '' AND permaticker != '')"
    )
    if not listed or missing or rows != spans:
        raise RuntimeError(
            f"{IDENTITY} was not replaced: {listed} securities on the ticker list, {missing} of them without a row, "
            f"and {rows - spans} rows repeat another's security, ticker and last day"
        )
    not_kept = client.query(
        f"SELECT t, toString(max(day)) FROM ({_fetched_facts()}) WHERE t NOT IN (SELECT ticker FROM {IDENTITY_NEW}) "
        "GROUP BY t ORDER BY t",
        parameters=told, settings=settings,
    ).result_rows
    client.command(f"EXCHANGE TABLES {IDENTITY_NEW} AND {IDENTITY}", settings=settings)
    client.command(f"DROP TABLE {IDENTITY_NEW}", settings=settings)
    return {
        "rows": int(rows), "securities": int(securities), "windows_fetched": int(windows),
        "carried_on": len(carried), "not_kept": {ticker: day for ticker, day in not_kept},
    }


def _send(answer: Any, mode: str, work: Callable[..., Dict[str, Any]], told: Sequence[Any]) -> None:
    """The process ``in_own_process`` starts: send ``work``'s result, or why it failed."""
    from sigmarail.config import app_config
    from sigmarail.database import get_client

    app_config.mode = mode
    try:
        answer.send((work(get_client(), *told), ""))
    except Exception as e:
        answer.send((None, str(e) or type(e).__name__))


def in_own_process(what: str, seconds: float, mode: str, work: Callable[..., Dict[str, Any]], *told: Any) -> Dict[str, Any]:
    """``work``, given a client on the database of ``mode`` and ``told``, in a process of its own stopped after ``seconds``.

    It raises if ``work`` fails, is stopped or dies; ``what`` names it in the message.
    """
    # A new interpreter, not a copy of this one: a copy would share the load's open connections.
    context = multiprocessing.get_context("spawn")
    answer, sending = context.Pipe(duplex=False)
    process = context.Process(target=_send, args=(sending, mode, work, told), daemon=True)
    try:
        process.start()
        # The process has its own end now. With this one closed, a process that dies ends the wait.
        sending.close()
        if not answer.poll(seconds):
            raise RuntimeError(f"{what} was stopped after {seconds} seconds")
        try:
            done, failure = answer.recv()
        except EOFError:
            process.join()
            raise RuntimeError(f"{what}'s process ended early, with exit code {process.exitcode}") from None
    finally:
        answer.close()
        if process.pid is not None:
            process.kill()
            process.join()
    if done is None:
        raise RuntimeError(failure)
    return done


def build_in_own_process(mode: str, today: date, fetched: Mapping[str, str]) -> Dict[str, Any]:
    """``build_table`` in a process of its own, stopped after ``BUILD_SECONDS``.

    The build swaps its table in itself, so a stopped one leaves the
    rows before it, unless the swap was already made; the next build drops what it left.
    """
    return in_own_process("the build", BUILD_SECONDS, mode, build_table, today, dict(fetched))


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


#: Which names a query reads: a condition on a ticker column, given the column.
Kept = Callable[[str], str]


def _in_piece(column: str) -> str:
    """The names of ``piece``: a range of them, so the sorting key skips most of a table, and a ticker's history is in one."""
    return f"{column} >= {{piece_from:String}} AND ({{piece:UInt32}} + 1 = {{pieces:UInt32}} OR {column} < {{piece_to:String}})"


def _piece_of(name: str) -> str:
    """The piece a name is in, from the first name of every piece but the first (``bounds_sql``)."""
    return f"arrayCount(b -> b <= {name}, {{bounds:Array(String)}})"


def of_holders(column: str) -> str:
    """Every name the query is told the holders of."""
    return f"{column} IN {{holder_s:Array(String)}}"


def of_sent(column: str) -> str:
    """The names of ``sent``: the rows' keys the query is sent, as ``ticker`` and the table's own key."""
    return f"{column} IN (SELECT ticker FROM sent)"


def _of_renamed(column: str) -> str:
    """Every name of the securities ``renamed`` lists."""
    return f"{column} IN {{renamed_s:Array(String)}}"


#: What a query is told of each holder of a name, in the order of ``held`` in ``_names_cte``.
HOLDER = {
    "p": "String", "held_from": "Date", "gave_up": "Date", "first_price": "Date", "first_fund": "Date", "last": "Date",
    "start": "Date", "current": "UInt8", "recorded": "Date", "end_prices": "Date", "end_fund": "Date",
    # The security's rows under this name fail the ownership terms (``failing_terms``): 0 until those are read.
    "fails_terms": "UInt8",
    # TICKERS says it is delisted. ``last`` can't say so where TICKERS has no last price.
    "delisted": "UInt8",
}


def _told_holders(name: str) -> str:
    """``name``: ``_names_cte`` as the query is told of it, for the names it reads and no others."""
    arrays = ", ".join(f"{{holder_{column}:Array({kind})}}" for column, kind in HOLDER.items())
    held = ", ".join(f"x.{at}" for at in range(3, 3 + len(HOLDER)))
    return f"""{name} AS (
    SELECT x.1 AS s, uniqExact(x.3) = 1 AS solo, any(x.2) = 1 AS crowded, any(m.moves) AS moves, groupArray(({held})) AS held
    FROM (SELECT arrayJoin(arrayZip({{holder_s:Array(String)}}, {{holder_crowded:Array(UInt8)}}, {arrays})) AS x) AS h
    LEFT JOIN (
        SELECT y.1 AS s, groupArray((y.2, y.3)) AS moves
        FROM (SELECT arrayJoin(arrayZip({{move_s:Array(String)}}, {{move_day:Array(Date)}}, {{move_p:Array(String)}})) AS y)
        GROUP BY s
    ) AS m ON m.s = x.1
    GROUP BY s
)"""


# The other lists of ``told_names``. All are parameters and not subqueries, because ClickHouse works a subquery out
# again at every place that uses it, and the names and their holders take 2 seconds and 200 MB each time.
TOLD_CTES = """renamed AS (
    -- ``rank`` orders a security's names: its current ticker last, and before it the name given up last.
    SELECT x.1 AS p, x.2 AS s, x.3 = 1 AS now, x.4 AS given, (now, given) AS rank, x.5 AS took
    FROM (SELECT arrayJoin(arrayZip({renamed_p:Array(String)}, {renamed_s:Array(String)}, {renamed_now:Array(UInt8)},
                                    {renamed_given:Array(Date)}, {renamed_took:Array(Date)})) AS x)
),
siblings AS (
    SELECT x.1 AS t, x.2 AS p, x.3 AS n
    FROM (SELECT arrayJoin(arrayZip({sibling_t:Array(String)}, {sibling_p:Array(String)}, {sibling_n:Array(String)})) AS x)
)"""


def bounds_sql() -> str:
    """The first name of every piece but the first, with as many names in each. They decide only how even the pieces are."""
    return f"""{identity_ctes()}
SELECT arrayMap(i -> names[intDiv(i * length(names), {{pieces:UInt32}}) + 1], range(1, {{pieces:UInt32}})) AS bounds
FROM (SELECT arraySort(groupUniqArray(s)) AS names FROM spans)"""


def holders_sql() -> str:
    """Every name with its holders and the moves filed under it: ``_names_cte``, which the queries for rows are told of."""
    return f"""{identity_ctes()},
filed AS (SELECT n AS s, groupArray((d, p)) AS moves FROM owned GROUP BY n),
{_names_cte("names", True)}
SELECT s, crowded, moves, held, {_piece_of("s")} AS piece FROM names ORDER BY s"""


def renamed_sql() -> str:
    """Every name of each security with several (``p``, ``s``), and the ``piece`` its security is in.

    ``now`` marks its current ticker and ``took`` the day a rename gave it that one; ``given`` is the day it gave the name up.
    """
    return f"""{identity_ctes()}
SELECT p, s, max(current) AS now, max(gave_up) AS given, maxIf(held_from, current) AS took,
       modulo(cityHash64(p), {{pieces:UInt32}}) AS piece
FROM spans WHERE p IN (SELECT p FROM spans WHERE p != '' GROUP BY p HAVING uniqExact(s) > 1)
GROUP BY p, s ORDER BY p, s"""


def siblings_sql() -> str:
    """For each name that several held (``t``), its known holders (``p``) and each one's other names (``n``).

    An empty ``n`` stands for the name itself, so that a holder with no other name still lists it.
    ``piece`` is the name's own, and ``security_pieces`` those of its holders.
    """
    return f"""{identity_ctes()}
SELECT t, p, n, {_piece_of("t")} AS piece,
       groupUniqArray(modulo(cityHash64(p), {{pieces:UInt32}})) OVER (PARTITION BY t) AS security_pieces
FROM (
    SELECT DISTINCT a.t AS t, a.p AS p, if(b.s = a.t, '', b.s) AS n
    FROM (SELECT DISTINCT p, s AS t FROM spans WHERE p != ''
          AND s IN (SELECT s FROM spans GROUP BY s HAVING uniqExact(p) > 1)) AS a
    INNER JOIN (SELECT DISTINCT p, s FROM spans) AS b ON b.p = a.p
)
ORDER BY t, p, n"""


def differs(a: str, b: str) -> str:
    """Whether two prices or values disagree by ADR 0024 rule 3's tolerance: more than $0.01 and more than 0.1% apart."""
    return (
        f"round(abs({a} - {b}), 6) > "
        f"greatest({CLOSEUNADJ_ABS_TOLERANCE}, {CLOSEUNADJ_REL_TOLERANCE} * greatest({a}, {b}))"
    )


def _backup_join(table: VendorTable, kept: Kept) -> str:
    """Rows a rename moved to this name, where that rename is logged, or a reviewed list moved here."""
    keys = ", ".join(f"`{k}`" for k in table.key)
    on = " AND ".join(f"b.`{k}` = r.`{k}`" for k in table.key)
    source = f"source_table = '{table.name}' AND " if table.shared_backup else ""
    return f"""
        LEFT JOIN (
            SELECT toString(new_ticker) AS t, {keys}, max(rename_date) AS b_day,
                   argMax(toString(reason), rename_date) AS b_kind
            FROM {table.backup}
            WHERE {source}{kept('new_ticker')}
              AND (reason = 'reassigned' OR (reason = 'moved' AND (toString(ticker), toString(new_ticker), rename_date) IN (
                  SELECT toString(old_ticker), toString(new_ticker), rename_date FROM {table.log}
                  WHERE source_table = '{table.name}')))
            GROUP BY t, {keys}
        ) AS b ON b.t = r.t AND {on}"""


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
                                   if(taken = {never}, {never}, taken + {LATE_DAYS}), toUInt8(0), h.11),
                    held0, arrayMap(h -> arrayMin(arrayPushBack(
                        arrayMap(x -> x.7, arrayFilter(x -> x.1 != h.1 AND x.7 > h.10, held0)), {never})), held0)) AS held
    FROM (
        SELECT s.s AS s, uniqExact(s.p) = 1 AS solo, count() > {MOST_HOLDERS} AS crowded,
               groupArray({MOST_HOLDERS})((s.p, s.held_from, s.gave_up, if(l.p = '', {always}, l.first_price),
                           if(l.p = '', {always}, l.first_fund), if(l.p = '', {never}, {last}),
                           if(s.held_from != {always}, s.held_from, if(l.p = '', {always}, l.first_price)),
                           s.current, if(l.p = '', {always}, l.recorded), if(l.p = '', {never}, {alive}),
                           if(l.p = '', 0, l.delisted))) AS held0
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
    """``names``: each name with its holders (``_told_holders``).

    For a fundamentals table, a delisted security's later rows also stop being its own where prices no
    known security explains appear under the name (rule 4, **Life**). ``stops`` has the first such day after
    each last price or carry-on, from the ``prices`` tables (those of ``sep`` and ``sfp`` that exist): a row that no
    identified holder could own by the price tables' rule, or that was moved from this name to a placeholder
    (ADR 0145). A security with no last price has no stop: those prices could be its own.
    """
    never = NEVER
    held = _told_holders("names" if table.prices or not prices else "holders_of")
    if table.prices or not prices:
        return held
    stored = " UNION ALL ".join(f"SELECT toString(ticker) AS t, `date` AS day FROM {name}" for name in prices)
    return f"""{held},
names AS (
    -- ``stops``: for each holder in ``held``, in that order, the first unexplained day after its last price.
    SELECT s, any(solo) AS solo, any(crowded) AS crowded, any(moves) AS moves,
           minForEach(arrayMap(h -> if(unexplained AND h.6 != {never} AND day > h.6, day, {never}), held0)) AS stops,
           arrayMap((h, stop) -> (h.1, h.2, h.3, h.4, h.5, h.6, h.7, h.8, h.9, h.10,
                                  if(stop = {never}, h.11, least(h.11, stop - 1)), h.12, h.13), any(held0), stops) AS held
    FROM (
        SELECT k.s AS s, k.solo AS solo, k.crowded AS crowded, k.moves AS moves, k.held AS held0, r.day AS day,
               r.unknown OR NOT arrayExists(
                   h -> h.1 != '' AND day >= h.4 AND day <= h.10 AND (h.3 = {never} OR day <= h.3 + {LATE_DAYS}), k.held
               ) AS unexplained
        FROM (
            SELECT startsWith(t, '{PLACEHOLDER}') AS unknown, if(unknown, splitByChar(':', t)[3], t) AS s, day
            FROM ({stored})
            WHERE t LIKE '{PLACEHOLDER}%' OR t IN {{holder_s:Array(String)}}
        ) AS r RIGHT JOIN holders_of AS k ON k.s = r.s
    ) GROUP BY s
)"""


def _could_sql(table: VendorTable, kept: Kept, backup: bool, carry: Mapping[str, str], sent: bool = False) -> str:
    """The rows under the names ``kept`` selects, each with who could own it and what a backup and the stamp say.

    ``carry`` names further columns each row keeps, with what each is in the table; rows alike in all of
    them are counted together (``c``). ``backup`` is whether the table's rename backup and log exist. With ``sent``, only
    the rows whose key is in the table of that name are read, though a life still reaches back over every stored row.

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

    No lambda captures an array that grows with a ticker's rows: ClickHouse copies a captured array once per element.
    """
    never, always = NEVER, ALWAYS
    stamp = f"if(lastupdated = toStartOfDay(lastupdated), toDate(lastupdated), {always})" if table.stamped else always
    keys = "".join(f", `{k}`" for k in table.key if k != "date")
    extra = "".join(f", {expression} AS {name}" for name, expression in carry.items())
    names_of = "".join(f", {name}" for name in carry)
    from_g = "".join(f", g.{name} AS {name}" for name in carry)
    proof = "b.b_kind AS b_kind, b.b_day AS b_day" if backup else f"'' AS b_kind, {always} AS b_day"
    only = f" AND (ticker, `date`{keys}) IN (SELECT ticker, `date`{keys} FROM sent)" if sent else ""
    rows = f"""
        SELECT r.t AS t, toDate(r.`date`) AS day, r.stamp AS stamp, {proof}{"".join(f", r.{name} AS {name}" for name in carry)}, count() AS c
        FROM (SELECT toString(ticker) AS t, `date`{keys}, {stamp} AS stamp{extra} FROM {table.name} FINAL WHERE {kept('ticker')}{only}
        ) AS r{_backup_join(table, kept) if backup else ''}
        GROUP BY t, day, stamp, b_kind, b_day{names_of}"""
    if table.prices:
        # ``back``: the start of the unbroken block of rows that ends at the security's first price. A few rows that are
        # sent need it only where one is dated before that price.
        early = """ AND ticker IN (
                        SELECT k.s FROM names AS k INNER JOIN (SELECT ticker AS t, min(`date`) AS day FROM sent GROUP BY t) AS m
                        ON m.t = k.s WHERE k.solo AND m.day < k.held[1].4)""" if sent else ""
        names = f"""(
            SELECT t, held, moves, solo, crowded,
                   if(solo AND start != {always}, ds[arrayMax(arrayFilter(
                       (i, gap) -> i <= pos AND (i = 1 OR gap > {GAP_DAYS}), arrayEnumerate(ds),
                       arrayDifference(arrayMap(d -> toInt32(d), ds))
                   ))], {always}) AS back
            FROM (
                SELECT k.s AS t, k.held AS held, k.moves AS moves, k.solo AS solo, k.crowded AS crowded, k.held[1].4 AS start,
                       arraySort(arrayDistinct(arrayPushBack(x.days, start))) AS ds, indexOf(ds, start) AS pos
                FROM names AS k LEFT JOIN (
                    SELECT toString(ticker) AS t, groupUniqArray(toDate(`date`)) AS days
                    FROM {table.name} FINAL WHERE {kept('ticker')}{early} GROUP BY t
                ) AS x ON x.t = k.s
            )
        ) AS n ON n.t = g.t"""
        covers = f"g.day >= if(n.solo AND n.back != {always}, least(h.4, n.back), h.4) AND g.day <= h.10"
    else:
        names = "names AS n ON n.s = g.t"
        covers = "g.day >= h.5 AND g.day <= h.11"
    return f"""
    SELECT t, day, c, ph, could, held, crowded, b_kind{names_of}, holders, holder,
           if(holder != '' AND length(could) > 1 AND has(could, holder) AND took != {always}
              AND stamp > took, holder, '') AS by_stamp,
           -- Which backup rows prove anything is said once, in the join's WHERE: a
           -- logged move names the one security renamed that day under this ticker, and
           -- the reviewed list names the holder it moved the row to.
           multiIf(b_kind = '', '', b_kind = 'moved', if(length(movers) = 1, movers[1], ''), holder) AS named,
           if(named != '' AND has(could, named), named, '') AS by_backup
    FROM (
        SELECT g.t AS t, g.day AS day, g.c AS c, g.stamp AS stamp, g.b_kind AS b_kind{from_g},
               n.held AS held, n.crowded AS crowded,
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
    )"""


def _owned_sql(
    table: VendorTable, kept: Kept, backup: bool, carry: Optional[Mapping[str, str]] = None,
    sent: bool = False, new: bool = False,
) -> str:
    """The rows of ``_could_sql`` with rule 4's answer for each: ``found`` and, where there is one, ``owner``.

    Two proofs join the backup and the stamp here:

    - **The others are elsewhere** (``by_elsewhere``; ``sep``, ``sfp`` and ``daily``). ``siblings`` lists every
      other name of each security that held a name read here. Their rows are read whatever piece those names are
      in, and count where only their security could own them or a backup or stamp proves it. A security is elsewhere
      only if it has such a row that day and none of them agrees with this one or is blank or 0. One that isn't known
      never is. With every possible owner elsewhere, each is proven by the others, so the proofs disagree.
    - **The prices' owner** (``by_prices``; the fundamentals tables), from the spans the query is told of
      (``price_owners_sql``) as ``priced_t``, ``priced_p``, ``priced_from`` and ``priced_to``, in step. They prove no
      row dated before the first price of another security that could own it, or that has none: a company files
      before it is listed, when no price can show it.

    A row with several proofs that agree is counted under the first of: backup, others elsewhere,
    prices, stamp. So ``proven_stamp`` is a row that rests on the stamp alone.

    In a fundamentals table a row dated before its owner's first price or quarter (``in_margin``) also needs
    ADR 0132 rule 2's ownership terms, whatever else proves it. It is ``start_unproven`` where the owner's rows under
    the name fail them (``failing_terms``), or where another holder gave the name up by a rename no more than
    92 days before it; if the owner gave the name up by a rename too, an earlier row is unproven as well. Its
    ``owner`` is then empty, so no other query gives the security that row, and it stays in ``could``: it still
    counts as a possible owner. ``owned_by`` names it all the same.

    ``sent`` is ``_could_sql``'s. ``new`` is for rows the vendor has just sent (rule 3): each is the ticker's current
    holder's whatever its date, so no proof is read, and it is nobody's outside that security's life. The ownership
    terms hold for it too.
    """
    never, always = NEVER, ALWAYS
    carry = dict(carry or {})
    names_of = "".join(f", {name}" for name in carry)
    elsewhere, prices, listed, joined = "CAST([], 'Array(String)')", "''", "0", ""
    several = bool(table.value) and not new
    if several:
        carry["v"] = f"toFloat64(ifNull({table.value}, 0))"
        joined = f"""
        LEFT JOIN (
            SELECT q.t AS t, o.day AS day, groupArray((o.owner, o.v)) AS own
            FROM (
                SELECT t AS n, day, v,
                       multiIf(ph OR crowded OR (by_backup != '' AND by_stamp != '' AND by_backup != by_stamp), '',
                               by_backup != '', by_backup, by_stamp != '', by_stamp,
                               length(could) = 1, could[1], '') AS owner
                FROM ({_could_sql(table, lambda column: f"{column} IN {{sibling_n:Array(String)}}", backup, {"v": carry["v"]})})
                WHERE owner != ''
            ) AS o INNER JOIN siblings AS q ON q.n = o.n AND q.p = o.owner
            GROUP BY t, day
        ) AS w ON w.t = a.t AND w.day = a.day"""
        elsewhere = f"""multiIf(
                       length(could) < 2 OR NOT v > 0 OR empty(w.own), [],
                       empty(arrayFilter(p -> NOT has(away, p), could) AS here), could,
                       length(here) = 1 AND here[1] != '', here, [])"""
    elif not (table.prices or new):
        joined = """
        LEFT JOIN (
            SELECT x.1 AS t, groupArray((x.2, x.3, x.4)) AS spans_of
            FROM (SELECT arrayJoin(arrayZip({priced_t:Array(String)}, {priced_p:Array(String)},
                                            {priced_from:Array(Date)}, {priced_to:Array(Date)})) AS x) GROUP BY t
        ) AS w ON w.t = a.t"""
        prices = "arrayFirst(x -> a.day >= x.2 AND a.day <= x.3, w.spans_of).1"
        listed = f"NOT arrayExists(h -> h.1 != priced AND has(could, h.1) AND (h.4 = {always} OR day < h.4), held)"
    away = (
        f"arrayFilter(p -> NOT arrayExists(x -> x.1 = p AND NOT (x.2 > 0 AND {differs('x.2', 'v')}), w.own), "
        "arrayDistinct(arrayMap(x -> x.1, w.own)))"
    ) if several else "''"
    in_margin = fails = "0"
    if not table.prices:
        in_margin = f"mine.9 != {always} AND day < mine.9"
        fails = f"""in_margin AND (mine.12 OR arrayExists(
               h -> h.1 != owned_by AND h.3 < gave_up AND day <= h.3 + {LATE_DAYS} AND (day >= h.3 OR gave_up != {never}), held))"""
    if new:
        answers = """length(a.holders) > 1, 'two_current_holders',
                   a.holder = '', 'no_current_holder',
                   has(a.could, a.holder), 'current_holder',
                   'outside_life'"""
    else:
        answers = """length(proofs) > 1, 'proofs_disagree',
                   length(could) = 1 AND could[1] != '', 'one_owner',
                   length(could) < 2, if(arrayExists(h -> h.1 != '' AND h.3 = {never}, a.held), 'no_owner', 'no_current_holder'),
                   a.by_backup != '', 'proven_backup',
                   notEmpty(by_elsewhere), 'proven_elsewhere',
                   by_prices != '', 'proven_prices',
                   a.by_stamp != '', 'proven_stamp',
                   'two_could_own'""".replace("{never}", never)
    return f"""
    SELECT t, day, c, ph, could, held, b_kind{names_of}, owned_by, mine, {in_margin} AS in_margin,
           arrayMax(h -> if(h.1 = owned_by, h.3, {always}), arrayPushBack(held, mine)) AS gave_up, {fails} AS fails,
           if(fails, 'start_unproven', answer) AS found, if(fails, '', owned_by) AS owner
    FROM (
    SELECT t, day, c, ph, could, held, b_kind{names_of}, answer, holder,
           multiIf(answer = 'one_owner', could[1], answer = 'current_holder', holder, startsWith(answer, 'proven_'), proofs[1], '') AS owned_by,
           arrayFirst(h -> h.1 = owned_by, held) AS mine
    FROM (
        SELECT a.t AS t, a.day AS day, a.c AS c, a.ph AS ph, a.could AS could, a.held AS held, a.b_kind AS b_kind, a.holder AS holder
               {"".join(f", a.{name} AS {name}" for name in carry)},
               {away} AS away, {elsewhere} AS by_elsewhere,
               {prices} AS priced, if(length(could) > 1 AND has(could, priced) AND {listed}, priced, '') AS by_prices,
               arrayDistinct(arrayFilter(p -> p != '', arrayConcat([a.by_backup, a.by_stamp, by_prices], by_elsewhere))) AS proofs,
               multiIf(
                   a.ph, 'placeholder',
                   a.crowded, 'not_worked_out',
                   {answers}) AS answer
        FROM ({_could_sql(table, kept, backup, carry, sent)}
        ) AS a{joined}
    ))"""


def _ctes(table: VendorTable, prices: Sequence[str]) -> str:
    return f"""WITH {TOLD_CTES},
{_held_ctes(table, prices)}"""


def run_ends_sql(kept: Kept) -> str:
    """The days on which a run of unmatched rows under a name (``s``) ends, whatever its rows (rule 5).

    Each is the first day of what follows. ACTIONS files a listing, delisting or rename under the company's latest ticker.
    ``contraticker`` has the name a listing or rename was for, and a delisting's is the ticker itself, with the bare name
    of a numbered key. A delisting's date is the last day of prices, so what follows starts the day after.
    """
    return f"""
    SELECT s, groupUniqArray(day) AS days
    FROM (
        SELECT arrayJoin([name, extract(name, '{NUMBERED_KEY}')]) AS s, day
        FROM (
            SELECT if(action = 'delisted', toString(ticker), ifNull(toString(contraticker), '')) AS name,
                   toDate(date) + (action = 'delisted') AS day
            FROM actions FINAL
            WHERE action IN ('listed', 'delisted', 'tickerchangefrom', 'tickerchangeto') AND date <= {{today:Date}}
        )
    ) WHERE {kept('s')} GROUP BY s"""


def outcome_sql(table: VendorTable) -> str:
    """What each row of ``_owned_sql`` counts as once the refused renames (``refused_p``, ``refused_s``) are known, and its owner."""
    start = "4" if table.prices else "5"
    return f"""multiIf(
                       owned_by = '', found,
                       has(arrayZip({{refused_p:Array(String)}}, {{refused_s:Array(String)}}), (owned_by, t)), 'refused_rename',
                       found = 'one_owner' AND mine.{start} = {ALWAYS}, 'one_owner_life_unknown',
                       found) AS outcome,
                   if(outcome = 'refused_rename', owned_by, owner) AS owner"""


def piece_sql(table: VendorTable, backup: bool = True, prices: Sequence[str] = PRICE_TABLES) -> str:
    """One piece of one table, as one row of counts.

    Parameters: ``today``, ``pieces``, ``piece``, ``examples``; the names no rename may join
    (``refused_renames``) as ``refused_p`` and ``refused_s`` (security and old name, in step);
    the carry-ons (``carried_on_sql``) as ``carried_p`` and ``carried_to`` (security and last day, in step);
    what ``told_names`` gives the piece; and for a fundamentals table the spans ``_owned_sql`` names.

    A piece is the tickers from ``piece_from`` up to ``piece_to``, which is not in it, so a ticker's whole history is
    read together. The first piece has no lower limit and the last no upper one: every stored ticker is in one piece. ``backup`` is whether
    the table's rename backup and log exist, and ``prices`` which of ``sep`` and ``sfp`` do.
    """
    always = ALWAYS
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
        f"sum(arrayCount((x, y, new) -> x.2 AND (NOT y.2 OR x.1 - y.1 > {gap} OR new > y.1), seq, "
        f"arrayResize(arrayPushFront(seq, ({always}, toUInt8(0))), length(seq)), begun)) AS runs_{gap}"
        for gap in RUN_GAPS
    )
    to_placeholder = ", ".join(f"'{o}'" for o in TO_PLACEHOLDER)
    owned = ", ".join(f"'{o}'" for o in OWNED)
    # Rule 4, **Life**: rows a delisted security is given with no limit. A price table's end with its prices.
    late = "0" if table.prices else f"mine.13 AND (mine.6 = {NEVER} OR day > mine.6 + {LATE_DAYS})"
    return f"""{_ctes(table, prices)}
SELECT count() AS tickers, sum(n) AS rows, sum(n_margin) AS in_start_margin, sum(n_late) AS after_last_price, {runs},
       {sums}
FROM (
    -- ``begun``: for each row in ``seq``, the last day up to it on which ACTIONS ends a run under the name.
    SELECT a.*, arrayMap(x -> arrayMax(arrayPushBack(arrayFilter(d -> d <= x.1, e.days), {always})), a.seq) AS begun
    FROM (
    SELECT t, sum(c) AS n, sum(mc) AS n_margin, sum(lc) AS n_late,
           arraySort(groupArrayIf((day, unmatched), NOT ph)) AS seq,
           {per_ticker}
    FROM (
        SELECT t, day, ph, outcome, could, owner, sum(c) AS c, sum(mc) AS mc, sum(lc) AS lc,
               toUInt8(max(outcome IN ({to_placeholder})) OVER (PARTITION BY t, day)) AS unmatched
        FROM (
            SELECT t, day, c, ph, could,
                   {outcome_sql(table)},
                   c * (outcome IN ({owned}) AND in_margin) AS mc,
                   c * (outcome IN ({owned}) AND {late}) AS lc
            FROM ({_owned_sql(table, _in_piece, backup)}
            )
        )
        GROUP BY t, day, ph, outcome, could, owner
    )
    GROUP BY t
    ) AS a LEFT JOIN ({run_ends_sql(_in_piece)}
    ) AS e ON e.s = a.t
)"""


def price_owners_sql(table_backups: Mapping[str, bool]) -> str:
    """The days on which a ticker's prices prove who owns its fundamentals rows (rule 4, **The prices' owner**).

    One row per span: on each of its days there is a ``sep`` or ``sfp`` row under the ticker within ten days, and
    every such row is this one security's. A row nobody owns, one that rests on the stamp alone, one stored under a
    name that isn't its owner's current ticker, and two owners on one day all block it. So does a row dated before its
    owner last took the name, if another security that could own it held the name that day: the row came to the name
    later, and doesn't show whose filings were there. A holder with no first price held it from the start. Whether
    rule 6 refuses the row's rename doesn't matter. Only names several held are read: the others need no proof.

    Parameters: those of ``piece_sql`` but ``examples`` and the refused names. ``table_backups`` has each price table
    that exists, and whether its backup and log do.
    """
    tables = [t for t in TABLES if t.name in table_backups]

    def shared(column: str) -> str:
        return f"{column} IN {{sibling_t:Array(String)}}"

    held_then = (
        f"h.1 != owner AND has(could, h.1) AND (h.4 = {ALWAYS} OR day >= greatest(h.4, h.2)) AND day <= least(h.6, h.3)"
    )
    proves = f"""found != 'proven_stamp' AND arrayExists(h -> h.1 = owner AND h.8, held)
                 AND NOT (day < arrayMax(arrayMap(h -> if(h.1 = owner, h.2, {ALWAYS}), held)) AND arrayExists(h -> {held_then}, held))"""
    rows = " UNION ALL ".join(
        f"SELECT t, day, if({proves}, owner, '') AS p FROM ({_owned_sql(t, shared, table_backups[t.name])})"
        for t in tables
    )
    return f"""{_ctes(tables[0], tuple(table_backups))}
SELECT t AS ticker, p AS permaticker, first AS first_day, last AS last_day
FROM (
    SELECT t, p, greatest(run[1] - {GAP_DAYS}, before + {GAP_DAYS + 1}) AS first,
           least(run[-1] + {GAP_DAYS}, after - {GAP_DAYS + 1}) AS last
    FROM (
        SELECT t, p, before, after,
               -- Every day between two rows this close has one of them within ten days.
               arrayJoin(arraySplit((d, gap) -> gap > {2 * GAP_DAYS + 1}, days, arrayDifference(arrayMap(d -> toInt32(d), days)))) AS run
        FROM (
            SELECT t, p, days, lagInFrame(days[-1], 1, {ALWAYS}) OVER same AS before,
                   leadInFrame(days[1], 1, {NEVER}) OVER same AS after
            FROM (
                SELECT t, any(p) AS p, block, arraySort(groupArray(day)) AS days
                FROM (
                    SELECT t, day, p, sum(changed) OVER (PARTITION BY t ORDER BY day) AS block
                    FROM (
                        SELECT t, day, p, p != lagInFrame(p, 1, '-') OVER (PARTITION BY t ORDER BY day) AS changed
                        FROM (SELECT t, day, if(uniqExact(p) = 1, any(p), '') AS p FROM ({rows}) GROUP BY t, day)
                    )
                ) GROUP BY t, block
            )
            WINDOW same AS (PARTITION BY t ORDER BY block ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
        )
        WHERE p != ''
    )
    WHERE first <= last
)
ORDER BY ticker, first_day"""


def joins_sql(table: VendorTable, backup: bool, prices: Sequence[str], daily: Optional[bool] = None) -> str:
    """What rule 6 does with each name a security held: one row per security and name other than its current ticker.

    A piece here is a share of the securities with several names, so all of one security's rows are read together,
    whatever names they are under. ``rows`` are those rule 4 gives the security under the name; ``backed_up`` those whose
    key it also has under a later name, which stay out of the join and go to the rename backup. A
    refused rename joins none, so the caller leaves its names out of both.

    For ``sep`` and ``sfp``: on the ``shared`` dates the security has a row under a later name too, and
    on ``differing`` of them ``closeunadj`` disagrees; ``no_factor`` says that rows would move and no factor can
    rescale them (ADR 0024 rule 3): with no shared date, only the splits in ACTIONS could give one.
    ``splits_disagree`` says that rows would move by a factor, the one on the latest shared date, that is over 1% from
    what those splits predict for that date's row. Both read the splits under every name the security had
    (``chain_splits``). One dated while another known security held the name (``contested``) is left out if this one had
    given the name up by then, or its life had ended. Otherwise it could be either's: it counts if ACTIONS has a split
    that day under another name this security held then, and has no usable ratio if not. Another security holds the
    name from its first price or the day ACTIONS says it took it; with neither date it is not counted. Listings on one date with
    ratios within 1% are one split. If they are further apart, or one is blank or 0, the split has no usable ratio
    either: it predicts nothing, and gives no factor.

    For ``sf3``: ``not_resent`` are the rows no later name holds, in a quarter for which the vendor has sent rows of
    this security under its current ticker (not ones a rename moved there), inside the window it sent again after the
    security took that ticker: from the earliest ``daily`` row sent after that day, to that day (ADR 0132 rule 3).
    ``daily`` is whether ``daily``'s rename backup exists, or None where ``daily`` doesn't.
    """
    always = ALWAYS
    key = ", ".join("day" if k == "date" else f"k_{k}" for k in table.key)
    carry = {f"k_{k}": f"`{k}`" for k in table.key if k != "date"}
    ctes, more, windows, join, after = _ctes(table, prices), "", "", "", ("", "")
    if table.name in PRICE_TABLES:
        carry.update({
            "cu": "toFloat64(ifNull(closeunadj, 0))", "cl": "toFloat64(ifNull(close, 0))",
            "ca": "toFloat64(ifNull(closeadj, 0))",
            "basis": f"greatest(toDate(`date`), ifNull(toDate(lastupdated), {always}))",
        })
        windows = """,
               argMax((cu, cl, ca), rank) OVER same_key AS kept"""
        join = """
        LEFT JOIN chain_splits AS z ON z.p = o.owner"""

        ctes += f""",
chain_splits AS (
    -- One split a date. Its ratio is 0, not usable, where two listings are over 1% apart or one is not usable.
    SELECT p, groupArray((day, if(most - least <= {FACTOR_CHECK_TOLERANCE} * most, most, 0))) AS splits
    FROM (
        SELECT p, day, min(usable) AS least, max(usable) AS most
        FROM (
            SELECT p, day, contested, given,
                   if(contested AND uniqExactIf(s, holds) OVER (PARTITION BY p, day) <= toUInt8(holds), 0, ratio) AS usable
            FROM (
                SELECT r.p AS p, a.s AS s, a.day AS day, a.ratio AS ratio,
                       arrayFilter(h -> a.day >= greatest(h.4, h.2) AND a.day <= h.6 AND a.day < h.3, n.held) AS holding,
                       arrayExists(h -> h.1 NOT IN ('', r.p) AND (h.4 != {always} OR h.2 != {always}), holding)
                           AS contested,
                       arrayExists(h -> h.1 = r.p, holding) AS holds,
                       NOT holds AND arrayExists(h -> h.1 = r.p AND (h.3 <= a.day OR h.6 < a.day), n.held) AS given
                FROM (
                    SELECT toString(ticker) AS s, toDate(date) AS day, ifNull(toFloat64(value), 0) AS ratio
                    FROM actions FINAL WHERE action = 'split' AND {_of_renamed("ticker")}
                ) AS a INNER JOIN renamed AS r ON r.s = a.s INNER JOIN names AS n ON n.s = a.s
            )
        ) WHERE NOT (contested AND given)
        GROUP BY p, day
    ) GROUP BY p
)"""

        def by_splits(basis: str, splits: str) -> str:
            """The factor the splits after ``basis`` give a row stored then; 0 where one has no usable ratio."""
            return (
                f"if(arrayExists(x -> x.1 > {basis} AND NOT (x.2 > 0 AND isFinite(x.2)), {splits}), 0, arrayProduct("
                f"arrayPushBack(arrayMap(x -> 1 / x.2, arrayFilter(x -> x.1 > {basis} AND x.2 > 0, {splits})), 1)))"
            )

        split = by_splits("basis", "splits")
        more = f""",
       countIf(held) AS shared, countIf(held AND {differs('cu', 'kept.1')}) AS differing,
       argMaxIf((cl, ca, kept.2, kept.3, basis), day, held) AS latest,
       argMinIf((cl, kept.2), day, held) AS earliest,
       minIf({split}, NOT held) AS least_split, maxIf({split}, NOT held) AS most_split,
       multiIf(rows = shared, 0,
               shared = 0, least_split = 0 OR most_split - least_split > {FACTOR_TOLERANCE} * most_split,
               least(latest.1, latest.2, latest.3, latest.4) <= 0, 1,
               earliest.1 > 0 AND earliest.2 > 0
               AND abs((latest.3 / latest.1) / (earliest.2 / earliest.1) - 1) > {FACTOR_CHECK_TOLERANCE}) AS no_factor"""
        after = (f"""
SELECT permaticker, ticker, rows, backed_up, shared, differing, no_factor,
       {by_splits("latest.5", "z.splits")} AS predicted,
       rows > shared AND shared > 0 AND predicted > 0 AND least(latest.1, latest.3) > 0
       AND abs(latest.3 / latest.1 / predicted - 1) > {FACTOR_CHECK_TOLERANCE} AS splits_disagree
FROM (""", """
) AS j LEFT JOIN chain_splits AS z ON z.p = j.permaticker""")
    elif table.name == "sf3" and daily is not None:
        moved = (
            "\n          AND (toString(ticker), date) NOT IN (SELECT toString(new_ticker), date FROM daily_rename_backup "
            "WHERE reason = 'moved')" if daily else ""
        )
        ctes += f""",
sent_again AS (
    SELECT n.p AS p, n.took AS took, min(d.day) AS first
    FROM (
        SELECT toString(ticker) AS s, toDate(date) AS day, toDate(lastupdated) AS sent FROM daily FINAL
        WHERE ticker IN (SELECT s FROM renamed WHERE now AND took != {always}){moved}
    ) AS d INNER JOIN (SELECT p, s, took FROM renamed WHERE now) AS n ON n.s = d.s
    WHERE d.day <= n.took AND d.sent > n.took
    GROUP BY p, took
)"""
        windows = """,
               max(n.now AND o.b_kind != 'moved') OVER (PARTITION BY owner, day) AS sent"""
        join = "\n        LEFT JOIN sent_again AS z ON z.p = o.owner"
        more = f""",
       countIf(NOT held AND sent AND z_first != {always} AND day >= z_first AND day <= z_took) AS not_resent"""
    columns = {
        "sep": ", o.cu AS cu, o.cl AS cl, o.ca AS ca, o.basis AS basis, z.splits AS splits",
        "sf3": ", z.first AS z_first, z.took AS z_took" if daily is not None else "",
    }.get("sep" if table.name in PRICE_TABLES else table.name, "")
    return f"""{ctes}{after[0]}
SELECT owner AS permaticker, t AS ticker, count() AS rows, countIf(held) AS backed_up{more}
FROM (
    SELECT o.owner AS owner, o.t AS t, o.day AS day, n.now AS now, n.rank AS rank{columns},
           max(rank) OVER same_key > rank AS held{windows}
    FROM (SELECT * FROM ({_owned_sql(table, _of_renamed, backup, carry)}) WHERE owner != '') AS o
    INNER JOIN renamed AS n ON n.p = o.owner AND n.s = o.t{join}
    WINDOW same_key AS (PARTITION BY owner, {key})
)
WHERE NOT now
GROUP BY owner, t{after[1]}"""


def values_sql(backup: bool, prices: Sequence[str]) -> str:
    """The ``sf1`` test of rule 6: per security and old name, the periods it has under that name and a later one.

    ``shared`` counts them and ``differing`` those where no filing under the one has the revenue, assets and net
    income of a filing under the other, compared as ADR 0132 rule 2 does (``evidence_sql``): a filing with none of
    the three known shows nothing, and a period with only such filings on both sides is not counted.
    Only this security's own filings are compared. The pieces are those of ``joins_sql``.
    """
    sf1 = next(t for t in TABLES if t.name == "sf1")
    carry = {
        "period": "(toString(dimension), toString(calendardate), toString(reportperiod))",
        "known": "ifNull(revenue, 0) != 0 OR ifNull(assets, 0) != 0 OR ifNull(netinc, 0) != 0",
        "vals": "(ifNull(toString(revenue), '-'), ifNull(toString(assets), '-'), ifNull(toString(netinc), '-'))",
    }
    return f"""{_ctes(sf1, prices)},
periods_held AS (
    SELECT o.owner AS p, o.t AS s, any(n.rank) AS rank, any(n.now) AS now, period, groupUniqArrayIf(vals, known) AS v
    FROM ({_owned_sql(sf1, _of_renamed, backup, carry)}) AS o
    INNER JOIN renamed AS n ON n.p = o.owner AND n.s = o.t
    WHERE owner != '' GROUP BY p, s, period
)
SELECT p AS permaticker, s AS ticker, countIf(notEmpty(old) OR notEmpty(new)) AS shared,
       countIf((notEmpty(old) OR notEmpty(new)) AND NOT hasAny(old, new)) AS differing
FROM (
    SELECT a.p AS p, a.s AS s, a.period AS period, any(a.v) AS old, groupUniqArrayArray(b.v) AS new
    FROM (SELECT * FROM periods_held WHERE NOT now) AS a
    INNER JOIN periods_held AS b ON b.p = a.p AND b.period = a.period
    WHERE b.rank > a.rank
    GROUP BY p, s, period
)
GROUP BY p, s"""


#: The bare name (``s``) of each delisted security's numbered key (``key``), from ``spans``. A rename from
#: the one to the other is left out: ``owned`` has it already.
BARE_NAMES = f"""
        SELECT b.p AS p, b.s AS s, k.s AS key, b.held_to AS held_to
        FROM (SELECT * FROM spans WHERE has(splitByChar('+', evidence), '{NUMBERED}')) AS b
        INNER JOIN (SELECT p, s, extract(s, '{NUMBERED_KEY}') AS bare FROM listed) AS k ON k.p = b.p AND k.bare = b.s
        WHERE (b.p, b.s, k.s) NOT IN (SELECT p, o, path[1].2 FROM owned)"""


def old_names_sql() -> str:
    """Each name a known security gave up and that isn't its ticker today, in the order it gave them up.

    A name was taken by a rename, or it is the bare name of a delisted security's numbered key (XYZ of XYZ1), which it
    held to the end whether or not ACTIONS has a rename. Nothing dates that one, so ``rename_date`` is then the
    day after the security's last price in TICKERS, or NULL where it has none. ``given_up`` orders a security's names,
    with that one (``bare``) after all that a rename took, as ``rank`` in ``renamed`` does.
    """
    return f"""{identity_ctes()}
SELECT permaticker, old_ticker, new_ticker, rename_date, given_up, bare FROM (
    SELECT DISTINCT p AS permaticker, o AS old_ticker, n AS new_ticker, toNullable(d) AS rename_date, d AS given_up,
                    0 AS bare
    FROM owned WHERE p != ''
    UNION ALL
    SELECT p, s, key, nullIf(held_to, {NEVER}), {NEVER}, 1 FROM ({BARE_NAMES})
) WHERE (permaticker, old_ticker) NOT IN (SELECT p, s FROM listed)
ORDER BY given_up, rename_date, permaticker, old_ticker, new_ticker"""


def unexplained_sql(table: VendorTable, prices: Sequence[str], kept: Kept = _in_piece) -> str:
    """The rows no known security could own (rule 4), per name and each known security that held it.

    One such row under a name leaves unproven the rows that only the two-year start gives the security there (rule 4),
    and under the bare name of its numbered key refuses the pair (rule 6). A row of the 92 days after the security's
    life ends (its last price in TICKERS, or the end of its carry-on) does not count. With no last price that end is the
    day before another security took the name, and where none did, unknown. A name with too many holders is not worked out.
    """
    return f"""{_ctes(table, prices)}
SELECT arrayJoin(arrayFilter(
           p -> p != '' AND NOT arrayExists(h -> h.1 = p AND day > h.10 AND day <= h.10 + {LATE_DAYS}, held),
           arrayDistinct(arrayMap(h -> h.1, held)))) AS permaticker,
       t AS ticker, sum(c) AS unexplained
FROM ({_could_sql(table, kept, False, {})})
WHERE NOT ph AND NOT crowded AND NOT arrayExists(p -> p != '', could)
GROUP BY permaticker, ticker"""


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
        # Nothing is spilled while grouping: the reads alone pass any threshold, after which every block
        # goes to a file of its own, and reading hundreds of them back needs more memory than it saved.
        "max_bytes_before_external_group_by": 0,
        "max_bytes_ratio_before_external_group_by": 0,
        # By default a hash table starts at the size a like query last needed, so the memory a query takes depends on what
        # ran before it; and one that grows past 50 MB is copied into 256 smaller ones, so they start that way.
        "collect_hash_table_stats_during_aggregation": 0,
        "collect_hash_table_stats_during_joins": 0,
        "group_by_two_level_threshold": 0,
        "group_by_two_level_threshold_bytes": 0,
        # FINAL keeps every part of a table open, and ``daily`` has hundreds, so each part's share is kept small: 64 KiB
        # to read a column, not 1 MiB, and 8,192 rows at a time, not 65,409. A read the disk cache doesn't hold goes to a
        # pool of threads by default, with a buffer for each: a query that takes 420 MB then fails at 1.9 GB.
        "max_read_buffer_size": 65_536,
        "max_block_size": 8_192,
        "local_filesystem_read_method": "pread",
        "max_bytes_before_external_sort": memory // 3,
        # A row with no backup or no known holder must read as an empty value, not NULL: the
        # outcomes compare with ''. The session's own setting must not change the counts.
        "join_use_nulls": 0,
    }


def _present(client: Any, names: Sequence[str], settings: Optional[Mapping[str, Any]] = None) -> set:
    found = client.query(
        "SELECT name FROM system.tables WHERE database = currentDatabase() AND name IN {names:Array(String)}",
        parameters={"names": list(names)}, settings=settings,
    )
    return {row[0] for row in found.result_rows}


def _example(row: Sequence[Any]) -> Dict[str, Any]:
    rows, ticker, first, last, owners, could = row
    return {
        "ticker": ticker, "rows": int(rows), "first_date": str(first), "last_date": str(last),
        "owner": list(owners), "could_own": ["unidentified" if p == "" else p for p in could],
    }


COUNTS = ("rows", "tickers", "in_start_margin", "after_last_price")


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


def _why(error: Exception) -> str:
    return f"{type(error).__name__}: {str(error)[:300]}"


@dataclass(frozen=True)
class Reading:
    """What every query of one report shares."""

    client: Any
    today: date
    pieces: int
    memory: int
    #: Which of ``sep`` and ``sfp`` exist.
    prices: Sequence[str]
    #: Every table, backup and log that exists.
    present: frozenset
    #: Each carry-on's security and last day.
    carried: Sequence[Tuple[str, str]]
    #: What ``told_names`` gives each piece: where a piece is a share of the names, and of the securities.
    by_name: Sequence[Mapping[str, Any]] = ()
    by_security: Sequence[Mapping[str, Any]] = ()

    def ask(self, sql: str, more: Optional[Mapping[str, Any]] = None, sent: Any = None) -> List[Dict[str, Any]]:
        """The rows of ``sql``. ``sent`` is a table (``ExternalData``) sent with the query, for it to read."""
        result = self.client.query(
            sql, settings=_settings(self.memory), **({} if sent is None else {"external_data": sent}),
            parameters={"today": self.today.isoformat(), **carried_parameters(self.carried), **(more or {})},
        )
        return [dict(zip(result.column_names, row)) for row in result.result_rows]

    def ask_pieces(self, sql: str, *told: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Every piece's rows. Each of ``told`` has what each piece's query is told besides."""
        rows = []
        for piece in range(self.pieces):
            more = {"pieces": self.pieces, "piece": piece}
            for lists in told:
                more.update(lists[piece])
            rows += self.ask(sql, more)
        return rows

    def backup(self, table: VendorTable) -> bool:
        return table.backup in self.present and table.log in self.present


def _too_many(lists: Sequence[Mapping[str, Sequence[Any]]], what: str) -> None:
    most = max(len(values) for piece in lists for values in piece.values() if isinstance(values, list))
    if most > MOST_TOLD:
        raise RuntimeError(f"one piece needs {most:,} {what}, more than the {MOST_TOLD:,} one query is told of; raise --pieces")


def told_names(reading: Reading) -> Tuple[List[Dict[str, List[Any]]], List[Dict[str, List[Any]]]]:
    """For each piece, the lists ``TOLD_CTES`` reads: where a piece is a share of the names, and of the securities.

    A piece never reads all names: only its own, and the other names of securities that held one of them. That is
    what lets a query find another owner's rows under a name of any other piece and stay within its memory.
    """
    renamed = {"renamed_p": "p", "renamed_s": "s", "renamed_now": "now", "renamed_given": "given", "renamed_took": "took"}
    siblings = {"sibling_t": "t", "sibling_p": "p", "sibling_n": "n"}
    holders = ["holder_s", "holder_crowded", *(f"holder_{column}" for column in HOLDER)]
    moves = ["move_s", "move_day", "move_p"]
    by_name, by_security = (
        [{name: [] for name in (*renamed, *siblings, *holders, *moves)} for _ in range(reading.pieces)] for _ in range(2)
    )

    def tell(told: Dict[str, List[Any]], columns: Mapping[str, str], row: Mapping[str, Any]) -> None:
        for name, column in columns.items():
            told[name].append(int(row[column]) if column == "now" else str(row[column]))

    pieces: Dict[str, Any] = {"pieces": reading.pieces}
    bounds = pieces["bounds"] = [str(name) for name in reading.ask(bounds_sql(), pieces)[0]["bounds"]]
    for told, first, end in zip(by_name, ["", *bounds], [*bounds, ""]):
        told.update({"piece_from": first, "piece_to": end})
    for row in reading.ask(renamed_sql(), pieces):
        tell(by_security[int(row["piece"])], renamed, row)
    for row in reading.ask(siblings_sql(), pieces):
        tell(by_name[int(row["piece"])], siblings, row)
        for piece in row["security_pieces"]:
            tell(by_security[int(piece)], siblings, row)
    needs = [(told, set(told["sibling_n"])) for told in by_name] + [
        (told, {*told["renamed_s"], *told["sibling_n"]}) for told in by_security
    ]
    for row in reading.ask(holders_sql(), pieces):
        name = str(row["s"])
        for at, (told, needed) in enumerate(needs):
            if at != row["piece"] and name not in needed:
                continue
            for holder in row["held"]:
                for column, value in zip(holders, (name, int(row["crowded"]), *holder)):
                    told[column].append(value if isinstance(value, int) else str(value))
            for day, p in row["moves"]:
                for column, value in zip(moves, (name, day, p)):
                    told[column].append(str(value))
    _too_many([*by_name, *by_security], "names")
    return by_name, by_security


def price_spans(reading: Reading) -> List[Dict[str, List[str]]]:
    """For each piece, the days on which prices prove an owner (``price_owners_sql``), as the parameters it needs.

    A span goes to the piece its ticker is in, and to those of the securities that held the ticker.
    """
    columns = {"priced_t": "ticker", "priced_p": "permaticker", "priced_from": "first_day", "priced_to": "last_day"}
    told: List[Dict[str, List[str]]] = [{name: [] for name in columns} for _ in range(reading.pieces)]
    if not reading.prices:
        return told
    needed_by: Dict[str, set] = {}
    for lists in (reading.by_name, reading.by_security):
        for piece, names in enumerate(lists):
            for ticker in names["sibling_t"]:
                needed_by.setdefault(ticker, set()).add(piece)
    backups = {t.name: reading.backup(t) for t in TABLES if t.name in reading.prices}
    for row in reading.ask_pieces(price_owners_sql(backups), reading.by_name):
        for piece in needed_by[str(row["ticker"])]:
            for name, column in columns.items():
                told[piece][name].append(str(row[column]))
    _too_many(told, "spans of days on which prices prove an owner")
    return told


def read_joins(reading: Reading, table: VendorTable, told: Optional[Sequence[Mapping[str, Any]]]) -> List[Dict[str, Any]]:
    """``joins_sql`` for the whole table."""
    daily = "daily_rename_backup" in reading.present if "daily" in reading.present else None
    return reading.ask_pieces(
        joins_sql(table, reading.backup(table), reading.prices, daily),
        reading.by_security, *([] if table.prices or told is None else [told]),
    )


def unexplained_names(reading: Reading, kept: Kept = _in_piece) -> Dict[Tuple[str, str], int]:
    """Per security and name it held, the rows there no known security could own, over ADR 0132's seven tables."""
    found: Dict[Tuple[str, str], int] = {}
    for table in (t for t in TABLES if t.name in reading.present and t.name not in PRICE_TABLES):
        for row in reading.ask_pieces(unexplained_sql(table, reading.prices, kept), reading.by_name):
            key = (str(row["permaticker"]), str(row["ticker"]))
            found[key] = found.get(key, 0) + int(row["unexplained"])
    return found


def failing_terms(reading: Reading, unexplained: Mapping[Tuple[str, str], int]) -> set:
    """Each security and name whose rows fail ADR 0132 rule 2's ownership terms, wherever only the two-year start covers them.

    The name has no rows in ``unexplained`` (``unexplained_names``). Where a rename took it from the security, the rename's
    own terms hold too: TICKERS lists one company under the symbol it leads to, and every other holder of the old one
    started after it (``problem``). Rule 6 also refuses a rename whose old name has unexplained rows, but only one not yet
    logged for every table; its rows stay counted as ``refused_rename``. The third term, the 92 days after another
    holder left, rests on the row's date: ``_owned_sql``.
    """
    problems = {
        (str(row["o"]), str(row["n"]), str(row["d"])) for row in reading.ask(f"SELECT o, n, d, problem FROM ({candidates_sql()})")
        if row["problem"]
    }
    failing = set(unexplained)
    for r in reading.ask(old_names_sql()):
        if not r["bare"]:
            pair = (str(r["permaticker"]), str(r["old_ticker"]))
            if (pair[1], str(r["new_ticker"]), str(r["rename_date"])) in problems:
                failing.add(pair)
    return failing


def with_terms(reading: Reading, failing: set) -> Reading:
    """``reading`` with every piece told which holders fail the ownership terms (``failing_terms``)."""
    def told(pieces: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        return [
            {**lists, "holder_fails_terms": [int(pair in failing) for pair in zip(lists["holder_p"], lists["holder_s"])]}
            for lists in pieces
        ]

    return replace(reading, by_name=told(reading.by_name), by_security=told(reading.by_security))


def about(reading: Reading, names: Iterable[str], securities: Iterable[str] = ()) -> Reading:
    """``reading`` in one piece that knows only ``names``, and every name ``securities`` held.

    The queries for a few names then read those and no others: ``of_holders``, not a piece's range, selects them.
    """
    names, securities = set(names), set(securities)
    lists = [*reading.by_name, *reading.by_security]

    def told(prefix: str, wanted: Callable[[Mapping[str, Any]], bool]) -> Dict[str, List[Any]]:
        columns = [name for name in lists[0] if name.startswith(prefix)]
        rows = dict.fromkeys(row for piece in lists for row in zip(*(piece[name] for name in columns)))
        kept = [row for row in rows if wanted(dict(zip(columns, row)))]
        return {name: [row[at] for row in kept] for at, name in enumerate(columns)}

    renamed = told("renamed_", lambda row: row["renamed_p"] in securities)
    names.update(renamed["renamed_s"])
    siblings = told("sibling_", lambda row: row["sibling_t"] in names)
    needed = names | set(siblings["sibling_n"])
    only = {
        **renamed, **siblings, **told("holder_", lambda row: row["holder_s"] in needed),
        **told("move_", lambda row: row["move_s"] in needed), "piece_from": "", "piece_to": "",
    }
    _too_many([only], "names")
    return replace(reading, pieces=1, by_name=[only], by_security=[only])


def unexplained_rows(
    reading: Reading, renames: Sequence[Mapping[str, Any]], by_holder: Mapping[Tuple[str, str], int],
) -> Dict[Tuple[str, str, str], int]:
    """Per rename (old name, name it is filed under, day), the rows under its old name that no known company explains.

    The test is ADR 0132 rule 2's. ``counts_sql`` is the rename command's own count, over every table it covers that
    exists. What it needs of each rename is read once for all of them. They are then asked about some at a time, and
    half as many wherever a query runs out of memory. No rename dates the bare name of a numbered key, so its rows are
    those of ``by_holder`` (``unexplained_names``) instead.
    """
    covered = [t for t in COVERED_TABLES if t.name in reading.present]
    renamer = FundamentalsRenamer(
        reading.client, settings=_settings(reading.memory), tables=covered, today=reading.today, unlisted=False)
    asked = {(c.rename.old, c.rename.new, c.rename.date.isoformat()) for c in renamer.to_check(renamer.candidates())}
    asked &= {(str(r["old_ticker"]), str(r["new_ticker"]), str(r["rename_date"])) for r in renames}
    facts = [
        list(row.values()) for row in reading.ask(f"SELECT {', '.join(FACTS)} FROM ({candidates_sql()})")
        if (str(row["o"]), str(row["n"]), str(row["d"])) in asked
    ]
    found: Dict[Tuple[str, str, str], int] = {}
    waiting = [facts[at:at + RENAMES_AT_ONCE] for at in range(0, len(facts), RENAMES_AT_ONCE)][::-1]
    while waiting:
        batch = waiting.pop()
        try:
            told = facts_params(batch)
            rows = [row for table in covered for row in reading.ask(counts_sql(table, batch=True), told)]
        except Exception as error:
            if len(batch) == 1 or not is_memory_limit_error(error):
                raise
            half = len(batch) // 2
            waiting += [batch[half:], batch[:half]]
            continue
        for row in rows:
            old, new, day, _, _, unexplained = list(row.values())[:6]
            if unexplained:
                key = (str(old), str(new), str(day))
                found[key] = found.get(key, 0) + int(unexplained)
    for r in renames:
        rows = by_holder.get((str(r["permaticker"]), str(r["old_ticker"])), 0) if r["bare"] else 0
        if rows:
            key = (str(r["old_ticker"]), str(r["new_ticker"]), str(r["rename_date"]))
            found[key] = found.get(key, 0) + rows
    return found


def refusals(
    group: str, renames: Sequence[Mapping[str, Any]], counted: Sequence[Mapping[str, Any]],
    unexplained: Mapping[Tuple[str, str, str], int],
) -> List[Dict[str, Any]]:
    """The renames rule 6 refuses for ``group`` (``prices`` or ``fundamentals``), each with the test it failed.

    ``counted`` are rows of ``joins_sql`` or ``values_sql``; several for one name are added together. ``joins_none``
    is every name whose rows the refusal keeps apart: the refused one and those the security had before it.
    """
    totals: Dict[Tuple[str, str], List[int]] = {}
    for row in counted:
        total = totals.setdefault((str(row["permaticker"]), str(row["ticker"])), [0, 0, 0, 0])
        for at, name in enumerate(("shared", "differing", "no_factor", "splits_disagree")):
            total[at] += int(row.get(name) or 0)
    last = {(str(r["permaticker"]), str(r["old_ticker"])): r for r in renames}  # in the order it gave them up
    rows_of: Dict[Tuple[str, str], int] = {}
    for r in renames:
        key = (str(r["permaticker"]), str(r["old_ticker"]))
        rows_of[key] = rows_of.get(key, 0) + unexplained.get((key[1], str(r["new_ticker"]), str(r["rename_date"])), 0)
    names: Dict[str, List[Tuple[str, str]]] = {}
    for (p, old), r in last.items():
        names.setdefault(p, []).append((str(r["given_up"]), old))
    found = []
    for (p, old), r in last.items():
        shared, differing, no_factor, splits_disagree = totals.get((p, old), (0, 0, 0, 0))
        test = (
            "values_disagree" if 2 * differing > shared
            else "no_factor" if no_factor
            else "splits_disagree" if splits_disagree
            else "old_rows_unexplained" if rows_of[(p, old)] else ""
        )
        if test:
            day = str(r["rename_date"]) if r["rename_date"] else None
            found.append({
                "rename_date": day, "permaticker": p, "old_ticker": old, "new_ticker": str(r["new_ticker"]),
                "check": test, "decided_on": DECIDED_ON[(group, test)], "shared": shared, "differing": differing,
                "unexplained_rows": rows_of[(p, old)],
                "joins_none": sorted(name for given_up, name in names[p] if given_up <= str(r["given_up"])),
            })
    return sorted(found, key=lambda r: (r["rename_date"] or "", r["old_ticker"], r["permaticker"]))


def refused_renames(
    reading: Reading, group: str, told: Optional[Sequence[Mapping[str, Any]]], joins: Dict[str, List[Dict[str, Any]]],
    by_holder: Optional[Mapping[Tuple[str, str], int]] = None, securities: Optional[set] = None,
) -> Dict[str, Any]:
    """The renames rule 6 refuses for ``sep`` and ``sfp`` together, or for the other seven tables.

    They are worked out from the rows rule 4 gives one security, whether or not the rename commands have run.
    A check that cannot run leaves ``ran`` false and says why; the report then counts those
    tables without it and is not complete. ``joins`` keeps what is read of ``sep`` and ``sfp`` for ``read_table``, and
    ``by_holder`` is ``unexplained_names``, which the other seven need. With ``securities``, only their renames are tested.
    """
    try:
        unexplained: Dict[Tuple[str, str, str], int] = {}
        counted: List[Dict[str, Any]] = []
        renames = [
            r for r in reading.ask(old_names_sql()) if securities is None or str(r["permaticker"]) in securities
        ]
        if group == "prices":
            for table in (t for t in TABLES if t.name in reading.prices):
                joins[table.name] = read_joins(reading, table, told)
                counted += joins[table.name]
        else:
            if by_holder is None:
                raise LookupError("the rows no known security could own could not be read")
            if "sf1" in reading.present:
                if told is None:
                    raise LookupError("the days on which prices prove an owner could not be read")
                backup = "sf1_rename_backup" in reading.present and "fundamentals_rename_log" in reading.present
                counted = reading.ask_pieces(values_sql(backup, reading.prices), reading.by_security, told)
            unexplained = unexplained_rows(reading, renames, by_holder)
        refused = refusals(group, renames, counted, unexplained)
        names = len(_refused_names(refused))
        if names > MOST_TOLD:
            raise RuntimeError(f"{names:,} names join nothing, more than the {MOST_TOLD:,} one query is told of")
        return {"ran": True, "refused": refused}
    except Exception as error:  # the report goes on without the check, and says so
        return {"ran": False, "why": _why(error), "refused": []}


def _refused_names(refused: Sequence[Mapping[str, Any]]) -> List[Tuple[str, str]]:
    """Each security and old name whose rows a refused rename keeps apart."""
    return sorted({(r["permaticker"], name) for r in refused for name in r["joins_none"]})


def not_applied(
    table: VendorTable, checked: Optional[Dict[str, Any]], merged: Dict[str, Any],
    prices: Sequence[str] = PRICE_TABLES, terms: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, str]]:
    """What ADR 0142 asks that these counts leave out, and which count that makes too high or too low.

    ``prices`` is which of ``sep`` and ``sfp`` exist. ``terms`` says whether the ownership terms were read, and is
    None where they were not asked for.
    """
    notes = []
    if checked is None or not checked["ran"]:
        why = "the rename check was not run" if checked is None else f"the rename check failed ({checked['why']})"
        notes.append({"rule": RULE_6, "effect": f"Not applied, because {why}: {UNCOUNTED}."})
    unread = [name for name in PRICE_TABLES if name not in prices]
    if unread:
        notes.append({
            "rule": "Rule 4: a delisted security's life ends with the prices that carry on after its last price in TICKERS.",
            "effect": (
                f"Not applied to prices in {' and '.join(unread)}, which this database lacks: no_owner and no_current_holder may be too high, "
                "and one_owner and two_could_own too low; the report can't say by how many rows."
            ),
        })
    if not table.prices:
        if terms is None or not terms["ran"]:
            why = "they were not read" if terms is None else f"reading them failed ({terms['why']})"
            notes.append({"rule": TERMS, "effect": (
                f"Applied only to rows dated within {LATE_DAYS} days after another holder gave the name up, because {why}: "
                "one_owner and the proven outcomes are too high, and start_unproven too low, by at most the "
                f"{merged['in_start_margin']:,} rows counted as only the two-year start covering them."
            )})
        elif terms.get("missing"):
            notes.append({"rule": TERMS, "effect": (
                f"Applied without the rows of {', '.join(terms['missing'])}, which this database lacks: one_owner and the "
                "proven outcomes may be too high, and start_unproven too low, by at most the "
                f"{merged['in_start_margin']:,} rows counted as only the two-year start covering them."
            )})
        if unread:
            notes.append({
                "rule": "Rule 4: a security's prices prove its fundamentals rows of the ten days around them.",
                "effect": (
                    f"Not applied to prices in {' and '.join(unread)}, which this database lacks: a row they would "
                    "prove or stop from being proven is counted by the other price table alone."
                ),
            })
            notes.append({
                "rule": (
                    "Rule 4: a delisted security's later rows stop being its own where prices no known security "
                    "explains appear under the name."
                ),
                "effect": (
                    f"Not applied to prices in {' and '.join(unread)}, which this database lacks: one_owner and "
                    "two_could_own may be too high, and no_owner and no_current_holder too low; the report can't say by how many rows."
                ),
            })
    return notes


def read_table(
    reading: Reading, table: VendorTable, checked: Optional[Dict[str, Any]], examples: int, say: Any,
    told: Optional[Sequence[Mapping[str, Any]]] = None, joins: Optional[List[Dict[str, Any]]] = None,
    terms: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Read one table piece by piece, then check the pieces' rows against the table's own count.

    ``told`` is each piece's days on which prices prove an owner, and ``joins`` the table's ``read_joins`` where the
    rename check has read them already.
    """
    if not table.prices and told is None:
        raise LookupError("the days on which prices prove an owner could not be read")
    refused = _refused_names(checked["refused"]) if checked and checked["ran"] else []
    done, started, most_rows, most_bytes = [], time.monotonic(), 0, 0
    for piece in range(reading.pieces):
        parameters = {
            "today": reading.today.isoformat(), "pieces": reading.pieces, "piece": piece, "examples": examples,
            "refused_p": [p for p, _ in refused], "refused_s": [name for _, name in refused],
            **reading.by_name[piece], **(told[piece] if told and not table.prices else {}),
        }
        read = read_piece(
            reading.client, table, reading.backup(table), parameters, reading.memory, reading.prices, reading.carried,
        )
        most_rows, most_bytes = max(most_rows, read["read_rows"]), max(most_bytes, read["read_bytes"])
        done.append(read)
        say(f"{table.name}: piece {piece + 1} of {reading.pieces}, {round(time.monotonic() - started, 1)}s")
    merged = merge_pieces(done, examples)
    apart = set(refused)
    joined = [
        row for row in (joins if joins is not None else read_joins(reading, table, told))
        if (str(row["permaticker"]), str(row["ticker"])) not in apart
    ]
    stored = int(reading.ask(f"SELECT count() AS n FROM {table.name} FINAL")[0]["n"])
    merged.update({
        "backed_up": sum(int(row["backed_up"]) for row in joined),
        "tickers_backed_up": sum(1 for row in joined if row["backed_up"]),
        "not_resent": sum(int(row.get("not_resent") or 0) for row in joined),
        "stored_rows": stored, "rows_match": stored == merged["rows"],
        "backup_read": table.backup if reading.backup(table) else None, "stamped": table.stamped,
        "rename_check": None if checked is None else {k: v for k, v in checked.items() if k != "refused"},
        "refused_renames": None if checked is None or not checked["ran"] else len(checked["refused"]),
        "not_applied": not_applied(table, checked, merged, reading.prices, terms),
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
    rename check that fails, prices whose owners can't be read, and an identity query that fails
    (nothing is counted then). ``incomplete`` says why, a line each.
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
        present = _present(client, sorted({n for t in TABLES for n in (t.name, t.backup, t.log)}))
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
        reading = Reading(client, today, pieces, memory, priced, frozenset(present), until)
        reading = replace(reading, **dict(zip(("by_name", "by_security"), told_names(reading))))
    except Exception as error:  # nothing can be counted without the names and their holders
        stop(f"The queries for the names and the securities that held them failed, so nothing is counted. {_why(error)}")
        say(f"identity: FAILED, {_why(error)}")
        return found
    say(f"identity: read in {round(time.monotonic() - started, 1)}s")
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
    here = [t for t in wanted if t.name in present]
    others = [t.name for t in here if t.name not in PRICE_TABLES]
    told: Optional[List[Dict[str, List[str]]]] = None
    # ``sf1`` decides the refusals of all seven tables, so ``daily`` alone needs the prices' owners too.
    if any(not t.prices for t in here) or (others and rename_checks):
        started = time.monotonic()
        try:
            told = price_spans(reading)
            say(f"owners that prices prove: read in {round(time.monotonic() - started, 1)}s")
        except Exception as error:  # the fundamentals tables can't be counted without them
            stop(f"The owners of the prices could not be read, and the fundamentals tables need them. {_why(error)}")
            say(f"owners that prices prove: FAILED, {_why(error)}")
    checks: Dict[str, Dict[str, Any]] = {}
    joins: Dict[str, List[Dict[str, Any]]] = {}
    by_holder: Optional[Dict[Tuple[str, str], int]] = None
    terms: Optional[Dict[str, Any]] = None
    if rename_checks and others:
        started = time.monotonic()
        try:
            by_holder = unexplained_names(reading)
            reading = with_terms(reading, failing_terms(reading, by_holder))
            missing = [t.name for t in TABLES if not t.prices and t.name not in present]
            terms = {"ran": True, "missing": missing}
            if missing:
                stop(
                    f"The ownership terms were read without {', '.join(missing)}, which this database lacks. Rows that only "
                    "those tables would leave unproven are counted under the other outcomes, including the proven ones."
                )
            say(f"ownership terms: read in {round(time.monotonic() - started, 1)}s")
        except Exception as error:  # the counts go on without them, and say so
            terms = {"ran": False, "why": _why(error)}
            stop(
                f"The ownership terms could not be read ({terms['why']}). Rows that fail them are counted under the "
                "other outcomes, including the proven ones."
            )
            say(f"ownership terms: FAILED, {terms['why']}")
    if rename_checks:
        for group, names in (("prices", [t.name for t in here if t.name in PRICE_TABLES]), ("fundamentals", others)):
            if not names:
                continue
            started = time.monotonic()
            check = refused_renames(reading, group, told, joins, by_holder)
            say(f"rename check for {', '.join(names)}: read in {round(time.monotonic() - started, 1)}s")
            checks.update({name: check for name in names})
            if not check["ran"]:
                stop(
                    f"The rename check for {', '.join(names)} failed ({check['why']}). Rows under "
                    "the old name of a refused rename are counted under the other outcomes, including the proven ones."
                )
        found["refused_renames"] = {
            name: {**{k: v for k, v in check.items() if k != "refused"}, "all": check["refused"]}
            for name, check in checks.items()
        }
    for table in wanted:
        if table.name not in present:
            found["tables"][table.name] = {"missing": True}
            say(f"{table.name}: no such table")
            continue
        try:
            merged = read_table(reading, table, checks.get(table.name), examples, say, told, joins.get(table.name), terms)
        except Exception as error:  # the tables already read are kept; the report says it is incomplete
            found["tables"][table.name] = {"failed": _why(error)}
            stop(f"{table.name} failed: nothing is counted for it.")
            say(f"{table.name}: FAILED, {_why(error)}")
            continue
        found["tables"][table.name] = merged
        if not merged["rows_match"]:
            stop(f"{table.name}: the pieces do not add up to the table's rows.")
        say(f"{table.name}: {merged['rows']:,} rows in {merged['seconds']}s")
    return found


LABELS = {
    "one_owner": "one security could own them",
    "one_owner_life_unknown": "one security could own them, only because nothing dates its start",
    "proven_backup": "more than one could; a rename backup says which",
    "proven_elsewhere": "more than one could; every other one has its own, different row that day",
    "proven_prices": "more than one could; the prices around that date are one security's",
    "proven_stamp": "more than one could; only the vendor's stamp says which",
    "refused_rename": "under the old name of a refused rename: a placeholder name, not their security's",
    "two_could_own": "more than one could; nothing says which",
    "proofs_disagree": "two proofs name different securities",
    "start_unproven": "one could, only by its two-year start, and the name has other rows or another holder left just before",
    "no_owner": "no known security could own them",
    "no_current_holder": "no known security could own them, and TICKERS lists none under the name (no current holder)",
    "not_worked_out": f"not worked out: the name has more than {MOST_HOLDERS} holders",
    "placeholder": "already under a placeholder name",
}


def _refused_lines(checks: Dict[str, Dict[str, Any]]) -> List[str]:
    """The refused renames with the test each failed. One list for ``sep`` and ``sfp``, one for the others."""
    lines: List[str] = []
    for names in (
        [name for name in checks if name in PRICE_TABLES], [name for name in checks if name not in PRICE_TABLES],
    ):
        if not names:
            continue
        check = checks[names[0]]
        if not check["ran"]:
            lines += ["", f"Renames refused for {', '.join(names)}: unknown, the check failed."]
            continue
        refused = check["all"]
        lines += ["", f"Renames refused for {', '.join(names)}: {len(refused):,}."]
        for r in refused[:REFUSED_SHOWN]:
            counts = {
                "values_disagree": f" on {r['differing']:,} of {r['shared']:,}",
                "old_rows_unexplained": f", {r['unexplained_rows']:,} rows",
            }.get(r["check"], "")
            also = [name for name in r["joins_none"] if name != r["old_ticker"]]
            lines.append(
                f"  {r['rename_date'] or '(no date)'} "
                f"{r['old_ticker']} to {r['new_ticker']} ({r['permaticker']}): {r['check']}{counts}, "
                f"decided on {r['decided_on']}" + (f"; nor does {', '.join(also)} join" if also else "")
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
            proof.append("no vendor stamp to read")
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
        ruled = {str(GAP_DAYS if table_prices(name) else FUNDAMENTALS_GAP_DAYS): " (rule 5)"}
        runs = ", ".join(
            f"{n:,} if a gap over {gap} days{ruled.get(str(gap), '')} ends a run" for gap, n in table["unmatched_runs"].items()
        )
        lines.append(f"  Placeholder names stored today: {table['stored_placeholders']:,}.")
        lines.append(f"  Runs the rows needing a placeholder name would form: {runs}.")
        if table["refused_renames"] is not None:
            lines.append(f"  Renames refused: {table['refused_renames']:,}.")
        if not table_prices(name):
            lines.append(f"  Owned rows only the two-year start covers: {table['in_start_margin']:,}.")
            lines.append(
                f"  Owned rows more than {LATE_DAYS} days after a delisted owner's last price, or with no last price: "
                f"{table['after_last_price']:,}. A later holder that TICKERS and ACTIONS don't name can't be seen there."
            )
        lines.append(
            f"  Rows that go to the backup because their security has the key under a later name: {table['backed_up']:,}, "
            f"under {table['tickers_backed_up']:,} old names."
        )
        if name == "sf3":
            lines.append(f"  Holdings that go to the backup because the vendor sent their quarter again without them (not_resent): {table['not_resent']:,}.")
        if table["not_applied"]:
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
        help="Do not work out which renames are refused. Rows under a refused rename's old name are then counted under the other outcomes, and the report says so at the top",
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
