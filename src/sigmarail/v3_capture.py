"""Capture a version 3 strategy's Universe query results for one run (ADR 0014, ADR 0015).

Decisions for session D use data through the session before D (ADR 0015), so the
decision data dates of a run over ``[start, end]`` are the screener sessions before
each screener session in that range: the latest session before ``start`` (when the
screener has one) and every session from ``start`` up to, but not including, ``end``.

For each decision date the document's Universe query runs once; its rows, in query
order, are that date's ``members``. Every ticker that is a member on any date may be
held, so for each date where such a ticker is not a member its query fields are read
with a second query (``sigmarail.universe_v3.run_held_rows_query``) that keeps the same
fields and has no order or limit. Those rows are ``others``; held symbols that leave the
universe keep a row (``row.in_universe`` false). A ticker with no screener row on a date
has none.

ADR 0041: the second query ranks against the Universe population, the rows that pass
``where`` on that date. A ticker that passed ``where`` but fell outside the limit has its
ordinary rank; one that fails ``where`` gets the rank it would have if added to the
population. Version 1 captures ranked others only among the other held tickers; they stay
readable and unchanged.

For a strategy that reads the market (ADR 0033), the market row of each decision date is
read once for the whole run: the ``mkt`` fields of ``regime_signals_canonical``'s SPY row.
A date with no row has none, which the runtime treats as missing market data.

ADR 0047: for each decision date the capture also counts the members whose screener row
read its classification from a snapshot that isn't point-in-time (``classification_pit``
false), so the run report can state the share. The counts don't change what the run
decides.

The result is the ``sigmarail.universe_capture`` version 2 document the run package
carries (``sigmarail_lab.v3.runtime.Capture``)::

    {"kind": "sigmarail.universe_capture", "version": 2, "fields": [...],
     "members": {as_of: [row, ...]}, "others": {as_of: {ticker: row}},
     "market": {as_of: {field: value}},
     "classification": {as_of: {"rows": n, "not_pit": k}}, "query_sql_hash": "sha256:..."}

Output is deterministic: dates ascending, members in query order (the compiled query
always ends its ordering with ``ticker``), others keyed by ticker in ascending order.

A capture runs one Universe query per decision date and then the others queries, which
takes minutes for a run of a few years. ``progress``, when given, is called as
``progress(phase, done, total)`` with phase ``"members"`` and then ``"others"``: before the
first date of each phase (``done`` 0) and after each date.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from sigmarail_spec.document import (
    MARKET_FIELDS,
    MARKET_TABLE,
    MARKET_TICKER,
    load_document,
    param_values,
    reads_market,
)
from sigmarail_spec.lang.query import dump_query

from sigmarail.universe import universe_session_dates
from sigmarail.universe_v3 import execute_universe_query, run_held_rows_query

CAPTURE_KIND = "sigmarail.universe_capture"
#: Version 2: ``others`` rank against the Universe population (ADR 0041).
CAPTURE_VERSION = 2

#: ``progress(phase, done, total)``: phase is ``"members"`` or ``"others"``.
Progress = Callable[[str, int, int], None]


def _iso(value: date | str) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def decision_dates(sessions: Iterable[str], *, start: date | str, end: date | str) -> list[str]:
    """Decision data dates for a run over ``[start, end]``, given screener sessions.

    ``sessions`` are distinct screener dates (ISO strings, any order). The result is the
    latest session before ``start`` (if any) followed by every session in ``[start, end)``,
    ascending.
    """
    start_d, end_d = _iso(start), _iso(end)
    if end_d < start_d:
        raise ValueError("end is before start")
    ordered = sorted({date.fromisoformat(s) for s in sessions})
    before = [d for d in ordered if d < start_d]
    inside = [d for d in ordered if start_d <= d < end_d]
    return [d.isoformat() for d in (before[-1:] + inside)]


def build_capture(
    document: Mapping[str, Any], params: Mapping[str, Any] | None, *, start: date | str, end: date | str, client: Any,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Run the document's Universe query for every decision date of ``[start, end]``.

    ``params`` are overrides of the document's declared parameters (``{}`` for the
    declared values). ``client`` is a clickhouse-connect client for the screener's
    database. ``progress`` is told how many decision dates each phase has done (see the
    module docstring). Read-only.
    """
    report = progress or (lambda phase, done, total: None)
    doc = load_document(dict(document))
    values = param_values(doc, dict(params or {}))
    query_json = dump_query(doc.universe.query)
    fields = list(doc.universe.query.fields)

    end_d = _iso(end)
    sessions = universe_session_dates(through=(end_d - timedelta(days=1)).isoformat(), client=client)
    dates = decision_dates(sessions, start=start, end=end_d)

    members: dict[str, list[dict[str, Any]]] = {}
    query_sql_hash: str | None = None
    report("members", 0, len(dates))
    for done, as_of in enumerate(dates, start=1):
        result = execute_universe_query(query_json, as_of, values, client=client)
        members[as_of] = result["rows"]
        query_sql_hash = query_sql_hash or result["sql_hash"]
        report("members", done, len(dates))

    universe = sorted({str(row["ticker"]) for rows in members.values() for row in rows})
    others: dict[str, dict[str, dict[str, Any]]] = {}
    report("others", 0, len(dates))
    for done, as_of in enumerate(dates, start=1):
        present = {str(row["ticker"]) for row in members[as_of]}
        missing = [t for t in universe if t not in present]
        if missing:
            # One statement however many tickers: they are one Array parameter (issue #141).
            found = {str(row["ticker"]): row
                     for row in run_held_rows_query(query_json, as_of, missing, values, client=client)}
            if found:
                others[as_of] = {t: found[t] for t in sorted(found)}
        # Every date counts toward progress, including one with nothing to look up.
        report("others", done, len(dates))

    # Only strategies that read the market carry market rows (ADR 0033).
    market = market_rows(dates, client=client) if reads_market(dict(document)) else None
    classification = classification_counts(members, client=client)

    if query_sql_hash is None:
        # No decision date: still state which statement the capture is for.
        from sigmarail.universe_v3 import compile_universe_query, sql_hash

        query_sql_hash = sql_hash(compile_universe_query(query_json, start, values)[1])
    return {
        "kind": CAPTURE_KIND,
        "version": CAPTURE_VERSION,
        "fields": fields,
        "members": members,
        "others": others,
        **({} if market is None else {"market": market}),
        "classification": classification,
        "query_sql_hash": query_sql_hash,
    }


def market_rows(dates: list[str], *, client: Any) -> dict[str, dict[str, Any]]:
    """The ``mkt`` fields of the SPY row of ``regime_signals_canonical`` for each date that has one."""
    if not dates:
        return {}
    names = [f.name for f in MARKET_FIELDS]
    columns = ", ".join(f"`{n}`" for n in names)
    result = client.query(
        f"SELECT toString(date) AS d, {columns} FROM {MARKET_TABLE} FINAL "
        "WHERE ticker = {ticker:String} AND date IN {dates:Array(Date)} ORDER BY date",
        parameters={"ticker": MARKET_TICKER, "dates": [_iso(d) for d in dates]},
    )
    out: dict[str, dict[str, Any]] = {}
    for row in result.result_rows:
        out[row[0]] = {n: (None if v is None else float(v)) for n, v in zip(names, row[1:])}
    return out


#: Decision dates counted per classification query: their member keys are one Array parameter.
#: ``date|ticker`` keys per classification statement. The keys are one HTTP form field, which
#: ClickHouse limits to 128 KiB (``http_max_field_value_size``); 2,000 keys of ~18 bytes stay
#: well under it however wide the Universe or long the run.
CLASSIFICATION_BATCH_KEYS = 2_000


def classification_counts(members: Mapping[str, list[dict[str, Any]]], *, client: Any) -> dict[str, dict[str, int]]:
    """``{as_of: {"rows": n, "not_pit": k}}``: each date's members, and those whose screener
    row has ``classification_pit`` false (ADR 0047 rule 4). Statements hold at most
    ``CLASSIFICATION_BATCH_KEYS`` members; a date wider than that spans several, and its counts add."""
    out = {d: {"rows": len(rows), "not_pit": 0} for d, rows in members.items()}
    pairs = sorted({(d, str(row["ticker"])) for d, rows in members.items() for row in rows})
    for start in range(0, len(pairs), CLASSIFICATION_BATCH_KEYS):
        batch = pairs[start:start + CLASSIFICATION_BATCH_KEYS]
        result = client.query(
            "SELECT toString(date) AS d, countIf(NOT classification_pit) FROM screener_price_tech_daily FINAL "
            "WHERE date IN {dates:Array(Date)} AND ticker IN {tickers:Array(String)} "
            "AND has({keys:Array(String)}, concat(toString(date), '|', ticker)) GROUP BY date",
            parameters={"dates": [_iso(d) for d in sorted({d for d, _ in batch})],
                        "tickers": sorted({t for _, t in batch}), "keys": [f"{d}|{t}" for d, t in batch]},
        )
        for d, not_pit in result.result_rows:
            out[d]["not_pit"] += int(not_pit)
    return out


__all__ = ["CAPTURE_KIND", "CAPTURE_VERSION", "build_capture", "classification_counts", "decision_dates",
           "market_rows"]
