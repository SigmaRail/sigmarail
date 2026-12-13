"""Each condition's rows left and rows removed alone on every session of a range (ADR 0114).

For a version 3 query, its params and ``[start, end]``, every session of the trading calendar
(``daily_price_sequence``) in the range gets the counts :func:`sigmarail.universe_funnel.count_funnel`
gives on that one date: ``scanned``, ``matched``, ``members`` (``matched`` capped by ``limit``),
``cut`` (``matched`` less ``members``) and, for each line (the items of a top-level ``all``,
else the whole ``where``, ADR 0054 rule 3), ``left``, ``alone`` and ``unknown``.

* **In ClickHouse** (rule 2). Each line is a column of one range statement
  (:func:`sigmarail.lang.query_range_sql.query_range_columns_sql`), counted by date with
  ``countIf``; no row reaches Python. History nodes are lowered over the range (rule 3).
* **In chunks.** The range runs as consecutive chunks of at most :data:`CHUNK_SESSIONS`
  sessions, one statement each, with the caller's settings (the backend's memory cap). The
  caller's client carries the request's time limit. A statement that fails raises, so no
  partial series is ever returned.
* **Unknown, never zero.** A calendar session with no screener rows has no counts: it is
  ``null`` in the series and left out of the summary, which says how many there were.
* **Sized to the question** (rule 5, ADR 0053). A summary over the range, then the series in
  ``bucket`` (``session`` ... ``year``; by default the finest with at most 260 points): each
  point has the mean, least and most of each count over its counted sessions.
* ``base`` (another query) is counted on the same sessions; ``group_by="sector"`` (rule 6)
  also counts ``matched`` and ``members`` per sector, the spine's point-in-time ``sector``.

Read-only; nothing is stored.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from sigmarail_spec.document import DocumentError, inline_defs
from sigmarail_spec.lang import Query, parse_query
from sigmarail_spec.lang.screener import SCREENER_TABLE

from sigmarail.lang.query_range_sql import query_range_columns_sql, query_range_to_sql
from sigmarail.lang.query_sql import history_reach, resolve_limit
from sigmarail.lang.sql import SqlLoweringError
from sigmarail.screen_store import BUCKETS, pick_bucket
from sigmarail.universe_funnel import where_lines
from sigmarail.universe_v3 import UniverseQueryError, _as_date, _checked_query

#: Sessions counted by one statement (ADR 0114 rule 2).
CHUNK_SESSIONS = 260
GROUP_BY = ("sector",)
CALENDAR_TABLE = "daily_price_sequence"
QUERY_COUNTS = ("scanned", "matched", "members", "cut")
LINE_COUNTS = ("left", "alone", "unknown")
SECTOR_COUNTS = ("matched", "members")

_LINE = "line_{}"
_SECTOR = "sector"


class Prepared:
    """A checked query with its lines, the derived query that computes them and its limit."""

    def __init__(self, query_json: Mapping[str, Any], params: dict[str, Any], *, path: str = "",
                 defs: Mapping[str, Any] | None = None) -> None:
        if defs is not None and not isinstance(defs, Mapping):
            raise UniverseQueryError([{"code": "invalid_defs", "path": "defs",
                                       "message": "defs must be an object (use {} for none)"}])
        try:
            # A strategy's definitions are inlined as its Universe funnel inlines them.
            query_json = inline_defs(dict(query_json), dict(defs or {}))
        except DocumentError as exc:
            raise UniverseQueryError([
                {"code": d.code, "path": (path or "$") if d.path in ("", "$") else d.path, "message": d.message}
                for d in exc.diagnostics] or [{"code": "invalid_defs", "path": "defs", "message": str(exc)}]) from exc
        try:
            self.query: Query = _checked_query(dict(query_json), params)
        except UniverseQueryError as exc:
            if not path:
                raise
            raise UniverseQueryError([{**d, "path": path if d["path"] in ("", "$") else f"{path}.{d['path']}"}
                                      for d in exc.diagnostics]) from exc
        self.params = params
        self.lines = where_lines(self.query.where, prefix=path)
        # The lines are judged on the warm-up the whole query reads, as a run and the preview read it,
        # so a ticker counted in members is counted in matched (history_from, ADR 0114 rule 3).
        try:
            self.reach = history_reach(self.query, params)
        except SqlLoweringError as exc:
            raise UniverseQueryError([{"code": "not_compilable", "path": path or "$", "message": str(exc)}]) from exc
        self.described = [{"path": p, "text": node.describe()} for p, node in self.lines]
        try:
            self.limit = resolve_limit(self.query, params)
        except SqlLoweringError as exc:
            raise UniverseQueryError([{"code": "not_compilable", "path": path or "$", "message": str(exc)}]) from exc

    def derived(self, sector: bool) -> Query:
        """The query with no ``where``, order or limit, whose fields are its lines (and ``sector``)."""
        fields: dict[str, Any] = {"ticker": {"type": "ref", "ns": "row", "field": "ticker"}}
        fields.update({_LINE.format(i): node.model_dump(mode="json", by_alias=True)
                       for i, (_, node) in enumerate(self.lines)})
        if sector:
            fields[_SECTOR] = {"type": "ref", "ns": "row", "field": _SECTOR}
        return parse_query({"type": "query", "version": 3, "from": self.query.from_, "fields": fields})


def counts_sql(prepared: Prepared, start: date, end: date, *, sector: bool = False) -> tuple[str, dict[str, Any]]:
    """One statement: per date (and sector), ``scanned`` and each line's ``left``, ``alone`` and ``unknown``."""
    derived = prepared.derived(sector)
    columns = {name: node for name, node in derived.fields.items() if name != "ticker"}
    try:
        rows_sql, values = query_range_columns_sql(derived, columns, start=start, end=end, params=prepared.params,
                                                   warm_up_sessions=prepared.reach)
    except SqlLoweringError as exc:
        raise UniverseQueryError([{"code": "not_compilable", "path": "$", "message": str(exc)}]) from exc
    n = len(prepared.lines)
    truth = ", ".join(f'ifNull(toUInt8("{_LINE.format(i)}"), 0) = 1 AS t{i}, isNull("{_LINE.format(i)}") AS u{i}'
                      for i in range(n))
    sector_key = f"nullIf(trimBoth(toString(\"{_SECTOR}\")), '') AS sector_key" if sector else ""
    # Linear in the lines, so the statement stays far under max_query_size however many there are:
    # ``passed`` counts the lines a row passes and ``first_out`` is its first line not passed (0: none).
    tally = (f"toUInt32({' + '.join(f'toUInt32(t{i})' for i in range(n))}) AS passed, "
             f"arrayFirstIndex(x -> NOT x, [{', '.join(f't{i}' for i in range(n))}]) AS first_out") if n else ""
    inner = ", ".join(x for x in ('"date"', sector_key, truth, tally) if x)
    counts = ["count() AS scanned"]
    for i in range(n):
        counts.append(f"countIf(first_out = 0 OR first_out > {i + 1}) AS left_{i}")
    for i in range(n):
        counts.append(f"countIf(NOT t{i} AND passed = {n - 1}) AS alone_{i}")
    for i in range(n):
        counts.append(f"countIf(u{i}) AS unknown_{i}")
    keys = '"date", sector_key' if sector else '"date"'
    sql = (f"SELECT {keys}, {', '.join(counts)} FROM (SELECT {inner} FROM ({rows_sql})) "
           f"GROUP BY {keys} ORDER BY {keys}")
    return sql, values


def sector_members_sql(prepared: Prepared, start: date, end: date) -> tuple[str, dict[str, Any]]:
    """One statement: per date and sector, the members after the query's ``limit``."""
    try:
        members_sql, values = query_range_to_sql(prepared.query, start=start, end=end, params=prepared.params)
    except SqlLoweringError as exc:
        raise UniverseQueryError([{"code": "not_compilable", "path": "$", "message": str(exc)}]) from exc
    sql = (
        "SELECT r.date AS date, nullIf(trimBoth(toString(m.sector)), '') AS sector_key, count() AS members "
        f"FROM ({members_sql}) AS r "
        f"LEFT ANY JOIN (SELECT ticker, date, sector FROM {SCREENER_TABLE} FINAL "
        "WHERE date BETWEEN {range_start:Date} AND {range_end:Date}) AS m "
        "ON m.ticker = r.ticker AND m.date = r.date "
        "GROUP BY date, sector_key ORDER BY date, sector_key SETTINGS join_use_nulls = 1"
    )
    return sql, values


def calendar_sessions(start: date, end: date, *, client: Any, settings: dict[str, Any] | None = None) -> list[date]:
    """The trading calendar's sessions in ``[start, end]``, oldest first."""
    result = client.query(
        f"SELECT date FROM {CALENDAR_TABLE} FINAL WHERE date BETWEEN {{start:Date}} AND {{end:Date}} "
        "GROUP BY date ORDER BY date",
        parameters={"start": start.isoformat(), "end": end.isoformat()}, settings=settings or {},
    )
    return [_as_date(row[0]) for row in result.result_rows]


def chunks(sessions: list[date], size: int = CHUNK_SESSIONS) -> list[tuple[date, date]]:
    """Consecutive ``(first, last)`` sessions of at most ``size`` sessions each."""
    return [(sessions[i], sessions[min(i + size, len(sessions)) - 1]) for i in range(0, len(sessions), size)]


def _day(value: Any) -> date:
    return _as_date(value.isoformat() if hasattr(value, "isoformat") else str(value))


def count_sessions(
    prepared: Prepared, sessions: list[date], *, client: Any, sector: bool = False,
    settings: dict[str, Any] | None = None, chunk_sessions: int = CHUNK_SESSIONS,
) -> dict[date, dict[str, Any] | None]:
    """Each session's counts, or ``None`` for a session with no screener rows."""
    n = len(prepared.lines)
    found: dict[date, dict[str, Any]] = {}
    for first, last in chunks(sessions, chunk_sessions):
        sql, values = counts_sql(prepared, first, last, sector=sector)
        result = client.query(sql, parameters=values, settings=settings or {})
        for raw in result.result_rows:
            row = dict(zip(result.column_names, raw, strict=True))
            day = _day(row["date"])
            entry = found.setdefault(day, {"scanned": 0, "left": [0] * n, "alone": [0] * n, "unknown": [0] * n,
                                           "sectors": {}})
            entry["scanned"] += int(row["scanned"])
            for i in range(n):
                entry["left"][i] += int(row[f"left_{i}"])
                entry["alone"][i] += int(row[f"alone_{i}"])
                entry["unknown"][i] += int(row[f"unknown_{i}"])
            if sector:
                matched = int(row[f"left_{n - 1}"]) if n else int(row["scanned"])
                entry["sectors"][row["sector_key"]] = {"matched": matched, "members": matched}
        if sector and prepared.limit is not None:
            for entry in (found[d] for d in found if first <= d <= last):
                for counts in entry["sectors"].values():
                    counts["members"] = 0
            sql, values = sector_members_sql(prepared, first, last)
            result = client.query(sql, parameters=values, settings=settings or {})
            for raw in result.result_rows:
                row = dict(zip(result.column_names, raw, strict=True))
                entry = found.get(_day(row["date"]))
                if entry is not None:
                    entry["sectors"].setdefault(row["sector_key"], {"matched": 0, "members": 0})["members"] = \
                        int(row["members"])
    out: dict[date, dict[str, Any] | None] = {}
    for day in sessions:
        entry = found.get(day)
        if entry is None:
            out[day] = None
            continue
        matched = entry["left"][-1] if n else entry["scanned"]
        members = matched if prepared.limit is None else min(matched, prepared.limit)
        out[day] = {
            "scanned": entry["scanned"], "matched": matched, "members": members, "cut": matched - members,
            "lines": [{"left": entry["left"][i], "alone": entry["alone"][i], "unknown": entry["unknown"][i]}
                      for i in range(n)],
            "sectors": entry["sectors"] if sector else {},
        }
    return out


# --- summary and buckets (ADR 0053) ----------------------------------------------------------------

def bucket_start(day: date, bucket: str) -> date:
    """The calendar start of ``day``'s bucket."""
    if bucket == "session":
        return day
    if bucket == "week":
        return day - timedelta(days=day.weekday())
    if bucket == "month":
        return day.replace(day=1)
    if bucket == "quarter":
        return day.replace(month=3 * ((day.month - 1) // 3) + 1, day=1)
    if bucket == "year":
        return day.replace(month=1, day=1)
    raise ValueError(f"bucket must be one of {BUCKETS}, got {bucket!r}")


def stats(values: list[int | None]) -> dict[str, float | int | None]:
    """Mean, least and most of the known values; each ``None`` when none is known."""
    known = [v for v in values if v is not None]
    if not known:
        return {"mean": None, "least": None, "most": None}
    return {"mean": round(sum(known) / len(known), 2), "least": min(known), "most": max(known)}


def _columns(stat_rows: list[dict[str, Any]]) -> dict[str, list[Any]]:
    return {key: [s[key] for s in stat_rows] for key in ("mean", "least", "most")}


def _sector_names(by_day: dict[date, dict[str, Any] | None]) -> list[str | None]:
    names = {name for counts in by_day.values() if counts for name in counts["sectors"]}
    return sorted(names, key=lambda s: (s is None, s or ""))


def _sector_value(counts: dict[str, Any] | None, sector: str | None, key: str) -> int | None:
    if counts is None:
        return None
    return counts["sectors"].get(sector, {}).get(key, 0)


def summarize(prepared: Prepared, by_day: dict[date, dict[str, Any] | None], *, sector: bool) -> dict[str, Any]:
    """Per count, its mean, least and most over the counted sessions; ``cut_sessions``; sessions not counted."""
    counted = [c for c in by_day.values() if c is not None]
    out: dict[str, Any] = {
        "sessions": len(by_day),
        "counted": len(counted),
        "not_counted": len(by_day) - len(counted),
        "not_counted_sessions": [d.isoformat() for d, c in by_day.items() if c is None],
        "query": {key: stats([c[key] for c in counted]) for key in QUERY_COUNTS},
        "cut_sessions": sum(1 for c in counted if c["cut"] > 0),
        "lines": [
            {**line, **{key: stats([c["lines"][i][key] for c in counted]) for key in LINE_COUNTS}}
            for i, line in enumerate(prepared.described)
        ],
    }
    if sector:
        out["sectors"] = [
            {"sector": name, **{key: stats([_sector_value(c, name, key) for c in counted]) for key in SECTOR_COUNTS}}
            for name in _sector_names(by_day)
        ]
    return out


def series(prepared: Prepared, by_day: dict[date, dict[str, Any] | None], bucket: str, *, sector: bool) -> dict[str, Any]:
    """The counts in ``bucket``: per point, its sessions and each count's mean, least and most."""
    groups: dict[date, list[date]] = {}
    for day in by_day:
        groups.setdefault(bucket_start(day, bucket), []).append(day)
    points = list(groups.values())

    def column(value) -> dict[str, list[Any]]:
        return _columns([stats([value(by_day[d]) if by_day[d] is not None else None for d in days]) for days in points])

    out: dict[str, Any] = {
        "bucket": bucket,
        "start": [days[0].isoformat() for days in points],
        "end": [days[-1].isoformat() for days in points],
        "sessions": [len(days) for days in points],
        "counted": [sum(1 for d in days if by_day[d] is not None) for days in points],
        "query": {key: column(lambda c, key=key: c[key]) for key in QUERY_COUNTS},
        "lines": [
            {**line, **{key: column(lambda c, i=i, key=key: c["lines"][i][key]) for key in LINE_COUNTS}}
            for i, line in enumerate(prepared.described)
        ],
    }
    if sector:
        out["sectors"] = [
            {"sector": name, **{key: column(lambda c, name=name, key=key: _sector_value(c, name, key))
                                for key in SECTOR_COUNTS}}
            for name in _sector_names(by_day)
        ]
    return out


def condition_counts(
    query: Mapping[str, Any], *, start: Any, end: Any, client: Any, params: dict[str, Any] | None = None,
    bucket: str | None = None, base: Mapping[str, Any] | None = None, group_by: str | None = None,
    defs: Mapping[str, Any] | None = None, settings: dict[str, Any] | None = None,
    chunk_sessions: int = CHUNK_SESSIONS,
) -> dict[str, Any]:
    """The counts of ``query`` (and ``base``) on every session of ``[start, end]`` (ADR 0114).

    ``params`` are the parameter values a ``param`` reference reads, and ``defs`` the definitions a
    ``def`` reference reads (a strategy's ``params`` values and ``defs``), for both queries.

    Raises :class:`UniverseQueryError` with diagnostics before reading ClickHouse when a query,
    the range, the bucket or ``group_by`` is not valid. ``settings`` go with every statement.
    """
    params = dict(params or {})
    problems = []
    try:
        first, last = _as_date(start), _as_date(end)
    except (TypeError, ValueError):
        raise UniverseQueryError([{"code": "invalid_range", "path": "start", "message":
                                   "start and end must be dates (YYYY-MM-DD)"}]) from None
    if last < first:
        problems.append({"code": "invalid_range", "path": "end", "message": "end must be on or after start"})
    if bucket is not None and bucket not in BUCKETS:
        problems.append({"code": "invalid_bucket", "path": "bucket", "message": f"bucket must be one of {', '.join(BUCKETS)}"})
    if group_by is not None and group_by not in GROUP_BY:
        problems.append({"code": "invalid_group_by", "path": "groupBy", "message": "groupBy must be sector"})
    if problems:
        raise UniverseQueryError(problems)
    prepared = Prepared(query, params, defs=defs)
    compared = Prepared(base, params, path="base", defs=defs) if base is not None else None
    sector = group_by == "sector"
    # Lower both before reading ClickHouse, so a query that can't be lowered is refused up front.
    counts_sql(prepared, first, last, sector=sector)
    if compared is not None:
        counts_sql(compared, first, last, sector=sector)

    sessions = calendar_sessions(first, last, client=client, settings=settings)
    chosen = bucket or pick_bucket(len(sessions))

    def answer(p: Prepared) -> dict[str, Any]:
        by_day = count_sessions(p, sessions, client=client, sector=sector, settings=settings,
                                chunk_sessions=chunk_sessions)
        return {"limit": p.limit, "summary": summarize(p, by_day, sector=sector),
                "series": series(p, by_day, chosen, sector=sector)}

    out: dict[str, Any] = {"start": first.isoformat(), "end": last.isoformat(), "bucket": chosen,
                           "group_by": group_by, **answer(prepared)}
    if compared is not None:
        out["base"] = answer(compared)
    return out


__all__ = [
    "CHUNK_SESSIONS", "Prepared", "bucket_start", "calendar_sessions", "chunks", "condition_counts", "count_sessions",
    "counts_sql", "sector_members_sql", "series", "stats", "summarize",
]
