"""Results of a version 3 Universe query for Studio's Universe tab (issue #193).

Every function here runs the document's query through :func:`compile_universe_query`, the
statement a run's capture executes (``sigmarail.v3_capture.build_capture``), so the members
shown are the members a run would capture on that session. The sector figures join each
member's ``sector``, ``rs_rating`` and ``atr_14_pct`` from the screener row of the same
session; the query itself is not changed. Each sector lists its members' tickers, so a client
can filter the query's rows by sector without the query returning ``sector`` (#1207). Read-only.
"""

from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from pydantic import ValidationError
from sigmarail_spec.document import (
    DocumentError,
    ParamSpec,
    check_history_params,
    check_limit_params,
    inline_defs,
)
from sigmarail_spec.lang import dump_query, parse_query
from sigmarail_spec.lang.screener import SCREENER_TABLE

from sigmarail.screener_sessions import unloaded_sessions
from sigmarail.universe_v3 import (
    UniverseQueryError,
    _checked_query,
    compile_universe_query,
    execute_universe_query,
)

#: Screener columns summarised per sector (the schema 2 summary's columns that the screener holds).
SECTOR_METRICS = ("rs_rating", "atr_14_pct")
UNKNOWN_SECTOR = "Unknown / unclassified"
#: Most sessions charted for one window; a longer window is sampled evenly, last session kept.
DEFAULT_MAX_POINTS = 60
MAX_POINTS = 260
#: Sessions queried at once. Each worker opens its own client.
WORKERS = 4


def _problem(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def _declared_params(raw: Any) -> dict[str, ParamSpec]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise UniverseQueryError([_problem("invalid_params", "params", "params must be an object (use {} for none)")])
    specs, problems = {}, []
    for name, value in raw.items():
        try:
            specs[name] = ParamSpec.model_validate(value)
        except ValidationError as exc:
            problems += [_problem("invalid_param", ".".join(["params", str(name), *map(str, e["loc"])]), e["msg"])
                         for e in exc.errors(include_url=False)]
    if problems:
        raise UniverseQueryError(problems)
    return specs


def document_query(document: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The document's Universe query (``defs`` inlined) and its declared parameter values.

    Only ``params``, ``defs`` and ``universe.query`` are read, so a draft whose other slots
    are unfinished still previews its Universe (#441). The query gets the checks the whole-document
    validation gives it, and every problem is a :class:`UniverseQueryError` about the query, raised
    before anything reads ClickHouse.
    """
    data = dict(document)
    defs = data.get("defs", {})
    if not isinstance(defs, dict):
        raise UniverseQueryError([_problem("invalid_defs", "defs", "defs must be an object (use {} for none)")])
    universe = data.get("universe")
    query_json = universe.get("query") if isinstance(universe, dict) else None
    if not isinstance(query_json, dict):
        raise UniverseQueryError([_problem("missing_query", "universe.query",
                                           "the Universe has no query yet: write its query to preview members")])
    try:
        query_json = inline_defs(query_json, defs)
    except DocumentError as exc:
        raise UniverseQueryError([_problem(d.code, "universe.query" if d.path in ("", "$") else d.path, d.message)
                                  for d in exc.diagnostics]
                                 or [_problem("invalid_defs", "defs", str(exc))]) from exc
    specs = _declared_params(data.get("params"))
    values = {name: spec.value for name, spec in specs.items()}
    # The query against the screener and these parameters, as compile_universe_query checks it.
    try:
        query = _checked_query(query_json, values)
    except UniverseQueryError as exc:
        raise UniverseQueryError([
            {**d, "path": "universe.query" if d["path"] in ("", "$") else f"universe.query.{d['path']}"}
            for d in exc.diagnostics
        ]) from exc
    problems = [*check_history_params(query, specs), *check_limit_params(query, specs)]
    ticker = query.fields.get("ticker")
    if ticker is None or not (getattr(ticker, "type", None) == "ref" and ticker.ns == "row" and ticker.field == "ticker"):
        problems.append(_problem("missing_ticker", "universe.query.fields",
                                 "the query must return ticker as {type: ref, ns: row, field: ticker}"))
    if problems:
        raise UniverseQueryError([p if isinstance(p, dict) else _problem(p.code, p.path, p.message) for p in problems])
    return dump_query(query), values


def _client(client: Any | None) -> Any:
    if client is not None:
        return client
    from sigmarail.database import get_client

    return get_client()


def sessions_between(start: str, end: str, *, client: Any) -> list[str]:
    """Screener sessions in ``[start, end]``, oldest first."""
    result = client.query(
        f"SELECT date FROM {SCREENER_TABLE} WHERE date >= toDate(%(start)s) AND date <= toDate(%(end)s) "
        "GROUP BY date ORDER BY date",
        parameters={"start": start, "end": end},
    )
    return [row[0].isoformat() if hasattr(row[0], "isoformat") else str(row[0]) for row in result.result_rows]


def loaded_sessions(query_json: dict[str, Any], params: Mapping[str, Any], sessions: list[str], *, client: Any) -> list[str]:
    """``sessions`` without those a table the query reads doesn't hold yet (#1682)."""
    unloaded = unloaded_sessions(
        parse_query(query_json), [date.fromisoformat(d) for d in sessions],
        lambda sql, values: client.query(sql, parameters=values).result_rows, params)
    return [d for d in sessions if date.fromisoformat(d) not in unloaded]


def latest_session(through: str, *, client: Any) -> str | None:
    """The last screener session on or before ``through``."""
    result = client.query(
        f"SELECT max(date) FROM {SCREENER_TABLE} WHERE date <= toDate(%(through)s)",
        parameters={"through": through},
    )
    value = result.result_rows[0][0] if result.result_rows else None
    if value is None or str(value) == "1970-01-01":
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def sample_sessions(sessions: list[str], max_points: int) -> list[str]:
    """At most ``max_points`` sessions, evenly spaced, always keeping the first and the last."""
    if max_points < 2 or len(sessions) <= max_points:
        return list(sessions)
    step = (len(sessions) - 1) / (max_points - 1)
    picked = sorted({round(i * step) for i in range(max_points)})
    return [sessions[i] for i in picked]


def _joined(sql: str, select: str, group: str) -> str:
    """``select`` over the query's rows joined to their screener row on the same session."""
    metrics = ", ".join(SECTOR_METRICS)
    return f"""
        SELECT {select}
        FROM ({sql}) AS q
        LEFT JOIN (
            SELECT ticker, sector, {metrics}
            FROM {SCREENER_TABLE} FINAL
            WHERE date = {{as_of:Date}}
        ) AS m ON m.ticker = q.ticker
        {group}
    """


_SECTOR = f"coalesce(nullIf(trimBoth(ifNull(toString(m.sector), '')), ''), '{UNKNOWN_SECTOR}')"


def sector_counts(query_json: dict[str, Any], as_of: str, params: dict[str, Any], *, client: Any) -> list[tuple[str, int]]:
    """``(sector, members)`` for one session, largest first."""
    _, sql, values = compile_universe_query(query_json, as_of, params)
    result = client.query(
        _joined(sql, f"{_SECTOR} AS sector, count() AS members", "GROUP BY sector ORDER BY members DESC, sector"),
        parameters=values,
    )
    return [(str(sector), int(count)) for sector, count in result.result_rows]


def sector_summary(query_json: dict[str, Any], as_of: str, params: dict[str, Any], *, client: Any) -> dict[str, Any]:
    """Every member of one session by sector: count, tickers, and mean and quartiles of each metric.

    ``tickers`` (sorted) is the sector's members by the same screener join that counts them, so a
    filter by sector on the query's rows matches the count the summary shows (#1207).
    """
    _, sql, values = compile_universe_query(query_json, as_of, params)
    metric_sql = ",\n".join(
        f"avgIf(toFloat64(m.{name}), isFinite(toFloat64(m.{name}))) AS {name}_mean, "
        f"quantilesExactIf(0.25, 0.5, 0.75)(toFloat64(m.{name}), isFinite(toFloat64(m.{name}))) AS {name}_q, "
        f"countIf(isFinite(toFloat64(m.{name}))) AS {name}_n"
        for name in SECTOR_METRICS
    )
    result = client.query(
        _joined(
            sql,
            f"{_SECTOR} AS sector, grouping(sector) AS is_total, count() AS members, "
            f"arraySort(groupArray(toString(q.ticker))) AS tickers, {metric_sql}",
            "GROUP BY ROLLUP(sector) ORDER BY is_total DESC, members DESC, sector",
        ),
        parameters=values,
    )
    columns = list(result.column_names)
    total: dict[str, Any] = {"count": 0, **{name: None for name in SECTOR_METRICS}}
    sectors: list[dict[str, Any]] = []
    for raw in result.result_rows:
        row = dict(zip(columns, raw, strict=True))
        entry = {"count": int(row["members"]), **{name: _metric(row, name) for name in SECTOR_METRICS}}
        if int(row.get("is_total") or 0):
            total = entry
        else:
            sectors.append({"sector": str(row["sector"]), "tickers": [str(t) for t in row["tickers"]], **entry})
    return {"as_of": as_of, "count": total["count"], "universe": total, "sectors": sectors}


def _metric(row: dict[str, Any], name: str) -> dict[str, float | int] | None:
    count = int(row.get(f"{name}_n") or 0)
    quartiles = list(row.get(f"{name}_q") or [])
    if count == 0 or len(quartiles) != 3:
        return None
    return {"count": count, "mean": float(row[f"{name}_mean"]), "q1": float(quartiles[0]),
            "median": float(quartiles[1]), "q3": float(quartiles[2])}


def universe_members(document: Mapping[str, Any], as_of: str, *, client: Any | None = None) -> dict[str, Any]:
    """The query's rows on the last session on or before ``as_of``, with the sector summary.

    ``rows`` hold exactly the query's ``fields``, in declared order, as the capture stores them.
    """
    query_json, params = document_query(document)
    client = _client(client)
    session = latest_session(as_of, client=client)
    if session is not None and not loaded_sessions(query_json, params, [session], client=client):
        earlier = loaded_sessions(query_json, params, sessions_between("1970-01-01", session, client=client), client=client)
        session = earlier[-1] if earlier else None
    if session is None:
        return {"as_of": None, "requested_as_of": as_of, "fields": list(query_json["fields"]), "rows": [],
                "count": 0, "sql_hash": None, "sectors": None}
    result = execute_universe_query(query_json, session, params, client=client)
    return {
        "as_of": session,
        "requested_as_of": as_of,
        "fields": list(query_json["fields"]),
        "rows": result["rows"],
        "count": len(result["rows"]),
        "sql_hash": result["sql_hash"],
        "sectors": sector_summary(query_json, session, params, client=client),
    }


def universe_history(
    document: Mapping[str, Any], start: str, end: str, *, max_points: int = DEFAULT_MAX_POINTS,
    client: Any | None = None, client_factory: Any | None = None,
) -> dict[str, Any]:
    """Members and members by sector per session over ``[start, end]``.

    A window with more than ``max_points`` sessions is sampled evenly (``summary.sampled``).
    The result has the shape of the schema 2 range summary the membership charts read:
    ``dates``, ``member_counts``, ``sector_counts`` and ``summary``.
    """
    if date.fromisoformat(start) > date.fromisoformat(end):
        start, end = end, start
    max_points = min(max(int(max_points), 2), MAX_POINTS)
    query_json, params = document_query(document)
    compile_universe_query(query_json, end, params)  # an invalid query fails before any session runs
    reader = _client(client)
    sessions = loaded_sessions(query_json, params, sessions_between(start, end, client=reader), client=reader)
    dates = sample_sessions(sessions, max_points)

    factory = client_factory or (lambda: _client(None))

    def run(chunk: list[str]) -> list[tuple[str, list[tuple[str, int]]]]:
        own = factory()
        try:
            return [(d, sector_counts(query_json, d, params, client=own)) for d in chunk]
        finally:
            close = getattr(own, "close", None)
            if close is not None and own is not client:
                close()

    chunks = [dates[i::WORKERS] for i in range(WORKERS) if dates[i::WORKERS]]
    by_date: dict[str, list[tuple[str, int]]] = {}
    with ThreadPoolExecutor(max_workers=max(len(chunks), 1)) as pool:
        for part in pool.map(run, chunks):
            by_date.update(part)

    member_counts = [sum(count for _, count in by_date[d]) for d in dates]
    return {
        "start_date": start,
        "end_date": end,
        "dates": dates,
        "member_counts": member_counts,
        "sector_counts": [{"date": d, "sector": s, "count": c} for d in dates for s, c in by_date[d]],
        "summary": {
            "trading_days": len(sessions),
            "points": len(dates),
            "sampled": len(dates) < len(sessions),
            "avg_members_per_day": round(sum(member_counts) / len(dates), 1) if dates else 0,
            "min_members_per_day": min(member_counts, default=0),
            "max_members_per_day": max(member_counts, default=0),
        },
    }


__all__ = [
    "DEFAULT_MAX_POINTS",
    "SECTOR_METRICS",
    "document_query",
    "sample_sessions",
    "sector_counts",
    "sector_summary",
    "universe_history",
    "universe_members",
]
