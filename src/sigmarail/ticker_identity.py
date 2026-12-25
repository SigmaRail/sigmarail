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
says how many unbroken runs they would form (rule 5). The rename tests of rule 6 are not repeated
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
    START_MARGIN_YEARS,
    owners_sql,
)
from sigmarail.price_reassign import PLACEHOLDER
from sigmarail.price_renames import PRICE_TABLES, ReadOnlyClient

#: A gap in a ticker's price rows longer than this ends a run (ADR 0142 rules 4 and 5).
GAP_DAYS = 10
#: Gaps the report counts runs of unmatched rows at. Rule 5 sets ten days for prices; the gap for
#: the fundamentals tables is the owner's to choose, and a quarter or a year between rows is usual there.
RUN_GAPS = (GAP_DAYS, 100, 400)
#: Bytes one query may use. The server stops a query at about 1.86 GiB.
MEMORY_LIMIT = 1_500_000_000
PIECES = 32
EXAMPLES = 5

OUTCOMES = (
    "one_owner", "proven_backup", "proven_stamp", "two_could_own", "proofs_disagree", "no_owner", "placeholder",
)
UNMATCHED = ("two_could_own", "proofs_disagree", "no_owner")

RENAME, TICKERS, NUMBERED = "rename", "tickers", "numbered_key"
#: A delisted security's key: its symbol with a number added (ADR 0024 rule 4), such as BID1.
NUMBERED_KEY = "^(.*[^0-9])[0-9]+$"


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
    price) and its last price if it is delisted (``last``). An unknown start is 1970-01-01 and an
    unknown or open end 2149-06-06.

    ``spans`` has one row per security (``p``), name (``s``) and the day it gave the name up
    (``held_to``, not included; open is 2149-06-06). ``held_from`` is the day a rename gave it the
    name, or 1970-01-01 where none is recorded. ``p`` is empty where a rename's company is not
    known: somebody held the name, and nobody can say who.
    """
    never, always = NEVER, ALWAYS
    return f"""{owners_sql()},
lives AS (
    SELECT p, coalesce(min(fp), {always}) AS first_price, coalesce(min(ff), {always}) AS first_fund,
           if(min(gone), coalesce(max(lp), {never}), {never}) AS last
    FROM (
        SELECT toString(permaticker) AS p, toDateOrNull(toString(firstpricedate)) AS fp,
               toDateOrNull(toString(firstquarter)) AS fq, toDateOrNull(toString(lastpricedate)) AS lp,
               toString(isdelisted) = 'Y' AS gone,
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
        UNION ALL SELECT p, n, d, if(length(path) > 1, path[2].1, {never}), '{RENAME}' FROM owned
        UNION ALL SELECT p, o, {always}, d, '{RENAME}' FROM owned
        UNION ALL
        SELECT toString(permaticker), extract(toString(ticker), '{NUMBERED_KEY}'), {always},
               coalesce(max(toDateOrNull(toString(lastpricedate))) + 1, {never}), '{NUMBERED}'
        FROM (SELECT * FROM tickers FINAL WHERE `table` IN ({COMPANY_LISTS})) AS k
        WHERE permaticker != '' AND toString(isdelisted) = 'Y' AND match(toString(ticker), '{NUMBERED_KEY}')
        GROUP BY 1, 2
    ) GROUP BY p, s, t
)"""


def identity_sql() -> str:
    """Which security held each ticker, and when: one row per ``permaticker``, ``ticker`` and span.

    ``held_from`` is NULL where no rename records the day the security took the name, ``held_to``
    (the first day it no longer held it) where it still holds it. ``evidence`` names what the row
    rests on: ``tickers`` (its name on the ticker list), ``rename`` (ACTIONS), ``numbered_key`` (a
    delisted security's key is the name with a number added; it held the name through its last price).
    An empty ``permaticker`` is a holder ACTIONS shows and no list identifies.
    """
    return f"""{identity_ctes()}
SELECT p AS permaticker, s AS ticker, nullIf(held_from, {ALWAYS}) AS held_from,
       nullIf(held_to, {NEVER}) AS held_to, evidence
FROM spans ORDER BY ticker, held_to, permaticker"""


def conflicts_sql() -> str:
    """Tickers two securities held on one day. ADR 0142 rule 2 expects none.

    A span starts the day a rename gave the name, or at the security's first price, and ends before
    the day it gave the name up, or at its last price. ``kind`` is ``current`` where both are on
    the ticker list under the name today, ``overlap`` otherwise.
    """
    never, always = NEVER, ALWAYS
    return f"""{identity_ctes()},
dated AS (
    SELECT s.p AS p, s.s AS s, s.current AS current, s.evidence AS evidence,
           if(s.held_from != {always}, s.held_from, l.first_price) AS day_from,
           least(s.held_to, if(l.last = {never}, {never}, l.last + 1)) AS day_to
    FROM spans AS s INNER JOIN lives AS l ON l.p = s.p
)
SELECT a.s AS ticker, a.p AS permaticker, b.p AS other_permaticker,
       if(a.current AND b.current, 'current', 'overlap') AS kind,
       greatest(a.day_from, b.day_from) AS first_day,
       nullIf(least(a.day_to, b.day_to), {never}) - 1 AS last_day,
       a.evidence AS evidence, b.evidence AS other_evidence
FROM dated AS a INNER JOIN dated AS b ON b.s = a.s
WHERE a.p < b.p AND ((a.current AND b.current) OR (
    a.day_from != {always} AND b.day_from != {always} AND a.day_from < b.day_to AND b.day_from < a.day_to))
ORDER BY ticker, permaticker, other_permaticker, first_day"""


def unchecked_sql() -> str:
    """How many spans the conflict check can't place: no rename and no first price dates their start."""
    return f"""{identity_ctes()}
SELECT count() FROM spans AS s INNER JOIN lives AS l ON l.p = s.p
WHERE s.held_from = {ALWAYS} AND l.first_price = {ALWAYS}"""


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


def piece_sql(table: VendorTable, backup: bool = True) -> str:
    """One piece of one table, as one row of counts. Parameters: ``today``, ``pieces``, ``piece``, ``examples``.

    A piece is the tickers whose hash leaves ``piece`` when divided by ``pieces``, so a ticker's
    whole history is read together and ClickHouse picks the tickers itself. ``backup`` is whether
    the table's rename backup and log exist.

    Who could own a row (rule 4): a security known to have held the name whose life covers the
    row's date and which had not given the name up more than 92 days before it. In ``sep``,
    ``sfp``, ``daily`` and ``metrics`` a life runs from the first price to the last; where no other
    security held the name, it reaches back over earlier rows with no gap over ten days. In the
    other tables it starts at ``first_fund`` and, for a delisted security, ends 92 days after
    another security takes the name.
    """
    never, always = NEVER, ALWAYS
    stamp = f"if(lastupdated = toStartOfDay(lastupdated), toDate(lastupdated), {always})" if table.stamped else always
    keys = "".join(f", `{k}`" for k in table.key if k != "date") if backup else ""
    columns = f"toString(ticker) AS t, `date`{keys}, {stamp} AS stamp"
    kept = f"modulo(cityHash64(toString(ticker)), {{pieces:UInt32}}) = {{piece:UInt32}}"
    if backup:
        rows = f"""
        SELECT r.t AS t, toDate(r.`date`) AS day, r.stamp AS stamp, b.b_kind AS b_kind, b.b_day AS b_day, count() AS c
        FROM (SELECT {columns} FROM {table.name} FINAL WHERE {kept}) AS r{_backup_join(table)}
        GROUP BY t, day, stamp, b_kind, b_day"""
    else:
        rows = f"""
        SELECT t, toDate(`date`) AS day, stamp, '' AS b_kind, {always} AS b_day, count() AS c
        FROM (SELECT {columns} FROM {table.name} FINAL WHERE {kept}) AS r
        GROUP BY t, day, stamp"""
    if table.prices:
        # The start of the unbroken block of rows that ends at the security's first price.
        reach = f"""
        LEFT JOIN (
            SELECT t, ds[arrayMax(arrayFilter(
                       i -> i <= indexOf(ds, start) AND (i = 1 OR ds[i] - ds[i - 1] > {GAP_DAYS}), arrayEnumerate(ds)
                   ))] AS back
            FROM (
                SELECT x.t AS t, any(n.held[1].4) AS start,
                       arraySort(arrayDistinct(arrayPushBack(groupUniqArray(toDate(x.`date`)), start))) AS ds
                FROM (SELECT toString(ticker) AS t, `date` FROM {table.name} FINAL WHERE {kept}) AS x
                INNER JOIN names AS n ON n.s = x.t
                WHERE n.solo AND n.held[1].4 != {always}
                GROUP BY t
            )
        ) AS e ON e.t = g.t"""
        covers = (
            f"g.day >= if(n.solo AND e.back != {always}, least(h.4, e.back), h.4) AND g.day <= h.6"
        )
        ends = "arrayMap(h -> h.6, n.held)"
    else:
        reach = ""
        covers = "g.day >= h.5 AND g.day <= fin"
        # A delisted security's later rows stay its own until 92 days after another takes the name.
        ends = f"""arrayMap(h -> if(h.6 = {never}, {never}, arrayMin(arrayPushBack(arrayMap(
                x -> x.7 + {LATE_DAYS}, arrayFilter(x -> x.1 != h.1 AND x.7 > h.6, n.held)), {never}))), n.held)"""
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
        f"sum(arrayCount(i -> seq[i].2 AND (i = 1 OR NOT seq[i - 1].2 OR seq[i].1 - seq[i - 1].1 > {gap}), "
        f"arrayEnumerate(seq))) AS runs_{gap}"
        for gap in RUN_GAPS
    )
    unmatched = ", ".join(f"'{o}'" for o in UNMATCHED)
    return f"""{identity_ctes()},
names AS (
    SELECT s.s AS s, uniqExact(s.p) = 1 AS solo,
           groupArray((s.p, s.held_from, s.gave_up, if(l.p = '', {always}, l.first_price),
                       if(l.p = '', {always}, l.first_fund), if(l.p = '', {never}, l.last),
                       if(s.held_from != {always}, s.held_from, if(l.p = '', {always}, l.first_price)),
                       s.current)) AS held
    FROM spans AS s LEFT JOIN lives AS l ON l.p = s.p GROUP BY s
)
SELECT count() AS tickers, sum(n) AS rows, {runs},
       {sums}
FROM (
    SELECT t, sum(c) AS n,
           arraySort(groupArrayIf((day, unmatched), NOT ph)) AS seq,
           {per_ticker}
    FROM (
        SELECT t, day, ph, outcome, could, owner, sum(c) AS c,
               max(outcome IN ({unmatched})) OVER (PARTITION BY t, day) AS unmatched
        FROM (
            SELECT g.t AS t, g.day AS day, g.c AS c, startsWith(g.t, '{PLACEHOLDER}') AS ph,
                   {ends} AS fins,
                   arraySort(arrayDistinct(arrayMap(h -> h.1, arrayFilter(
                       (h, fin) -> {covers} AND (h.3 = {never} OR g.day <= h.3 + {LATE_DAYS}), n.held, fins
                   )))) AS could,
                   arrayDistinct(arrayMap(h -> h.1, arrayFilter(h -> h.8, n.held))) AS holders,
                   if(length(holders) = 1, holders[1], '') AS holder,
                   arrayFirst(h -> h.8 AND h.1 = holder, n.held).7 AS took,
                   if(holder != '' AND length(could) > 1 AND has(could, holder) AND took != {always}
                      AND g.stamp > took, holder, '') AS by_stamp,
                   multiIf(g.b_kind = '', '',
                           g.b_kind = 'moved' AND arrayExists(h -> h.2 = g.b_day AND h.1 != '', n.held),
                           arrayFirst(h -> h.2 = g.b_day AND h.1 != '', n.held).1, holder) AS by_backup,
                   multiIf(
                       ph, 'placeholder',
                       by_backup != '' AND by_stamp != '' AND by_stamp != by_backup, 'proofs_disagree',
                       by_backup != '' AND could != [by_backup], 'proven_backup',
                       length(could) = 1 AND could[1] != '', 'one_owner',
                       length(could) > 1 AND by_stamp != '', 'proven_stamp',
                       length(could) > 1, 'two_could_own',
                       'no_owner') AS outcome,
                   multiIf(outcome = 'proven_backup', by_backup, outcome = 'proven_stamp', by_stamp,
                           outcome = 'one_owner', could[1], '') AS owner
            FROM ({rows}
            ) AS g
            LEFT JOIN names AS n ON n.s = g.t{reach}
        )
        GROUP BY t, day, ph, outcome, could, owner
    )
    GROUP BY t
)"""


def read_only(client: Any) -> ReadOnlyClient:
    """A client that can't write: the server refuses (``readonly``), and no write call is offered.

    ``readonly = 2`` lets a query set its memory limit and nothing else: no insert, no delete, no
    table change, and the setting can't be taken off again.
    """
    client.set_client_setting("readonly", "2")
    return ReadOnlyClient(client)


def _settings(memory: int) -> Dict[str, Any]:
    return {
        "max_memory_usage": memory,
        "max_bytes_before_external_group_by": memory // 3,
        "max_bytes_before_external_sort": memory // 3,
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
        "rows": sum(piece["rows"] for piece in pieces),
        "tickers": sum(piece["tickers"] for piece in pieces),
        "outcomes": outcomes,
        "stored_placeholders": outcomes["placeholder"]["tickers"],
        "unmatched_runs": {str(gap): sum(piece[f"runs_{gap}"] for piece in pieces) for gap in RUN_GAPS},
    }


def read_piece(client: Any, table: VendorTable, backup: bool, parameters: Dict[str, Any], memory: int) -> Dict[str, Any]:
    result = client.query(piece_sql(table, backup), parameters=parameters, settings=_settings(memory))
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


def report(
    client: Any, today: date, tables: Sequence[str] = TABLE_NAMES, pieces: int = PIECES,
    examples: int = EXAMPLES, memory: int = MEMORY_LIMIT, progress: Any = None,
) -> Dict[str, Any]:
    """Read everything and return the report. ``client`` only ever gets ``query`` calls."""
    say = progress or (lambda message: None)
    day = {"today": today.isoformat()}
    settings = _settings(memory)
    wanted = [t for t in TABLES if t.name in tables]
    present = _present(client, [n for t in wanted for n in (t.name, t.backup, t.log)])

    evidence = client.query(summary_sql(), parameters=day, settings=settings).result_rows
    conflicts = client.query(conflicts_sql(), parameters=day, settings=settings)
    shared = [
        {k: (None if v is None else str(v)) for k, v in zip(conflicts.column_names, row)}
        for row in conflicts.result_rows
    ]
    unchecked = int(client.query(unchecked_sql(), parameters=day, settings=settings).result_rows[0][0])
    found: Dict[str, Any] = {
        "today": today.isoformat(), "pieces": pieces, "memory_limit": memory,
        "identity": [
            {"evidence": e, "spans": int(n), "securities": int(s), "unidentified_holders": int(u)}
            for e, n, s, u in evidence
        ],
        "held_by_two": {"count": len(shared), "examples": shared[:examples], "spans_not_checked": unchecked},
        "tables": {},
    }
    for table in wanted:
        if table.name not in present:
            found["tables"][table.name] = {"missing": True}
            say(f"{table.name}: no such table")
            continue
        backup = table.backup in present and table.log in present
        done, started, most_rows, most_bytes = [], time.monotonic(), 0, 0
        for piece in range(pieces):
            parameters = {**day, "pieces": pieces, "piece": piece, "examples": examples}
            read = read_piece(client, table, backup, parameters, memory)
            most_rows, most_bytes = max(most_rows, read["read_rows"]), max(most_bytes, read["read_bytes"])
            done.append(read)
        merged = merge_pieces(done, examples)
        merged.update({
            "backup_read": table.backup if backup else None, "stamped": table.stamped,
            "seconds": round(time.monotonic() - started, 1),
            "largest_piece": {"read_rows": most_rows, "read_bytes": most_bytes},
        })
        found["tables"][table.name] = merged
        say(f"{table.name}: {merged['rows']:,} rows in {merged['seconds']}s")
    return found


LABELS = {
    "one_owner": "one security could own them",
    "proven_backup": "more than one could; a rename backup says which",
    "proven_stamp": "more than one could; the vendor's stamp says which",
    "two_could_own": "more than one could; nothing says which",
    "proofs_disagree": "the backup and the stamp name different securities",
    "no_owner": "no known security could own them",
    "placeholder": "already under a placeholder name",
}


def as_text(found: Dict[str, Any]) -> str:
    lines = [f"Which security each stored row belongs to, as of {found['today']}. Nothing was changed.", ""]
    lines.append("Names and the securities that held them:")
    for row in found["identity"]:
        lines.append(
            f"  {row['evidence']:<24} {row['spans']:>9,} spans  {row['securities']:>8,} securities"
            f"  {row['unidentified_holders']:>6,} with no known security"
        )
    two = found["held_by_two"]
    lines += ["", f"Tickers two securities held on one day: {two['count']:,} (none expected)."]
    for e in two["examples"]:
        lines.append(
            f"  {e['ticker']}: {e['permaticker']} and {e['other_permaticker']}, {e['first_day']} to "
            f"{e['last_day'] or 'today'} ({e['kind']})"
        )
    lines.append(f"  Not checked, because nothing dates their start: {two['spans_not_checked']:,} spans.")
    for name, table in found["tables"].items():
        lines.append("")
        if table.get("missing"):
            lines.append(f"{name}: no such table.")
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
        for outcome in OUTCOMES:
            got = table["outcomes"][outcome]
            lines.append(f"  {got['rows']:>13,} rows, {got['tickers']:>7,} tickers: {LABELS[outcome]}")
            for e in got["examples"]:
                who = f" -> {', '.join(e['owner'])}" if e["owner"] else ""
                could = f"; could own: {', '.join(e['could_own'])}" if outcome in UNMATCHED and e["could_own"] else ""
                lines.append(
                    f"      {e['ticker']}: {e['rows']:,} rows, {e['first_date']} to {e['last_date']}{who}{could}"
                )
        runs = ", ".join(f"{n:,} if a gap over {gap} days ends a run" for gap, n in table["unmatched_runs"].items())
        lines.append(f"  Placeholder names stored today: {table['stored_placeholders']:,}.")
        lines.append(f"  Runs the unmatched rows would form: {runs}.")
        lines.append(
            f"  Read in {table['seconds']}s; the largest piece read {table['largest_piece']['read_rows']:,} rows."
        )
    return "\n".join(lines) + "\n"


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
        progress=lambda message: print(message, flush=True),
    )
    if args.json:
        args.json.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    print(as_text(found), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
