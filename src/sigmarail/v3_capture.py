"""Capture a version 3 strategy's Universe query results for one run (ADR 0014, ADR 0015).

Decisions for session D use data through the session before D (ADR 0015), so the
decision data dates of a run over ``[start, end]`` are the screener sessions before
each screener session in that range: the latest session before ``start`` (when the
screener has one) and every session from ``start`` up to, but not including, ``end``.

Each decision date's ``members`` are the rows of the document's Universe query on that
date, in query order. Every ticker that is a member on any date may be held, so on each
date where such a ticker is not a member, its query fields are its ``others`` row, as
``sigmarail.universe_v3.run_held_rows_query`` returns it: the same fields, no order or
limit. Held symbols that leave the universe keep a row (``row.in_universe`` false). A
ticker with no screener row on a date has none.

ADR 0158: those per-date statements define the rows, and a run reads them a calendar month at
a time. One statement per month returns each date's members in order. Once every month's
members are known, a second returns the query fields of every member of the run on each date
of the month. A month ClickHouse has too little memory for is read in smaller pieces, down to
the per-date statements for one date. A query whose range statements can't be written, or
could give another value, uses the per-date statements for the whole run.

The two statements of a month are not one snapshot. If the screener's data changes between them,
a member can keep its place from before the change with fields from after it; only a member whose
row is gone ends the run. Per-date reading has the same limit between a date's members and others.

ADR 0041: an ``others`` row ranks against the Universe population, the rows that pass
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

``progress``, when given, is called as ``progress(phase, done, total)`` with phase
``"members"`` and then ``"others"``: before the first date of each phase (``done`` 0) and after
each statement, with the number of decision dates read so far.

The rows of a long, wide run don't fit in memory (issue #1331), so :func:`build_capture` keeps
each date's rows in a temporary file as they arrive: its ``members``, ``others`` and
``cost_rows`` are ``sigmarail_lab.v3.session_rows.SessionRows``, which read like the mappings
above. ``close_sessions`` frees the file once the package is written.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, timedelta
from itertools import groupby, islice
from typing import Any

from sigmarail_spec.document import (
    MARKET_FIELDS,
    MARKET_TABLE,
    MARKET_TICKER,
    load_document,
    param_values,
    reads_market,
)
from sigmarail_spec.lang.query import dump_query, parse_query

from sigmarail.fingerprints import is_memory_limit_error
from sigmarail.screener_sessions import unloaded_sessions
from sigmarail.universe import universe_session_dates
from sigmarail.universe_v3 import (
    compile_universe_query,
    execute_universe_query,
    run_held_rows_query,
    run_held_rows_range,
    run_universe_range,
    sql_hash,
    why_not_by_range,
)
from sigmarail_lab.v3.session_rows import SessionRows

logger = logging.getLogger(__name__)

CAPTURE_KIND = "sigmarail.universe_capture"
#: Version 2: ``others`` rank against the Universe population (ADR 0041).
CAPTURE_VERSION = 2

#: The daily price bars a session's file holds (ADR 0150 rule 3), and their fields there.
BAR_TABLE = "daily_prices"
BAR_FIELDS = ("open", "high", "low", "closeunadj", "volume")

#: Most rows one statement returns to a run: a month of about 1,100 tickers. A run with more
#: tickers reads fewer dates at a time, so one statement's rows stay small in memory.
MAX_FIELD_ROWS = 25_000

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


def _others(query_json: dict[str, Any], values: dict[str, Any], as_of: str, universe: list[str],
            present: set[str], client: Any) -> dict[str, dict[str, Any]]:
    """The per-date statement's rows for the run's tickers that aren't members on ``as_of``."""
    missing = [t for t in universe if t not in present]
    # One statement however many tickers: they are one Array parameter (issue #141).
    return {str(row["ticker"]): row for row in run_held_rows_query(query_json, as_of, missing, values, client=client)}


def _read_per_date(query_json: dict[str, Any], values: dict[str, Any], dates: list[str], members: SessionRows,
                   others: SessionRows, client: Any, report: Progress) -> None:
    """Fill ``members`` and ``others`` with one or two statements for each date."""
    report("members", 0, len(dates))
    for done, as_of in enumerate(dates, start=1):
        members.add(as_of, execute_universe_query(query_json, as_of, values, client=client)["rows"])
        report("members", done, len(dates))

    universe = sorted(members.tickers)
    report("others", 0, len(dates))
    for done, as_of in enumerate(dates, start=1):
        found = _others(query_json, values, as_of, universe, {str(row["ticker"]) for row in members[as_of]}, client)
        if found:
            others.add(as_of, found)
        # Every date counts toward progress, including one with nothing to look up.
        report("others", done, len(dates))


def _months(dates: list[str], most: int | None = None) -> Iterator[list[str]]:
    """The ascending ISO ``dates`` by calendar month, each month in runs of at most ``most`` dates."""
    for _, month in groupby(dates, key=lambda d: d[:7]):
        days = list(month)
        size = most or len(days)
        yield from (days[i: i + size] for i in range(0, len(days), size))


def _in_pieces(dates: list[str], read: Callable[[list[str]], dict[str, Any]],
               read_date: Callable[[str], Any]) -> Iterator[tuple[list[str], dict[str, Any]]]:
    """``(dates, read(dates))``, halving the dates after each ClickHouse memory error.

    ``read_date`` reads a single date that still doesn't fit. Any other error is the run's.
    """
    try:
        found = read(dates)
    except Exception as error:
        if not is_memory_limit_error(error):
            raise
        logger.info("ClickHouse had too little memory to read %s sessions in one statement (%s to %s); "
                    "reading them in smaller pieces", len(dates), dates[0], dates[-1])
    else:
        yield dates, found
        return
    if len(dates) == 1:
        yield dates, {dates[0]: read_date(dates[0])}
        return
    half = len(dates) // 2
    yield from _in_pieces(dates[:half], read, read_date)
    yield from _in_pieces(dates[half:], read, read_date)


def _read_by_month(query_json: dict[str, Any], values: dict[str, Any], dates: list[str], members: SessionRows,
                   others: SessionRows, client: Any, report: Progress) -> None:
    """Fill ``members`` and ``others`` with two statements for each month (ADR 0158)."""
    def member_tickers(days: list[str]) -> dict[str, list[str]]:
        return run_universe_range(query_json, days[0], days[-1], values, client=client)

    def member_tickers_on(day: str) -> list[str]:
        return [str(row["ticker"]) for row in execute_universe_query(query_json, day, values, client=client)["rows"]]

    in_order: dict[str, list[str]] = {}
    done = 0
    report("members", 0, len(dates))
    for month in _months(dates):
        for days, found in _in_pieces(month, member_tickers, member_tickers_on):
            in_order.update((day, found.get(day, [])) for day in days)
            done += len(days)
            report("members", done, len(dates))

    universe = sorted({ticker for tickers in in_order.values() for ticker in tickers})

    def field_rows(days: list[str]) -> dict[str, dict[str, dict[str, Any]]]:
        if not universe:
            return {}
        return run_held_rows_range(query_json, days[0], days[-1], universe, values, client=client)

    def field_rows_on(day: str) -> dict[str, dict[str, Any]]:
        rows = {str(row["ticker"]): row
                for row in execute_universe_query(query_json, day, values, client=client)["rows"]}
        return {**rows, **_others(query_json, values, day, universe, set(rows), client)}

    done = 0
    report("others", 0, len(dates))
    for block in _months(dates, max(1, MAX_FIELD_ROWS // max(1, len(universe)))):
        for days, found in _in_pieces(block, field_rows, field_rows_on):
            for day in days:
                rows = found.get(day, {})
                if any(ticker not in rows for ticker in in_order[day]):
                    raise RuntimeError(f"The market data for {day} changed while the run's data was being read. "
                                       "Start the run again.")
                members.add(day, [rows.pop(ticker) for ticker in in_order[day]])
                if rows:
                    others.add(day, rows)
            done += len(days)
            report("others", done, len(dates))


def build_capture(
    document: Mapping[str, Any], params: Mapping[str, Any] | None, *, start: date | str, end: date | str, client: Any,
    progress: Progress | None = None, cost_fields: Iterable[str] = (),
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
    unloaded = unloaded_sessions(parse_query(query_json), [date.fromisoformat(d) for d in dates],
                                 lambda sql, bound: client.query(sql, parameters=bound).result_rows, values)
    if unloaded:
        day = max(missing for _, missing in unloaded.values())
        raise RuntimeError(f"The market data for {day} is not fully loaded yet. Start the run again once it is.")

    members, others, cost_values = SessionRows.spool(3)
    try:
        # The per-date statement names the capture's query, however it is read. Its text does not
        # depend on the date.
        query_sql_hash = sql_hash(compile_universe_query(query_json, start, values)[1])
        reason = why_not_by_range(query_json, values)
        if reason is None:
            logger.info("Reading the Universe query for %s sessions a month at a time", len(dates))
            _read_by_month(query_json, values, dates, members, others, client, report)
        else:
            logger.info("Reading the Universe query for %s sessions one session at a time, because of this query: %s",
                        len(dates), reason)
            _read_per_date(query_json, values, dates, members, others, client, report)

        # Only strategies that read the market carry market rows (ADR 0033).
        market = market_rows(dates, client=client) if reads_market(dict(document)) else None
        # ADR 0046: the screener fields the run's cost expressions read, for every symbol the run
        # could trade on each decision date (members and held others).
        costs = sorted(set(cost_fields))
        if costs:
            tickers = ((d, sorted({str(r["ticker"]) for r in members[d]} | set(others.get(d, {})))) for d in dates)
            for batch in _cost_row_batches(tickers, costs, client=client):
                for as_of, rows in batch.items():
                    cost_values.add(as_of, rows)
        classification = classification_counts(members, client=client)
    except BaseException:
        members.close()  # the file all three share
        raise
    return {
        "kind": CAPTURE_KIND,
        "version": CAPTURE_VERSION,
        "fields": fields,
        "members": members,
        "others": others,
        **({} if market is None else {"market": market}),
        **({"cost_fields": costs, "cost_rows": cost_values} if costs else {}),
        "classification": classification,
        "query_sql_hash": query_sql_hash,
    }


def initial_capture(document: Mapping[str, Any], params: Mapping[str, Any] | None, *,
                    cost_fields: Iterable[str] = ()) -> dict[str, Any]:
    """A paper package's initial capture (ADR 0099 rules 2 and 5, as amended): the query's
    fields and no dates, under the statement's hash. Every date a deployment reads comes from
    :func:`capture_date`. Needs no warehouse."""
    doc = load_document(dict(document))
    values = param_values(doc, dict(params or {}))
    query_json = dump_query(doc.universe.query)
    costs = sorted(set(cost_fields))
    return {
        "kind": CAPTURE_KIND,
        "version": CAPTURE_VERSION,
        "fields": list(doc.universe.query.fields),
        "members": {},
        "others": {},
        **({"market": {}} if reads_market(dict(document)) else {}),
        **({"cost_fields": costs, "cost_rows": {}} if costs else {}),
        "classification": {},
        # The statement text does not depend on the date: the date is a bound parameter.
        "query_sql_hash": sql_hash(compile_universe_query(query_json, date(2000, 1, 3), values)[1]),
    }


def capture_date(
    document: Mapping[str, Any], params: Mapping[str, Any] | None, *, data_date: date | str,
    earlier_members: Iterable[str], held: Iterable[str], client: Any, cost_fields: Iterable[str] = (),
    benchmark: str | None = None,
) -> dict[str, Any]:
    """One data date of a live deployment, in the version 2 capture format (ADR 0099 rule 1).

    The same queries as :func:`build_capture` for the one date: the Universe query for the
    members, the held-rows query for the others (ranked as ADR 0041 ranks held rows), the
    market row when the strategy reads the market, the classification counts, and the cost
    rows of ``cost_fields``.

    The others differ from a backtest's, which take members of every date of the run. As of
    ``data_date`` they are ``earlier_members`` (every ticker that was a member in an earlier
    session of the deployment) and ``held`` (tickers the deployment holds or has an open order
    in), less the date's own members. A ticker with no screener row on the date has none.

    A date also holds what a backtest's capture leaves to LEAN's own price files (ADR 0150 rules
    3 and 8), each keyed by the date:

    * ``bars``: the as-traded bar (:func:`bar_rows`) of every member, earlier member and held
      ticker, with or without a screener row. ``None`` says the ticker has no bar that day, so no
      price (ADR 0042).
    * ``actions``: the cash dividends and splits (:func:`action_rows`) of those tickers that take
      effect at the date's session.
    * ``benchmark``, when one is given: its ``ticker``, its ``closeunadj`` (``None`` without a
      bar) and its ``actions``.

    Read-only.
    """
    as_of = _iso(data_date).isoformat()
    doc = load_document(dict(document))
    values = param_values(doc, dict(params or {}))
    query_json = dump_query(doc.universe.query)

    result = execute_universe_query(query_json, as_of, values, client=client)
    members = {as_of: result["rows"]}
    present = {str(row["ticker"]) for row in result["rows"]}
    missing = sorted(({str(t) for t in earlier_members} | {str(t) for t in held}) - present)
    others: dict[str, dict[str, dict[str, Any]]] = {}
    if missing:
        found = {str(row["ticker"]): row for row in run_held_rows_query(query_json, as_of, missing, values, client=client)}
        if found:
            others[as_of] = {t: found[t] for t in sorted(found)}

    market = market_rows([as_of], client=client) if reads_market(dict(document)) else None
    costs = sorted(set(cost_fields))
    tickers = {as_of: sorted(present | set(others.get(as_of, {})))}
    cost_row_values = cost_rows(tickers, costs, client=client) if costs else None

    in_file = sorted(present | set(missing))
    priced = sorted({*in_file, *([benchmark] if benchmark else [])})
    bars = bar_rows(as_of, priced, client=client)
    actions = action_rows(as_of, priced, client=client)
    return {
        "kind": CAPTURE_KIND,
        "version": CAPTURE_VERSION,
        "fields": list(doc.universe.query.fields),
        "members": members,
        "others": others,
        **({} if market is None else {"market": market}),
        **({} if cost_row_values is None else {"cost_fields": costs, "cost_rows": cost_row_values}),
        "classification": classification_counts(members, client=client),
        "bars": {as_of: {t: bars.get(t) for t in in_file}},
        "actions": {as_of: {t: actions[t] for t in in_file if t in actions}},
        **({"benchmark": {as_of: {"ticker": benchmark, "closeunadj": (bars.get(benchmark) or {}).get("closeunadj"),
                                  "actions": actions.get(benchmark, [])}}} if benchmark else {}),
        "query_sql_hash": result["sql_hash"],
    }


def bar_rows(data_date: date | str, tickers: list[str], *, client: Any) -> dict[str, dict[str, float | None]]:
    """``{ticker: {open, high, low, closeunadj, volume}}``: each ticker's bar of the date as it traded.

    ``daily_prices`` restates every column but ``closeunadj`` for later splits, so the others are
    put back by ``closeunadj / close``. The rows, the scaling and the rounding are those of LEAN's
    ClickHouse provider, which a backtest's bars come from; but an unknown open, high or low stays
    ``None``, where the provider reads the close. A ticker without a bar that day is absent.
    """
    if not tickers:
        return {}
    result = client.query(
        "SELECT ticker, round(open * k * 10000) / 10000, round(high * k * 10000) / 10000, "
        "round(low * k * 10000) / 10000, closeunadj, round(volume / k) "
        "FROM (SELECT ticker, open, high, low, volume, closeunadj, closeunadj / close AS k "
        f"FROM {BAR_TABLE} FINAL WHERE date = {{day:Date}} AND ticker IN {{tickers:Array(String)}} "
        "AND close > 0 AND closeunadj > 0 AND volume IS NOT NULL) ORDER BY ticker",
        parameters={"day": _iso(data_date), "tickers": tickers},
    )
    return {str(row[0]): {n: (None if v is None else float(v)) for n, v in zip(BAR_FIELDS, row[1:])}
            for row in result.result_rows}


def action_rows(data_date: date | str, tickers: list[str], *, client: Any) -> dict[str, list[dict[str, Any]]]:
    """``{ticker: [{action, value}, ...]}``: the ``dividend`` and ``split`` rows of ``actions``
    that take effect at the date's session. A ticker with none is absent.

    Those are the rows dated after the session before (the latest earlier date with prices) and on
    or before the date: LEAN's provider also applies a row dated on a weekend or holiday at the
    next session. As there, a value of zero or below is not an event.

    A dividend's ``value`` is cash per share held on the data date, after every split listed with
    it. The source divides it by every split since, so it is multiplied by the splits after the
    date that are loaded with the prices. A split's ``value`` is its ratio (2 for 2-for-1). An
    unknown value stays ``None``. Rows that repeat a date, action and value under another contra
    ticker are one event.
    """
    if not tickers:
        return {}
    result = client.query(
        # max() of no rows is 1970-01-01, so without an earlier session only the date's own rows count.
        f"WITH (SELECT if(count() = 0, {{day:Date}} - 1, max(date)) FROM {BAR_TABLE} WHERE date < {{day:Date}}) "
        "AS session_before "
        "SELECT ticker, arrayMap(e -> (e.2, e.3), "
        "groupUniqArrayIf((date, toString(action), value), date <= {day:Date})) AS effective, "
        "groupUniqArrayIf((date, assumeNotNull(value)), action = 'split' AND date > {day:Date} AND value > 0) "
        "FROM actions FINAL WHERE ticker IN {tickers:Array(String)} AND action IN ('dividend', 'split') "
        "AND (value IS NULL OR value > 0) "
        f"AND date > session_before AND date <= (SELECT max(date) FROM {BAR_TABLE}) "
        "GROUP BY ticker HAVING notEmpty(effective) ORDER BY ticker",
        parameters={"day": _iso(data_date), "tickers": tickers},
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for ticker, effective, later_splits in result.result_rows:
        ratio = math.prod(float(r) for _, r in later_splits)
        rows = []
        for action, value in sorted(effective, key=lambda e: (e[0], e[1] is None, e[1] or 0.0)):
            if value is not None:
                value = round(float(value) * ratio, 6) if action == "dividend" and later_splits else float(value)
            rows.append({"action": str(action), "value": value})
        out[str(ticker)] = rows
    return out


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


#: Decision dates read per cost-row query: their tickers are one Array parameter.
COST_ROWS_BATCH_DATES = 50


def cost_rows(tickers_by_date: Mapping[str, list[str]], fields: list[str], *, client: Any) -> dict[str, dict[str, dict]]:
    """``{as_of: {ticker: {field: value}}}``: the screener fields run costs read (ADR 0046), for each
    date's tickers. A ticker without a screener row on a date has none (its fields are unknown)."""
    out: dict[str, dict[str, dict]] = {}
    for batch in _cost_row_batches(tickers_by_date.items(), fields, client=client):
        out.update(batch)
    return out


def _cost_row_batches(
    tickers_by_date: Iterable[tuple[str, list[str]]], fields: list[str], *, client: Any
) -> Iterator[dict[str, dict[str, dict]]]:
    """:func:`cost_rows`, one statement's dates at a time; ``tickers_by_date`` is read as it goes."""
    from sigmarail_spec.lang.screener import screener_catalog

    catalog = screener_catalog()
    unknown = [f for f in fields if catalog.get("row", f) is None]
    if unknown:
        raise ValueError(f"run costs read fields the screener lacks: {', '.join(unknown)}")
    dated = ((d, tickers) for d, tickers in tickers_by_date if tickers)
    columns = ", ".join(f"`{f}`" for f in fields)
    while batch := dict(islice(dated, COST_ROWS_BATCH_DATES)):
        tickers = sorted({t for day in batch.values() for t in day})
        result = client.query(
            f"SELECT toString(date) AS d, ticker, {columns} FROM screener_price_tech_daily FINAL "
            "WHERE date IN {dates:Array(Date)} AND ticker IN {tickers:Array(String)} ORDER BY date, ticker",
            parameters={"dates": [_iso(d) for d in batch], "tickers": tickers},
        )
        wanted = {d: set(day) for d, day in batch.items()}
        out: dict[str, dict[str, dict]] = {}
        for row in result.result_rows:
            d, ticker = row[0], str(row[1])
            if ticker in wanted.get(d, ()):
                out.setdefault(d, {})[ticker] = {f: (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool)
                                                     else v) for f, v in zip(fields, row[2:])}
        yield out


#: ``date|ticker`` keys per classification statement. The keys are one HTTP form field, which
#: ClickHouse limits to 128 KiB (``http_max_field_value_size``); 2,000 keys of ~18 bytes stay
#: well under it however wide the Universe or long the run.
CLASSIFICATION_BATCH_KEYS = 2_000


def classification_counts(members: Mapping[str, list[dict[str, Any]]], *, client: Any) -> dict[str, dict[str, int]]:
    """``{as_of: {"rows": n, "not_pit": k}}``: each date's members, and those whose screener
    row has ``classification_pit`` false (ADR 0047 rule 4). Statements hold at most
    ``CLASSIFICATION_BATCH_KEYS`` members; a date wider than that spans several, and its counts add."""
    out: dict[str, dict[str, int]] = {d: {"rows": 0, "not_pit": 0} for d in members}

    def members_by_date() -> Iterator[tuple[str, str]]:
        # One date's rows at a time (issue #1331).
        for d in sorted(members):
            rows = members[d]
            out[d]["rows"] = len(rows)
            yield from ((d, t) for t in sorted({str(row["ticker"]) for row in rows}))

    pairs = members_by_date()
    while batch := list(islice(pairs, CLASSIFICATION_BATCH_KEYS)):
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


__all__ = ["BAR_FIELDS", "BAR_TABLE", "CAPTURE_KIND", "CAPTURE_VERSION", "action_rows", "bar_rows", "build_capture",
           "capture_date", "classification_counts", "cost_rows", "decision_dates", "initial_capture", "market_rows"]
