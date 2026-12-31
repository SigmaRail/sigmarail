"""Members after the Universe rules, for the document as edited (ADR 0097).

For every screener session of a window (each a data date), the Universe query runs once and
the run's own Universe step (``sigmarail_lab.v3.universe_step``) runs the document's Universe
rules on its rows. Nothing is sampled (ADR 0053 rule 4): the series is served in 0053 buckets,
each with the mean, min and max of the members after the rules over its sessions.

The view is a preview, not a run: it is read on each data date, before Alpha, and held
symbols that leave the universe are not in it. A run's Universe trace (ADR 0061) stays the
record of what a run did.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Callable, Mapping

#: The longest window the after-rules series covers (ADR 0097 rule 4).
MAX_SESSIONS = 260
#: Parallel ClickHouse clients for the per-session queries, as the membership history uses.
WORKERS = 4

ONCE_REFUSED = ("A Universe rule here acts only once per run, so its members depend on the run's history; "
                "run a backtest to see them.")
TOO_LONG = "Members after the rules are shown for up to 260 sessions; choose a shorter range."
PREVIEW_NOTE = ("Members for the strategy as edited, read on each data date before Alpha: the session whose "
                "data the rules read. Holdings that leave the universe aren't shown. This is a preview, not a run.")
SERIES_LABEL = "mean over sessions"

_UNIVERSE_PATHS = ("universe", "regime", "params", "defs")
_BUCKETS = ("session", "week", "month", "quarter", "year")


def _refused(code: str, reason: str, problems: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {"refused": {"code": code, "reason": reason, "problems": problems or []}}


def _reads(node: Any, namespace: str) -> bool:
    if isinstance(node, dict):
        if node.get("type") == "ref" and node.get("ns") == namespace:
            return True
        return any(_reads(v, namespace) for v in node.values())
    if isinstance(node, list):
        return any(_reads(v, namespace) for v in node)
    return False


def _universe_problems(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """Check's problems with the parts the Universe step reads (ADR 0097 rule 1)."""
    from sigmarail_spec.edits import diagnose

    out = []
    for d in diagnose(dict(document)):
        head = d.path.split(".", 1)[0].split("[", 1)[0]
        if head in _UNIVERSE_PATHS:
            out.append({"code": d.code, "path": d.path, "message": d.message})
    return out


def _bucket_bounds(day: date, bucket: str) -> tuple[date, date]:
    """The bucket containing ``day``, as ADR 0053 and the stored screen facts bound it."""
    if bucket == "session":
        return day, day
    if bucket == "week":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=6)
    if bucket == "month":
        start = day.replace(day=1)
    elif bucket == "quarter":
        start = day.replace(month=3 * ((day.month - 1) // 3) + 1, day=1)
    else:
        start = day.replace(month=1, day=1)
    months = {"month": 1, "quarter": 3, "year": 12}[bucket]
    year, month = divmod(start.month - 1 + months, 12)
    return start, date(start.year + year, month + 1, 1) - timedelta(days=1)


def _buckets(days: list[dict[str, Any]], bucket: str) -> list[dict[str, Any]]:
    groups: dict[date, list[dict[str, Any]]] = {}
    ends: dict[date, date] = {}
    for day in days:
        start, end = _bucket_bounds(date.fromisoformat(day["session"]), bucket)
        groups.setdefault(start, []).append(day)
        ends[start] = end
    points = []
    for start in sorted(groups):
        group = groups[start]
        after = [d["members_after_rules"] for d in group]
        query = [d["query_members"] for d in group]
        points.append({
            "bucket_start": start.isoformat(), "bucket_end": ends[start].isoformat(),
            "last_session": group[-1]["session"], "sessions": len(group),
            "members_after_rules": sum(after) / len(after),
            "members_after_rules_min": min(after), "members_after_rules_max": max(after),
            "query_members": sum(query) / len(query),
            "query_members_min": min(query), "query_members_max": max(query),
        })
    return points


def _rule_rows(outcome) -> dict[str, Any]:
    """One query row's outcome: included, the rules with an effect, and every rule's status."""
    matched = [
        {"id": r.rule_id, "effects": [e.kind for a in r.actions for e in a.effects]}
        for r in outcome.trace.rules if r.status == "matched" and any(a.effects for a in r.actions)
    ]
    return {
        "ticker": outcome.symbol,
        "included": outcome.included,
        "matched": matched,
        "statuses": [{"id": r.rule_id, "status": r.status} for r in outcome.trace.rules],
    }


def _regime_note(first: str, settled: str | None) -> str:
    """Say from which session the replayed regime reads as a run that started earlier would.

    The replay starts off. Once a run of confirm_on sessions at or above the threshold, or
    confirm_off below it, has passed, the state is the same whatever came before.
    """
    replayed = f"The regime is replayed from {first}, as a backtest over this range starts."
    if settled == first:
        return f"{replayed} Its first session already confirms the regime, so a run that started earlier reads the same."
    if settled is not None:
        return (f"{replayed} A run that started earlier can read a different regime before {settled}, "
                "the first session that confirms it on its own.")
    return (f"{replayed} No session in this range confirms the regime on its own, so a run that started "
            "earlier can read a different regime throughout.")


def universe_after_rules(
    document: Mapping[str, Any], start: str, end: str, *, as_of: str | None = None, bucket: str | None = None,
    client_factory: Callable[[], Any],
) -> dict[str, Any]:
    """The members after the Universe rules over ``[start, end]``, and each row's outcome on ``as_of``.

    ``as_of`` is a date in the window (default its last session). A date that is not a session
    reads the latest session before it: ``members.as_of`` names that session and
    ``members.requested_as_of`` the date asked for. ``bucket`` defaults to the finest with at most
    260 points. Refusals (ADR 0097 rules 1, 3 and 4) come back as ``{"refused": {code, reason,
    problems}}`` before any session is read. A start after the end, or an ``as_of`` outside the
    window, raises ``ValueError``.
    """
    from sigmarail.screen_store import pick_bucket
    from sigmarail.universe_v3_results import document_query, loaded_sessions, sessions_between
    from sigmarail.universe_v3 import execute_universe_query
    from sigmarail.v3_capture import market_rows
    from sigmarail_lab.v3.regime import RegimeState
    from sigmarail_lab.v3.universe_step import common_values, run_universe
    from sigmarail_spec.document import RegimeBlock, UniverseSlot, inline_defs
    from sigmarail_spec.rules import OnceState, RuleSet

    if bucket is not None and bucket not in _BUCKETS:
        raise ValueError(f"bucket must be one of {', '.join(_BUCKETS)}")
    if start > end:
        raise ValueError("startDate must be on or before endDate.")
    if as_of is not None and not start <= as_of <= end:
        raise ValueError("asOf must be a date from startDate to endDate.")
    problems = _universe_problems(document)
    if problems:
        return _refused("check_problems", "Fix the Universe's problems to see its members after the rules.", problems)
    query_json, params = document_query(document)
    resolved = inline_defs({"universe": document["universe"], "regime": document.get("regime")},
                           dict(document.get("defs") or {}))
    rules = UniverseSlot.model_validate(resolved["universe"]).rules
    if any(rule.once is not None for rule in rules):
        return _refused("once_rule", ONCE_REFUSED)
    rule_json = resolved["universe"].get("rules")
    reads_regime = _reads(rule_json, "regime")
    reads_mkt = _reads(rule_json, "mkt")

    client = client_factory()
    try:
        sessions = loaded_sessions(query_json, params, sessions_between(start, end, client=client), client=client)
        if len(sessions) > MAX_SESSIONS:
            return _refused("too_many_sessions", TOO_LONG)
        market = market_rows(sessions, client=client) if (reads_regime or reads_mkt) else {}
    finally:
        client.close()

    def run(chunk: list[str]) -> list[tuple[str, list[dict[str, Any]]]]:
        own = client_factory()
        try:
            return [(d, execute_universe_query(query_json, d, params, client=own)["rows"]) for d in chunk]
        finally:
            own.close()

    chunks = [sessions[i::WORKERS] for i in range(WORKERS) if sessions[i::WORKERS]]
    rows_by_day: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=max(len(chunks), 1)) as pool:
        for part in pool.map(run, chunks):
            rows_by_day.update(part)

    ruleset = RuleSet(slot="universe", rules=rules)
    fields = list(query_json["fields"])
    block = RegimeBlock.model_validate(resolved["regime"]) if resolved.get("regime") else None
    # ADR 0097 rule 2: the regime replays from the window's first session, as a backtest starts.
    regime = RegimeState(block) if (block is not None and reads_regime) else None
    requested = as_of
    # The latest session on or before the date asked for; a window's first days may hold none.
    as_of = max((d for d in sessions if requested is None or d <= requested), default=None)
    settled: str | None = None
    days: list[dict[str, Any]] = []
    members: dict[str, Any] | None = None
    for day in sessions:
        market_row = market.get(day)
        # Without a regime read, nothing is replayed and no rule reads regime.
        state = regime.update(market_row) if regime is not None else None
        if regime is not None and settled is None and (
                regime.consecutive_on >= block.confirm_on or regime.consecutive_off >= block.confirm_off):
            # From here the replay's state no longer depends on where it started.
            settled = day
        common = common_values(params, market_row, state)
        outcomes, _ = run_universe(ruleset, fields, rows_by_day[day], common, OnceState())
        days.append({"session": day, "query_members": len(outcomes),
                     "members_after_rules": sum(o.included for o in outcomes)})
        if day == as_of:
            members = {
                "as_of": day,
                **({"requested_as_of": requested} if requested not in (None, day) else {}),
                "fields": fields,
                "rows": [{**_rule_rows(o), "row": row} for o, row in zip(outcomes, rows_by_day[day])],
                "count": sum(o.included for o in outcomes),
                **({"regime": {"score": state[0], "on": state[1]}} if regime is not None else {}),
            }

    chosen = bucket or pick_bucket(len(sessions))
    return {
        "start_date": start,
        "end_date": end,
        "sessions": len(sessions),
        "bucket": chosen,
        "series_label": SERIES_LABEL,
        "points": _buckets(days, chosen),
        "members": members,
        "note": PREVIEW_NOTE,
        "regime_note": _regime_note(sessions[0], settled) if regime is not None and sessions else None,
    }


__all__ = ["MAX_SESSIONS", "ONCE_REFUSED", "TOO_LONG", "universe_after_rules"]
