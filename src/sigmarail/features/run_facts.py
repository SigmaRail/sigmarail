"""One reader of a version 3 run's results for Studio and SigmaRail MCP (ADR 0061 rule 4).

``get_run_facts`` answers ``runFacts(run, view, from, to, tickers, cursor)``: one view of
the run for at most :data:`RUN_FACTS_PAGE` sessions. ``view`` is ``overview`` or a slot
name. Both clients call the same GraphQL query, so they show the same numbers.

The source is the run's session record (``v3_sessions``). ADR 0064 defers the run-fact
tables (0061 rules 2, 3 and 5) until reading the record is measured slow, so every call
decodes the whole record and returns only the requested sessions and tickers. Long ranges
are paged with ``cursor``; there are no calendar buckets.

Row values from the capture (ADR 0014) are not joined: that join is part of 0061 rule 2,
which 0064 defers, and a run's capture is kept only in its LEAN project's run package. Each
rule trace's read map carries the state values the rule read (0061 rule 1) and, since #805,
the row fields its conditions name, as ``row.<field>``.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Any, Iterable, Mapping

from sigmarail_lab.v3.limits import RUN_FACTS_PAGE

from .artifact_redaction import safe_artifact_output
from .backtest_report import _read_v3_sessions, _record_sessions
#: The slot views, in pipeline order (five fixed slots).
SLOT_VIEWS = ("universe", "alpha", "portfolio", "risk", "execution")
VIEWS = ("overview", *SLOT_VIEWS)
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
    exposure = None
    if isinstance(equity, (int, float)) and isinstance(cash, (int, float)) and equity > 0:
        exposure = (equity - cash) / equity
    return {"cash": cash, "equity": equity, "exposure": exposure, "total_fees": session.get("total_fees"),
            "positions": len(session.get("positions") or {})}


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


def get_run_facts(
    client: Any,
    run_id: str,
    view: str,
    from_session: str | None = None,
    to_session: str | None = None,
    tickers: Iterable[str] | None = None,
    cursor: str | None = None,
    evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """One view of a version 3 run over ``[from_session, to_session]``, from ``cursor`` on.

    ``tickers`` limits a slot view's rows to those symbols. ``evidence`` is the run's
    evidence status (ADR 0036), which the caller reads from the run's control record; the
    ``overview`` view returns it.
    """
    run_id = (run_id or "").strip()
    if not run_id:
        return _invalid("run is required")
    view = (view or "").strip()
    if view not in VIEWS:
        return _invalid(f"view must be one of {', '.join(VIEWS)}")
    for name, value in (("from", from_session), ("to", to_session), ("cursor", cursor)):
        if value is not None and not _is_date(str(value)):
            return _invalid(f"{name} must be a session date, YYYY-MM-DD")
    if from_session and to_session and from_session > to_session:
        return _invalid("from is after to")
    wanted = _tickers(tickers)
    if wanted is not None:
        if view == "overview":
            return _invalid("tickers apply to slot views; overview describes the whole run")
        if len(wanted) > MAX_TICKERS or not all(_TICKER.match(t) for t in wanted):
            return _invalid(f"tickers must be 1 to {MAX_TICKERS} ticker symbols")
    # Argument errors above are the caller's to read; what the record holds is sanitized.
    return _read(client, run_id, view, from_session, to_session, wanted, cursor, evidence)


@safe_artifact_output
def _read(client: Any, run_id: str, view: str, from_session: str | None, to_session: str | None,
          wanted: list[str] | None, cursor: str | None, evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    v3_sessions = _read_v3_sessions(client, run_id, ["v3_sessions"])
    if v3_sessions is None:
        return {"error": f"no version 3 session record for run {run_id}", "code": "not_found"}

    days = _record_sessions(v3_sessions)
    start = max(d for d in (from_session, cursor) if d) if (from_session or cursor) else None
    chosen = [d for d in days if (not start or d >= start) and (not to_session or d <= to_session)]
    page, rest = chosen[:RUN_FACTS_PAGE], chosen[RUN_FACTS_PAGE:]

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
    keep = (lambda symbol: True) if wanted is None else (lambda symbol, w=frozenset(wanted): symbol in w)

    def last(index: dict[str, list[dict[str, Any]]], day: str) -> dict[str, Any] | None:
        items = index.get(day)
        return items[-1] if items else None

    if view == "overview":
        rows = [_overview_row(d, last(records, d), last(decisions, d), last(sessions, d), orders.get(d, []),
                              actions.get(d, []), benchmark_on(d)) for d in page]
    else:
        rows = [_slot_row(view, d, last(records, d), last(decisions, d), last(sessions, d), orders.get(d, []), keep)
                for d in page]

    result: dict[str, Any] = {
        "run_id": run_id,
        "view": view,
        "source": "v3_sessions",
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
    if view == "overview":
        result["evidence"] = dict(evidence) if evidence is not None else None
        result["run_spec"] = v3_sessions.get("run_spec")
        result["run_package"] = v3_sessions.get("run_package")
        result["orders_total"] = len(v3_sessions.get("orders") or [])
        if benchmark:
            result["benchmark"] = {k: v for k, v in benchmark.items() if k not in ("closes", "corporate_actions")}
        if v3_sessions.get("universe_classification") is not None:
            result["universe_classification"] = v3_sessions["universe_classification"]
    if v3_sessions.get("failure"):
        result["failure"] = v3_sessions["failure"]
    return result
