"""One reader of a version 3 run's results for Studio and SigmaRail MCP (ADR 0061 rule 4).

``get_run_facts`` answers ``runFacts(run, view, from, to, tickers, cursor)``: one view of
the run for at most :data:`RUN_FACTS_PAGE` sessions. ``view`` is ``overview``, a slot name,
``series`` or ``trade``. Both clients call the same GraphQL query, so they show the same numbers.

The source is the run's session record (``v3_sessions``). ADR 0064 defers the run-fact
tables (0061 rules 2, 3 and 5), so the first call for a run decodes its whole record; the
calls after it read only the sessions they return, from the copy :mod:`.session_record` keeps
(#1594). Long ranges are paged with ``cursor``; there are no calendar buckets.

Row values from the capture (ADR 0014) are not joined: that join is part of 0061 rule 2,
which 0064 defers, and a run's capture is kept only in its LEAN project's run package. Each
rule trace's read map carries the state values the rule read (0061 rule 1) and, since #805,
the row fields its conditions name, as ``row.<field>``.

The ``series`` view is the exception to paging (ADR 0147 rule 2): the whole run's equity, total
return lines, drawdowns and exposure in one read, worked out from what the report reads.

The ``trade`` view explains one trade (ADR 0147 rules 12 and 13): its rows are the steps from
the screen to the rule that closed it, joined by :mod:`sigmarail.features.run_trade`.

``get_paper_run_facts`` serves the same views of a paper deployment (#883) from its monitor
folder's session files (ADR 0099 rule 6), with the same row builders and no ClickHouse. Its
``series`` and ``trade`` views come from the record of each session's close (ADR 0161), which the
caller reads.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from collections import OrderedDict, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

from sigmarail_lab.v3.limits import RUN_FACTS_PAGE, SESSION_RECORD_MAX_JSON_BYTES

from .artifact_redaction import safe_artifact_output
from .backtest_report import account_exposure, total_return_index, v3_run_daily
from .run_trade import explain_trade, no_trade, strategy_copy
from .session_record import SessionRecord, read_session_record

#: The slot views, in pipeline order (five fixed slots).
SLOT_VIEWS = ("universe", "alpha", "portfolio", "risk", "execution")
#: The views read a page of sessions at a time.
PAGED_VIEWS = ("overview", *SLOT_VIEWS)
VIEWS = (*PAGED_VIEWS, "series", "trade")
#: Most sessions the series view sends. A longer run's lines are shortened to it (ADR 0147 rule 3).
SERIES_MAX_SESSIONS = 1000
#: Why the series view has no lines, no benchmark line, or no value for a session (#1554).
NO_SESSION_RECORD = "This run has no session record, so its lines can't be drawn. Its report is still available."
NO_ACCOUNT_VALUES = (
    "This run's record holds no account values, so its lines can't be drawn. Its report is still available.")
SHORTENED = (
    "This run has {sessions:,} sessions, and {drawn:,} of them are drawn. They include the first and last sessions, "
    "and every line's highs, lows and deepest drawdown.")
RISK_SWITCH_NOT_RECORDED = (
    "This run recorded no risk switch, so whether one was on is unknown for every session. The strategy may not "
    "have one.")
RISK_SWITCH_UNKNOWN = "The run recorded no risk switch for this session, so whether it was on is unknown."
PAPER_HAS_NO_LINES = "A paper deployment's record doesn't hold the account after each close, so it has no lines."
BENCHMARK_NOT_SAVED = "The benchmark's prices weren't saved with this run, so it has no benchmark line."
BENCHMARK_NOT_USABLE = (
    "The benchmark prices saved with this run are incomplete or can't be used, so it has no benchmark line.")
ACCOUNT_UNKNOWN = "The run recorded no account value for this session."
BENCHMARK_UNKNOWN = (
    "The benchmark line has no value for this session, because no price was saved for it or it is outside the "
    "period the run recorded accounts for.")
EXPOSURE_UNKNOWN = (
    "The share of equity invested is unknown for this session, because the run recorded no cash or no equity "
    "above $0.")
TICKERS_REFUSED = (
    "Tickers can't be used with the overview or series view, because both describe the run as a whole. "
    "Leave tickers out, or choose the universe, alpha, portfolio, risk or execution view.")
#: What the trade view needs, and why it has no answer (#1558).
TRADE_NEEDS_ONE = (
    "The trade view explains one trade at a time. Pass one ticker, and the session of the trade's first fill as the "
    "entry session.")
ENTRY_SESSION_REFUSED = (
    "An entry session can be used only with the trade view, because it picks out one trade. Leave it out, or choose "
    "the trade view and pass one ticker.")
NO_TRADE_RECORD = "This run has no session record, so its trades can't be explained. Its report is still available."
PAPER_HAS_NO_TRADES = (
    "A paper deployment's record doesn't hold fills or how a position closed, so its trades can't be explained. "
    "Read the deployment's sessions to see what each one decided.")
#: What only a paper deployment's record of closes leaves unknown, and its missing trade (ADR 0161).
NET_CASH_ADDED_UNKNOWN = (
    "The return is unknown from the first session whose cash added or taken out isn't recorded.")
STARTING_CASH_UNKNOWN = "The return is unknown, because the deployment's starting cash isn't recorded."
PAPER_BENCHMARK_UNKNOWN = (
    "The benchmark line is unknown from the first session whose benchmark price or dividend isn't recorded.")
PAPER_RISK_SWITCH = (
    "The record of a paper deployment's closes doesn't hold the risk switch. Read the deployment's sessions to see "
    "whether it was on.")
PAPER_TRADE_OPEN = "The trade is still open."
PAPER_NO_TRADE = (
    "This paper deployment opened no trade in {ticker} on {day}. Pass the session of the trade's first fill as the "
    "entry session.")
#: Most tickers one call may filter on.
MAX_TICKERS = 200

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,15}$")


def _is_date(value: str) -> bool:
    if not _DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _invalid(message: str) -> dict[str, Any]:
    return {"error": message, "code": "invalid_argument"}


def _tickers(values: Iterable[Any] | None) -> list[str] | None:
    """The tickers to keep, or None for every ticker; an empty list is no filter, as Studio sends it."""
    out = sorted({str(v).strip().upper() for v in values or [] if str(v).strip()})
    return out or None


def _by_session(items: Any, key: str = "session") -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items or []:
        if isinstance(item, dict) and item.get(key):
            out[str(item[key])].append(item)
    return out


def _skipped(record: Mapping[str, Any] | None, decision: Mapping[str, Any] | None) -> str | None:
    """Why a session decided nothing, from the runtime's record or LEAN's decision record.

    A string means the session was skipped and is its recorded reason; ``""`` means it was
    skipped with no reason recorded (#574). ``None`` means it was not skipped.
    """
    if record and isinstance(record.get("skipped"), str):
        return record["skipped"]
    if decision and decision.get("skipped") is True:
        reason = decision.get("reason")
        return str(reason) if reason else ""
    return None


def _matched(traces: Any) -> int:
    return sum(1 for t in traces or [] if any(r.get("status") == "matched" for r in t.get("rules") or []))


def _account(session: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The account after the session closed, as LEAN valued it."""
    if not session:
        return None
    equity, cash = session.get("equity"), session.get("cash")
    return {"cash": cash, "equity": equity, "exposure": account_exposure(equity, cash),
            "total_fees": session.get("total_fees"), "positions": len(session.get("positions") or {})}


def _overview_row(day: str, record: Mapping[str, Any] | None, decision: Mapping[str, Any] | None,
                  session: Mapping[str, Any] | None, orders: list[dict[str, Any]],
                  actions: list[dict[str, Any]], benchmark: dict[str, Any] | None) -> dict[str, Any]:
    record = record or {}
    state = record.get("state") or {}
    allocation = record.get("allocation") or {}
    universe = record.get("universe") or []
    return {
        "session": day,
        "data_through": record.get("data_through") or (decision or {}).get("data_through"),
        "skipped": _skipped(record, decision),
        "regime": record.get("regime"),
        "decision": {k: state.get(k) for k in ("cash", "equity", "peak_equity", "drawdown", "paused_until")}
        if state else None,
        "account": _account(session),
        "allocation_limits": allocation.get("limits"),
        "counts": {
            "universe_rows": len(universe),
            "universe_members": sum(1 for t in universe if t.get("included")),
            "alpha_traced": len(record.get("alpha") or []),
            "alpha_matched": _matched(record.get("alpha")),
            "portfolio_traced": len(record.get("portfolio") or []),
            "allocation_decisions": len(allocation.get("decisions") or []),
            "risk_traced": len(record.get("risk") or []),
            "risk_matched": _matched(record.get("risk")),
            "execution_traced": len(record.get("execution") or []),
            "orders_submitted": len(orders),
            "unsized": len(record.get("unsized") or []),
            "side_changed": len(record.get("side_changed") or []),
            "stops": sum(1 for s in record.get("stops") or [] if s.get("stop") is not None),
        },
        "corporate_actions": actions,
        "benchmark": benchmark,
    }


def _slot_row(view: str, day: str, record: Mapping[str, Any] | None, decision: Mapping[str, Any] | None,
              session: Mapping[str, Any] | None, orders: list[dict[str, Any]], keep) -> dict[str, Any]:
    record = record or {}
    row: dict[str, Any] = {
        "session": day,
        "data_through": record.get("data_through") or (decision or {}).get("data_through"),
        "skipped": _skipped(record, decision),
        "traces": [t for t in record.get(view) or [] if keep(t.get("symbol"))],
    }
    if view == "portfolio":
        allocation = record.get("allocation") or {}
        row["allocation"] = {
            "limits": allocation.get("limits"),
            "decisions": [d for d in allocation.get("decisions") or [] if keep(d.get("symbol"))],
            "targets": {s: w for s, w in (allocation.get("targets") or {}).items() if keep(s)},
        } if allocation else None
        no_price = record.get("no_price") or {}
        row["no_price"] = {k: [s for s in v if keep(s)] for k, v in no_price.items()} if no_price else None
    elif view == "risk":
        row["stops"] = [s for s in record.get("stops") or [] if keep(s.get("symbol"))]
        # Where each held position stood after the session closed, to read against its stop.
        row["positions"] = {t: p for t, p in ((session or {}).get("positions") or {}).items() if keep(t)}
    elif view == "execution":
        row["intents"] = [i for i in record.get("orders") or [] if keep(i.get("symbol"))]
        row["unsized"] = [u for u in record.get("unsized") or [] if keep(u.get("symbol"))]
        row["side_changed"] = [u for u in record.get("side_changed") or [] if keep(u.get("symbol"))]
        row["orders"] = [o for o in orders if keep(o.get("symbol"))]
    return row


def _arguments(view: str, from_session: str | None, to_session: str | None, cursor: str | None,
               tickers: Iterable[str] | None, entry_session: str | None = None,
               ) -> tuple[dict[str, Any] | None, str, list[str] | None]:
    """The checked view and tickers, or the error the caller reads (refused before any read)."""
    view = (view or "").strip()
    if view not in VIEWS:
        return _invalid(f"view must be one of {', '.join(VIEWS)}"), view, None
    for name, value in (("from", from_session), ("to", to_session), ("cursor", cursor),
                        ("entrySession", entry_session)):
        if value is not None and not _is_date(str(value)):
            return _invalid(f"{name} must be a session date, YYYY-MM-DD"), view, None
    if from_session and to_session and from_session > to_session:
        return _invalid("from is after to"), view, None
    wanted = _tickers(tickers)
    if wanted is not None:
        if view in ("overview", "series"):
            return _invalid(TICKERS_REFUSED), view, None
        if len(wanted) > MAX_TICKERS or not all(_TICKER.match(t) for t in wanted):
            return _invalid(f"tickers must be 1 to {MAX_TICKERS} ticker symbols"), view, None
    if view == "trade" and (entry_session is None or wanted is None or len(wanted) != 1):
        return _invalid(TRADE_NEEDS_ONE), view, None
    if view != "trade" and entry_session is not None:
        return _invalid(ENTRY_SESSION_REFUSED), view, None
    return None, view, wanted


def _page(days: list[str], from_session: str | None, to_session: str | None,
          cursor: str | None) -> tuple[list[str], list[str]]:
    """The sessions this call returns, and the rest of the range after them."""
    start = max(d for d in (from_session, cursor) if d) if (from_session or cursor) else None
    chosen = [d for d in days if (not start or d >= start) and (not to_session or d <= to_session)]
    return chosen[:RUN_FACTS_PAGE], chosen[RUN_FACTS_PAGE:]


def _keep(wanted: list[str] | None):
    return (lambda symbol: True) if wanted is None else (lambda symbol, w=frozenset(wanted): symbol in w)


def _envelope(run_id: str | None, view: str, source: str, days: list[str], page: list[str], rest: list[str],
              wanted: list[str] | None, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "view": view,
        "source": source,
        "sessions_total": len(days),
        "first_session": days[0] if days else None,
        "last_session": days[-1] if days else None,
        "from": page[0] if page else None,
        "to": page[-1] if page else None,
        "next_cursor": rest[0] if rest else None,
        "page_limit": RUN_FACTS_PAGE,
        "tickers": wanted,
        "rows": rows,
    }


def get_run_facts(
    client: Any,
    run_id: str,
    view: str,
    from_session: str | None = None,
    to_session: str | None = None,
    tickers: Iterable[str] | None = None,
    cursor: str | None = None,
    evidence: Mapping[str, Any] | None = None,
    entry_session: str | None = None,
    strategy: Any = None,
) -> dict[str, Any]:
    """One view of a version 3 run over ``[from_session, to_session]``, from ``cursor`` on.

    ``tickers`` limits a slot view's rows to those symbols. ``evidence`` is the run's
    evidence status (ADR 0036), which the caller reads from the run's control record; the
    ``overview`` view returns it. The ``series`` view always returns the whole run, whatever
    range is given; so does ``trade``, for the one trade ``entry_session`` and the one ticker
    in ``tickers`` name. ``strategy`` is the copy of the strategy stored with the run, which
    names its rules; never pass the strategy as it is saved today.
    """
    run_id = (run_id or "").strip()
    if not run_id:
        return _invalid("run is required")
    error, view, wanted = _arguments(view, from_session, to_session, cursor, tickers, entry_session)
    if error is not None:
        return error
    # Argument errors above are the caller's to read; what the record holds is sanitized.
    if view == "series":
        return _read_series(client, run_id)
    if view == "trade":
        ticker, entry_session = wanted[0], str(entry_session).strip()
        # The refusal is ours, so it is given outside the wrapper that hides a failed read's message.
        return _read_trade(client, run_id, ticker, entry_session, strategy) or {
            "error": no_trade(ticker, entry_session), "code": "not_found"}
    return _read(client, run_id, view, from_session, to_session, wanted, cursor, evidence)


@safe_artifact_output
def _read(client: Any, run_id: str, view: str, from_session: str | None, to_session: str | None,
          wanted: list[str] | None, cursor: str | None, evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    return read_session_record(client, run_id, lambda record: _view(
        record, run_id, view, from_session, to_session, wanted, cursor, evidence))


def _view(record: SessionRecord | None, run_id: str, view: str, from_session: str | None, to_session: str | None,
          wanted: list[str] | None, cursor: str | None, evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    if record is None:
        return {"error": f"no version 3 session record for run {run_id}", "code": "not_found"}

    days = record.days()
    page, rest = _page(days, from_session, to_session, cursor)
    v3_sessions = record.part(("slot_records", "decisions", "sessions", "orders"), page)

    records = _by_session(v3_sessions.get("slot_records"))
    decisions = _by_session(v3_sessions.get("decisions"))
    sessions = _by_session(v3_sessions.get("sessions"))
    orders = _by_session(v3_sessions.get("orders"), "submitted_for")
    actions = _by_session(v3_sessions.get("corporate_actions"))
    benchmark = v3_sessions.get("benchmark") if isinstance(v3_sessions.get("benchmark"), dict) else {}
    closes = _by_session(benchmark.get("closes"))
    benchmark_actions = _by_session(benchmark.get("corporate_actions"))

    def benchmark_on(day: str) -> dict[str, Any] | None:
        close = (closes.get(day) or [None])[-1]
        if close is None and not benchmark_actions.get(day):
            return None
        return {"close": close, "corporate_actions": benchmark_actions.get(day, [])}
    keep = _keep(wanted)

    def last(index: dict[str, list[dict[str, Any]]], day: str) -> dict[str, Any] | None:
        items = index.get(day)
        return items[-1] if items else None

    if view == "overview":
        rows = [_overview_row(d, last(records, d), last(decisions, d), last(sessions, d), orders.get(d, []),
                              actions.get(d, []), benchmark_on(d)) for d in page]
    else:
        rows = [_slot_row(view, d, last(records, d), last(decisions, d), last(sessions, d), orders.get(d, []), keep)
                for d in page]

    result = _envelope(run_id, view, "v3_sessions", days, page, rest, wanted, rows)
    if view == "overview":
        result["evidence"] = dict(evidence) if evidence is not None else None
        result["run_spec"] = v3_sessions.get("run_spec")
        result["run_package"] = v3_sessions.get("run_package")
        if v3_sessions.get("capture_index_sha256") is not None:
            # ADR 0159: only a finished run has one; two runs with the same hash read the same rows.
            result["capture_index_sha256"] = v3_sessions["capture_index_sha256"]
        result["orders_total"] = record.count("orders")
        if benchmark:
            result["benchmark"] = {k: v for k, v in benchmark.items() if k not in ("closes", "corporate_actions")}
        if v3_sessions.get("universe_classification") is not None:
            result["universe_classification"] = v3_sessions["universe_classification"]
    if v3_sessions.get("failure"):
        result["failure"] = v3_sessions["failure"]
    return result


# -- the whole run's lines (ADR 0147 rules 2, 4 and 7) -----------------------------------------


def _series_envelope(run_id: str | None, source: str, days: list[str] | None, rows: list[dict[str, Any]],
                     reason: str | None) -> dict[str, Any]:
    """The series view's answer. It isn't paged, and ``days`` is None when no record names them."""
    page = days if days and rows else []
    return _envelope(run_id, "series", source, days or [], page, [], None, rows) | {
        "sessions_total": None if days is None else len(days), "sessions_drawn": len(rows), "page_limit": None,
        "reason": reason, "shortened": None, "starting_equity": None, "benchmark": None, "regime": None}


def _finite(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def _line(equity: list[float | None], base: Any, added: Iterable[Any] | None = None) -> list[float | None]:
    """Total return as a line that is 100 at ``base``; unknown throughout without a base above 0.

    ``added`` is the net cash put in during each session (ADR 0161 rule 4), none by default. A
    session returns ``(equity - added) / previous equity - 1``: cash put in moves the base, so it is
    never read as a gain. An unknown amount makes the line unknown from that session on.
    """
    base = _finite(base)
    line, waiting = [], 0.0  # cash put in since the last session whose equity is known
    for value, cash in zip(equity, [0.0] * len(equity) if added is None else added):
        if base is not None and (base <= 0 or _finite(cash) is None):
            base = None
        if base is None or value is None:
            line.append(None)
            waiting += cash if base is not None else 0.0
            continue
        waiting += cash
        line.append((value - waiting) / base * 100)
        if waiting:
            # With nothing left before the cash came in, no later return can be chained to it.
            base = base * value / (value - waiting) if value > waiting else None
            waiting = 0.0
    return line


def _drawdowns(line: list[float | None]) -> list[float | None]:
    """Each point's fall from the line's high so far, as a positive share of it. The line starts at
    100, so the high does too: a strategy's first close can already be below it."""
    high, out = 100.0, []
    for value in line:
        if value is not None:
            high = max(high, value)
        out.append(None if value is None else 1 - value / high)
    return out


#: The series view's lines, and each line of returns with its drawdown.
_LINES = ("equity", "benchmark_line", "strategy_drawdown", "benchmark_drawdown", "exposure")
_DRAWDOWNS = (("strategy_line", "strategy_drawdown"), ("benchmark_line", "benchmark_drawdown"))


def _shorten(rows: list[dict[str, Any]], most: int) -> list[dict[str, Any]]:
    """At most ``most`` of the rows, each as it was (ADR 0147 rule 3).

    Always kept: the first and last sessions, and the peak and trough of each line's deepest
    drawdown. The sessions between are cut into equal stretches, and each stretch keeps the highest
    and lowest session of every line, the earliest when several tie, skipping unknown values. The
    number of stretches is searched for by halving, so a run always gives the same sessions.
    """
    if len(rows) <= most:
        return rows
    always = {0, len(rows) - 1}
    for line, drawdown in _DRAWDOWNS:
        known = [i for i, row in enumerate(rows) if row[drawdown] is not None]
        if known:
            trough = max(known, key=lambda i: rows[i][drawdown])
            always |= {trough, max((i for i in known if i <= trough), key=lambda i: (rows[i][line], i))}
    # A line with no value anywhere has a reason of its own and no shape to keep.
    lines = [[row[name] for row in rows] for name in _LINES]
    lines = [values for values in lines if any(value is not None for value in values)]

    def pick(stretches: int) -> set[int]:
        kept, between = set(always), len(rows) - 2
        for n in range(stretches):
            stretch = range(1 + n * between // stretches, 1 + (n + 1) * between // stretches)
            for values in lines:
                known = [i for i in stretch if values[i] is not None]
                if known:
                    kept |= {max(known, key=values.__getitem__), min(known, key=values.__getitem__)}
        return kept

    # A stretch keeps at most two sessions a line, so this many always fit; then try for more.
    fits = (most - len(always)) // (2 * len(lines))
    kept, too_many = pick(fits), most
    while too_many - fits > 1:
        middle = (fits + too_many) // 2
        tried = pick(middle)
        if len(tried) <= most:
            fits, kept = middle, tried
        else:
            too_many = middle
    return [rows[i] for i in sorted(kept)]


def _series_rows(days: list[str], equity: list[float | None], cash: list[float | None],
                 strategy: list[float | None], benchmark: list[float | None], regimes: Mapping[str, bool],
                 line_unknown: str | None = None, benchmark_unknown: str = BENCHMARK_UNKNOWN,
                 ) -> list[dict[str, Any]]:
    """The series view's rows, for a backtest and a paper deployment alike. The two texts say why a
    session with an account has no strategy line, and why one has no benchmark line."""
    rows = []
    has_benchmark = any(value is not None for value in benchmark)
    for day, value, held, line, fall, other, other_fall in zip(
            days, equity, cash, strategy, _drawdowns(strategy), benchmark, _drawdowns(benchmark)):
        exposure = account_exposure(value, held)
        unknown = {} if value is not None else dict.fromkeys(
            ("equity", "strategy_line", "strategy_drawdown"), ACCOUNT_UNKNOWN)
        if value is not None and line is None and line_unknown:
            unknown |= dict.fromkeys(("strategy_line", "strategy_drawdown"), line_unknown)
        if has_benchmark and other is None:
            unknown |= dict.fromkeys(("benchmark_line", "benchmark_drawdown"), benchmark_unknown)
        if exposure is None:
            unknown["exposure"] = EXPOSURE_UNKNOWN
        if regimes and day not in regimes:
            unknown["regime_on"] = RISK_SWITCH_UNKNOWN
        rows.append({"session": day, "equity": value, "strategy_line": line, "benchmark_line": other,
                     "strategy_drawdown": fall, "benchmark_drawdown": other_fall, "exposure": exposure,
                     "regime_on": regimes.get(day), "unknown": unknown})
    return rows


def _series_answer(run_id: str | None, source: str, days: list[str], rows: list[dict[str, Any]],
                   start: float | None, benchmark: dict[str, Any], regime: str | None) -> dict[str, Any]:
    """The series view's answer with every session worked out, shortened when there are too many."""
    drawn = _shorten(rows, SERIES_MAX_SESSIONS)
    result = _series_envelope(run_id, source, days, drawn, None)
    if len(drawn) < len(rows):
        result["shortened"] = SHORTENED.format(sessions=len(rows), drawn=len(drawn))
    return result | {"starting_equity": start, "benchmark": benchmark, "regime": {"reason": regime}}


@safe_artifact_output
def _read_series(client: Any, run_id: str) -> dict[str, Any]:
    """Every session's equity, total return lines, drawdowns, exposure and recorded regime, or the
    sessions :func:`_shorten` keeps of a long run. Every value is worked out over the whole run first.

    The strategy's line is 100 at the starting equity, so it ends at the reported total return;
    the benchmark's is 100 at the first session's close, as the report measures it.
    """
    daily = v3_run_daily(client, run_id)
    record, captured = daily["record"], daily["benchmark"]
    accounts = {account["session"]: account for account in daily["accounts"]}
    if record is None:
        return _series_envelope(run_id, "v3_sessions", None, [], NO_SESSION_RECORD)
    days = record["sessions"]
    failure = {"failure": record["failure"]} if record["failure"] else {}
    equity = [_finite(accounts.get(day, {}).get("equity")) for day in days]
    if all(value is None for value in equity):
        return _series_envelope(run_id, "v3_sessions", days, [], NO_ACCOUNT_VALUES) | failure

    start = _finite(record["starting_equity"])
    start = start if start and start > 0 else None
    cash = [_finite(accounts.get(day, {}).get("cash")) for day in days]
    strategy = _line(equity, start)

    index = {point["date"]: point["value"] * 100 for point in captured["index"]} if captured else {}
    benchmark = [index.get(day) for day in days]

    regimes = record["regimes"]
    rows = _series_rows(days, equity, cash, strategy, benchmark, regimes)
    result = _series_answer(run_id, "v3_sessions", days, rows, start, {
        "ticker": captured["ticker"] if captured else None,
        "reason": BENCHMARK_NOT_SAVED if captured is None else None if index else BENCHMARK_NOT_USABLE},
        None if regimes else RISK_SWITCH_NOT_RECORDED)
    return result | failure


# -- one trade (ADR 0147 rules 12 and 13) ------------------------------------------------------


def _trade_envelope(run_id: str | None, source: str, days: list[str] | None, wanted: list[str] | None,
                    reason: str | None, answer: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The trade view's answer: ``rows`` are the trade's steps, in order. It isn't paged."""
    trade, rows = (answer["trade"], answer["rows"]) if answer else (None, [])
    page = [d for d in days or [] if trade and trade["entry_session"] <= d <= (trade["exit_session"] or d)]
    return _envelope(run_id, "trade", source, days or [], page, [], wanted, rows) | {
        "sessions_total": None if days is None else len(days), "page_limit": None, "reason": reason, "trade": trade}


@safe_artifact_output
def _read_trade(client: Any, run_id: str, ticker: str, entry_session: str, strategy: Any) -> dict[str, Any] | None:
    def explain(record: SessionRecord | None) -> dict[str, Any] | None:
        if record is None:
            return _trade_envelope(run_id, "v3_sessions", None, [ticker], NO_TRADE_RECORD)
        answer = explain_trade(record, ticker, entry_session, strategy_copy(strategy))
        if answer is None:
            return None
        result = _trade_envelope(run_id, "v3_sessions", record.days(), [ticker], None, answer)
        if failure := record.part(()).get("failure"):
            result["failure"] = failure
        return result

    return read_session_record(client, run_id, explain)


# -- a paper deployment's sessions (ADR 0099 rule 6, ADR 0100) ---------------------------------

#: The writer's names (``sigmarail_lab.v3.lean_algorithm``: ``PAPER_SESSIONS_DIR``,
#: ``PAPER_SESSIONS_INDEX``, ``_write_paper_session``), repeated here because that module
#: imports LEAN. The monitor folder holds a byte-for-byte copy of both.
PAPER_SESSIONS_DIR = "sessions"
PAPER_SESSIONS_INDEX = "index.json"
PAPER_SESSION_KIND = "sigmarail.v3.paper_session"

_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")

#: How far back from the index's end to read: the backend monitor's ``TAIL_BYTES``
#: (``packages/backend/apps/sigmarail_bridge/paper_record.py``), about 4 000 index lines. The
#: backend imports this package, so the two are kept equal by hand; change both together.
PAPER_INDEX_TAIL_BYTES = 512 * 1024

#: The overview's run totals need every session file, but its rows only its page's. Off the page,
#: each file's totals are kept in this process, keyed by the file's path, inode, size and mtime and
#: by its index line's sha256 and the cap, so an unchanged file is not read and hashed again; a
#: changed one misses and is read. Least recently used entries go past the bound.
_PAPER_SUMMARIES_MAX = 8192
_PAPER_SUMMARIES: OrderedDict[tuple, tuple[dict[str, Any] | None, str | None]] = OrderedDict()
_PAPER_SUMMARIES_LOCK = threading.Lock()


def get_paper_run_facts(
    folder: Path | str | None,
    view: str,
    from_session: str | None = None,
    to_session: str | None = None,
    tickers: Iterable[str] | None = None,
    cursor: str | None = None,
    *,
    evidence: Mapping[str, Any] | None = None,
    run_id: str | None = None,
    entry_session: str | None = None,
    closes: Iterable[Mapping[str, Any]] = (),
    starting_cash: Any = None,
    benchmark: str | None = None,
    strategy: Any = None,
) -> dict[str, Any]:
    """``runFacts`` for a paper deployment: the same views, paging and rows as
    :func:`get_run_facts`, read only from the deployment's monitor ``folder``.

    The record is ``sessions/index.json``, one JSON line per decision (``session``, ``file``,
    ``skipped``, ``reason``, ``sha256``), and one ``sessions/<session>.json`` per decision
    (ADR 0099 rule 6). A session file is used only when its bytes match the index's sha256
    and fit the session record cap; any other is left out of ``rows`` and listed, with why,
    in ``unreadable``. ``run_id`` is the caller's name for the run (``paper:<id>``).

    The ``series`` and ``trade`` views read no file, so their ``folder`` may be None. They read
    ``closes``, the record of each session's close in session order (ADR 0161), and what the
    deployment started with: its ``starting_cash``, its ``benchmark`` ticker and the ``strategy``
    copy that names its rules. With no close yet each says that it has none.
    """
    error, view, wanted = _arguments(view, from_session, to_session, cursor, tickers, entry_session)
    if error is not None:
        return error
    if view == "series":
        return _read_paper_series(run_id, list(closes), starting_cash, benchmark)
    if view == "trade":
        ticker, entry_session = wanted[0], str(entry_session).strip()
        return _read_paper_trade(run_id, list(closes), ticker, entry_session, strategy) or {
            "error": no_trade(ticker, entry_session, PAPER_NO_TRADE), "code": "not_found"}
    return _read_paper(Path(folder), run_id, view, from_session, to_session, wanted, cursor, evidence)


@safe_artifact_output
def _read_paper_series(run_id: str | None, closes: list[Mapping[str, Any]], starting_cash: Any,
                       ticker: str | None) -> dict[str, Any]:
    """The series view of a paper deployment's closes, worked out as a backtest's is. A session with
    no close has no row, and the next one's return is measured from the last close before it."""
    if not closes:
        return _series_envelope(run_id, "paper_sessions", None, [], PAPER_HAS_NO_LINES)
    days = [close["session"] for close in closes]
    start = _finite(starting_cash)
    start = start if start and start > 0 else None
    equity = [_finite(close.get("equity")) for close in closes]
    index = _paper_benchmark(closes)
    rows = _series_rows(
        days, equity, [_finite(close.get("cash")) for close in closes],
        _line(equity, start, [close.get("net_cash_added") for close in closes]),
        [index[day] * 100 if day in index else None for day in days], {},
        STARTING_CASH_UNKNOWN if start is None else NET_CASH_ADDED_UNKNOWN, PAPER_BENCHMARK_UNKNOWN)
    return _series_answer(run_id, "paper_sessions", days, rows, start, {
        "ticker": ticker, "reason": None if index else PAPER_BENCHMARK_UNKNOWN}, PAPER_RISK_SWITCH)


def _paper_benchmark(closes: list[Mapping[str, Any]]) -> dict[str, float]:
    """The benchmark's total return by session, up to the first whose close or dividend is unknown:
    a dividend nobody recorded would be missing from every later value."""
    prices, dividends = {}, {}
    for close in closes:
        recorded = close.get("benchmark") if isinstance(close.get("benchmark"), dict) else {}
        price, dividend = _finite(recorded.get("closeunadj")), _finite(recorded.get("dividend"))
        if price is None or price <= 0 or dividend is None:
            break
        prices[close["session"]], dividends[close["session"]] = price, dividend
    return dict(total_return_index(list(prices), prices, dividends, {}))


@safe_artifact_output
def _read_paper_trade(run_id: str | None, closes: list[Mapping[str, Any]], ticker: str, entry_session: str,
                      strategy: Any) -> dict[str, Any] | None:
    """One trade from the fills a paper deployment's closes recorded, explained as a backtest's is.
    The closes hold no decisions, so the steps that need one say it isn't recorded."""
    if not closes:
        return _trade_envelope(run_id, "paper_sessions", None, [ticker], PAPER_HAS_NO_TRADES)
    answer = explain_trade(SessionRecord(_paper_orders(closes, ticker)), ticker, entry_session, strategy_copy(strategy))
    if answer is None:
        return None
    if answer["trade"]["open"]:
        answer["rows"][-1]["text"] = PAPER_TRADE_OPEN  # a deployment has no end of the run
    return _trade_envelope(run_id, "paper_sessions", [close["session"] for close in closes], [ticker], None, answer)


def _paper_orders(closes: list[Mapping[str, Any]], ticker: str) -> dict[str, Any]:
    """The ticker's fills as a session record's orders, one order a fill. Shares held that changed
    without a fill (a split, or a session with no close) are given as a split's are."""
    orders, actions, before = [], [], None
    for close in closes:
        session, fills = close["session"], close.get("fills")
        fills = fills if isinstance(fills, list) else []
        fills = [f for f in fills if isinstance(f, dict) and f.get("ticker") == ticker]
        orders += [{"symbol": ticker, "events": [{"time": session, "fill_quantity": f.get("quantity"),
                                                  "fill_price": f.get("price"), "fee": f.get("fee")}]} for f in fills]
        positions, held = close.get("positions"), None
        if isinstance(positions, dict):
            held = _finite((positions.get(ticker) or {"quantity": 0}).get("quantity"))
        if held is not None and before:
            carried = held - sum(_finite(f.get("quantity")) or 0 for f in fills)
            if carried > 0 and carried != before:
                actions.append({"type": "split", "symbol": ticker, "session": session, "quantity_after": carried})
        before = held
    return {"orders": orders, "corporate_actions": actions}


def _paper_index(path: Path) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Each session's first index line, and the lines that couldn't be used.

    A last line without its newline was cut short by a crash and is left for the writer to
    finish, as the writer itself reads the index. A session's later line never replaces its
    first: the session's first record stands. Only the index's last ``PAPER_INDEX_TAIL_BYTES``
    are read, as the backend monitor reads it; a longer index is said in ``unreadable``.
    """
    lines: dict[str, dict[str, Any]] = {}
    unreadable: list[dict[str, Any]] = []
    if not path.is_file():
        return lines, unreadable  # nothing decided yet
    raw, cut = _index_tail(path)
    if cut:
        unreadable.append({"reason": (
            f"{PAPER_SESSIONS_DIR}/{PAPER_SESSIONS_INDEX} is longer than the {PAPER_INDEX_TAIL_BYTES} bytes read "
            "from its end; sessions listed before them are not served, and line numbers count from the first "
            "line read")})
    for number, text in enumerate(raw.split(b"\n")[:-1], start=1):
        if not text.strip():
            continue
        try:
            line = json.loads(text)
        except ValueError:
            unreadable.append({"line": number, "reason": "index line is not JSON"})
            continue
        if not isinstance(line, dict):
            unreadable.append({"line": number, "reason": "index line is not an object"})
            continue
        if line.get("kind", "decision") != "decision":
            continue
        day = line.get("session", line.get("date"))
        if not isinstance(day, str) or not _is_date(day):
            unreadable.append({"line": number, "reason": "index line names no session date"})
            continue
        if not isinstance(line.get("sha256"), str) or not _SHA256.match(line["sha256"]):
            unreadable.append({"session": day, "line": number, "reason": "index line has no sha256"})
            continue
        lines.setdefault(day, line)
    return lines, unreadable


def _index_tail(path: Path) -> tuple[bytes, bool]:
    """The index's complete lines within its last ``PAPER_INDEX_TAIL_BYTES``, and whether lines
    before them were left unread. A line the read starts inside is not a record and is dropped."""
    with path.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        start = max(0, size - PAPER_INDEX_TAIL_BYTES)
        if not start:
            handle.seek(0)
            return handle.read(PAPER_INDEX_TAIL_BYTES), False
        handle.seek(start - 1)  # the byte before the tail says whether its first line is whole
        raw = handle.read(PAPER_INDEX_TAIL_BYTES + 1)
    newline = raw.find(b"\n")
    return (raw[newline + 1:] if newline >= 0 else b""), True


def _count_of(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _paper_summary(document: Mapping[str, Any]) -> dict[str, Any]:
    """What the overview's run totals need from one checked session document."""
    return {"orders": len(document.get("orders") or []), "run_package": document.get("run_package"),
            "classification": document.get("universe_classification")}


def _paper_entry(directory: Path, day: str, line: Mapping[str, Any], *, document_wanted: bool
                 ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    """The session's document (when wanted), its totals, or why it can't be used. Totals alone
    come from ``_PAPER_SUMMARIES`` when the file is unchanged since it was last checked."""
    path = directory / f"{day}.json"
    try:
        stat = path.stat()
        key = (str(path), stat.st_ino, stat.st_size, stat.st_mtime_ns, line["sha256"], line.get("file"),
               SESSION_RECORD_MAX_JSON_BYTES)
    except OSError:
        key = None  # missing or unreadable: checked again, and named, on every call
    if key is not None and not document_wanted:
        with _PAPER_SUMMARIES_LOCK:
            hit = _PAPER_SUMMARIES.get(key)
            if hit is not None:
                _PAPER_SUMMARIES.move_to_end(key)
        if hit is not None:
            return None, *hit
    document, reason = _paper_session(directory, day, line)
    summary = _paper_summary(document) if document is not None else None
    if key is not None:
        with _PAPER_SUMMARIES_LOCK:
            _PAPER_SUMMARIES[key] = (summary, reason)
            _PAPER_SUMMARIES.move_to_end(key)
            while len(_PAPER_SUMMARIES) > _PAPER_SUMMARIES_MAX:
                _PAPER_SUMMARIES.popitem(last=False)
    return document, summary, reason


def _paper_session(directory: Path, day: str, line: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """The session's document, checked against its index line, or why it can't be used."""
    name = f"{day}.json"
    shown = f"{PAPER_SESSIONS_DIR}/{name}"
    if line.get("file") not in (None, name):
        return None, f"the index names another file for {day}, not {shown}"  # never followed
    path = directory / name
    try:
        if not path.is_file():
            return None, f"{shown} is missing"
        if path.stat().st_size > SESSION_RECORD_MAX_JSON_BYTES:
            return None, f"{shown} is larger than the session record cap ({SESSION_RECORD_MAX_JSON_BYTES} bytes)"
        with path.open("rb") as handle:
            raw = handle.read(SESSION_RECORD_MAX_JSON_BYTES + 1)
    except OSError:
        return None, f"{shown} could not be read"
    if len(raw) > SESSION_RECORD_MAX_JSON_BYTES:
        return None, f"{shown} is larger than the session record cap ({SESSION_RECORD_MAX_JSON_BYTES} bytes)"
    if "sha256:" + hashlib.sha256(raw).hexdigest() != line["sha256"]:
        return None, f"{shown} does not match its sha256 in the index"
    try:
        document = json.loads(raw)
    except ValueError:
        return None, f"{shown} is not JSON"
    if not isinstance(document, dict) or document.get("kind") != PAPER_SESSION_KIND:
        return None, f"{shown} is not a paper session record"
    decision, record = document.get("decision"), document.get("slot_record")
    if not isinstance(decision, dict) or decision.get("session") != day:
        return None, f"{shown} records no decision for {day}"
    if record is not None and (not isinstance(record, dict) or record.get("session", day) != day):
        return None, f"{shown} holds a slot record for another session"
    if not isinstance(document.get("orders") or [], list):
        return None, f"{shown} has malformed orders"
    totals = document.get("universe_classification")
    if totals is not None and not (isinstance(totals, dict)
                                   and all(_count_of(totals.get(k)) for k in ("rows", "not_pit"))):
        return None, f"{shown} has a malformed universe_classification"
    return document, None


@safe_artifact_output
def _read_paper(folder: Path, run_id: str | None, view: str, from_session: str | None, to_session: str | None,
                wanted: list[str] | None, cursor: str | None, evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    if not folder.is_dir():
        return {"error": f"no session record for paper run {run_id or ''}".strip(), "code": "not_found"}
    directory = folder / PAPER_SESSIONS_DIR
    lines, unreadable = _paper_index(directory / PAPER_SESSIONS_INDEX)
    days = sorted(lines)
    page, rest = _page(days, from_session, to_session, cursor)
    on_page = set(page)

    # A slot view reads only its page's files. The overview also needs the rest for the run's
    # order count and classification totals: from ``_PAPER_SUMMARIES`` when a file is unchanged
    # since this process last checked it, else read one at a time; it keeps only its page.
    documents: dict[str, dict[str, Any]] = {}
    orders_total, run_package, classification = 0, None, None
    for day in days if view == "overview" else page:
        document, summary, reason = _paper_entry(directory, day, lines[day], document_wanted=day in on_page)
        if summary is None:
            unreadable.append({"session": day, "reason": reason})
            continue
        orders_total += summary["orders"]
        run_package = summary["run_package"] or run_package
        totals = summary["classification"]
        if totals is not None:  # checked by ``_paper_session``: two counts
            classification = classification or {"rows": 0, "not_pit": 0}
            for key in classification:
                classification[key] += totals[key]
        if document is not None:
            documents[day] = document

    keep = _keep(wanted)
    rows = []
    for day in page:
        document = documents.get(day)
        if document is None:
            continue  # listed in ``unreadable``
        record, decision = document.get("slot_record"), document["decision"]
        # The orders the decision placed, as they stood when its file was written.
        orders = [o for o in document.get("orders") or [] if isinstance(o, dict)]
        # A paper session file holds no account after the close, corporate actions or benchmark.
        if view == "overview":
            rows.append(_overview_row(day, record, decision, None, orders, [], None))
        else:
            rows.append(_slot_row(view, day, record, decision, None, orders, keep))

    result = _envelope(run_id, view, "paper_sessions", days, page, rest, wanted, rows)
    result["unreadable"] = sorted(unreadable, key=lambda u: (u.get("session") or "", u.get("line") or 0))
    if view == "overview":
        result["evidence"] = dict(evidence) if evidence is not None else None
        result["run_spec"] = None  # in the deployment's run package, not its session files
        result["run_package"] = dict(run_package) if isinstance(run_package, dict) else run_package
        result["orders_total"] = orders_total
        if classification is not None:
            result["universe_classification"] = classification
    return result
