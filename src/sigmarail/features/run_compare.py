"""Two backtest runs compared over the sessions they share (ADR 0147 rules 1 and 9, #1557).

``compare_runs`` says in sentences what differs between the runs, then gives each run's total return,
max drawdown and line over the sessions both recorded an account value for. ``unfinished`` says why
there is nothing to compare when a run has no report. Both read only what each run recorded; the
caller has already checked that the runs are the reader's own.

A line starts at 100 from the run's equity at the session its record names just before the first
shared one, or from its starting cash when there is none. The line and its drawdowns are the series
view's own calculations.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from sigmarail_lab.run_failure import failure_reason

from .artifact_redaction import safe_artifact_output
from .backtest_report import v3_run_daily
from .run_facts import SERIES_MAX_SESSIONS, _drawdowns, _finite, _line
from .run_trade import strategy_copy

RUNS = ("run A", "run B")
KEYS = ("run_a", "run_b")

NOT_FOUND = (
    "One or both backtests weren't found in this workspace. List the workspace's runs to find the right ones.")
#: Why a run without a report has nothing to compare, by its stored status.
UNFINISHED = {
    "pending": "{run} is waiting to start, so there is nothing to compare yet. "
               "Compare the runs again when it has finished.",
    "running": "{run} is still running, so there is nothing to compare yet. "
               "Compare the runs again when it has finished.",
    "done": "{run} has finished, but its results aren't ready yet. Try again in a minute.",
    "completed": "{run} has finished, but its results aren't ready yet. Try again in a minute.",
    "cancelled": "{run} was cancelled, so it has no results to compare. Pick a finished run.",
    "failed": "{run} failed, so it has no results to compare. Pick a finished run.",
}
NO_SHARED_SESSION = (
    "These runs have no session in common, so they can't be compared. Pick two runs whose periods overlap.")
NO_RECORD = (
    "{run} has no session record, so the runs can't be compared session by session. Its report is still available.")
NO_RECORDS = (
    "Neither run has a session record, so they can't be compared session by session. "
    "Their reports are still available.")
NO_VALUES = (
    "{run}'s record holds no account values, so the runs can't be compared session by session. "
    "Its report is still available.")
NO_VALUES_IN_EITHER = (
    "Neither run's record holds account values, so they can't be compared session by session. "
    "Their reports are still available.")
BASE_UNKNOWN = (
    "{run}'s equity just before the shared sessions is unknown, so its return, max drawdown and line can't be "
    "worked out.")
TOO_MANY_SHARED = (
    "These runs share {sessions:,} sessions. Lines over more than {most:,} sessions can't be drawn yet. "
    "The returns and max drawdowns cover all of them.")
LINES_FROM_EQUITY = "Both lines start at 100, from each run's equity just before the first shared session."
LINES_FROM_CASH = "Both lines start at 100, from each run's starting cash."
DRAWDOWN_BASIS = (
    "Max drawdown here is measured from each session's close, so it can differ slightly from the one in a run's "
    "report.")
SHARPE_LEFT_OUT = (
    "Each run's Sharpe covers its whole run, including any sessions the other run doesn't have. These runs cover "
    "different sessions, so the difference between their Sharpe ratios isn't like for like.")
MAY_NOT_BE_STRATEGY = (
    "These differences can change results too, so a gap between the runs may not come from the strategy alone.")
NOT_THE_STRATEGY = (
    "Both runs used one version, so a gap between them doesn't come from a change to the strategy.")
NOTHING_DIFFERS = (
    "The runs have the same sessions, costs, benchmark and starting cash. This doesn't check whether they read the "
    "same market data or ran on the same version of SigmaRail.")
COST_FORMS_DIFFER = (
    "The costs are written in different forms, so whether they are the same is unknown. "
    "Read each run's report for its costs.")
#: The sentence for each cost written as numbers that differs, in the order they are given.
COST_TERM_DIFFERS = {
    "slippage_bps": "Slippage differs: {a} in run A, {b} in run B.",
    "commission": "Commission differs: {a} in run A, {b} in run B.",
}
#: The same for a cost written as an expression, followed by what each run states or where to read it.
COST_EXPRESSION_DIFFERS = {
    "slippage_bps": "Slippage in bps differs.",
    "commission": "Commission in dollars per order differs.",
    "fees": "Fees in dollars per fill differ.",
    "max_fill_quantity": "The most shares one fill can take differs.",
}
COST_EXPRESSIONS = "Run A: {a}. Run B: {b}."
COST_EXPRESSIONS_UNCLEAR = "Read each run's report for its costs."


def _named(run: str) -> str:
    return run[0].upper() + run[1:]


# -- a run without a report --------------------------------------------------------------------


def unfinished(states: list[Mapping[str, Any]], reports: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Why each run without a report has nothing to compare, run A's sentence then run B's.

    ``states`` are the runs' stored ``status`` and ``error_message``. A report that couldn't be read
    says nothing about its run's state, so the read's own error is the reason.
    """
    sentences = []
    for run, state, report in zip(RUNS, states, reports, strict=True):
        if report.get("status") == "failed":
            status = "failed"
        elif "error" not in report:
            continue
        elif report.get("code") != "not_found":
            sentences.append(f"{str(report['error']).rstrip('.')}.")
            continue
        else:
            status = str(state["status"] or "").strip().lower()
        if status in UNFINISHED:
            sentences.append(UNFINISHED[status].format(run=_named(run)))
        if failure := failure_reason(status, state["error_message"]):
            sentences.append(failure["sentence"])
    return {"differences": [], "shared_sessions": None, "reason": " ".join(dict.fromkeys(sentences)) or None}


# -- what differs ------------------------------------------------------------------------------


def _strategy_difference(runs: list[Mapping[str, Any]]) -> tuple[str, bool]:
    """The strategy sentence, and whether both runs used one version."""
    a, b = runs
    if a["strategy_id"] != b["strategy_id"]:
        names = [str((strategy_copy(run["strategy"]) or {}).get("name") or "").strip() for run in runs]
        if all(names) and names[0] != names[1]:
            return f"These runs are of different strategies: {names[0]} in run A, {names[1]} in run B.", False
        return "These runs are of different strategies.", False
    missing = [name for name, run in zip(RUNS, runs, strict=True) if not run["strategy_hash"]]
    if missing:
        which = missing[0] if len(missing) == 1 else "either run"
        return (f"Both runs are of the same strategy, but the version wasn't recorded for {which}, so the versions "
                "can't be compared."), False
    if a["strategy_hash"] != b["strategy_hash"]:
        return "Both runs are of the same strategy, in different versions.", False
    return "Both runs used the same version of the same strategy.", True


def _decimal(value: float, places: int = 0) -> str:
    """A number as recorded, with thousands separators, no trailing zeros and at least ``places`` decimals."""
    whole, _, part = f"{Decimal(str(value)):,f}".partition(".")
    part = part.rstrip("0")
    if part or places:
        return f"{whole}.{part.ljust(places, '0')}"
    return whole


def _dollars(value: float) -> str:
    return f"${_decimal(value, 0 if value == int(value) else 2)}"


def _commission(costs: Any) -> str:
    share, least = costs.commission_per_share, costs.commission_minimum
    if not share and not least:
        return "$0"
    minimum = f"${_decimal(least, 2)}" if least else "$0"
    return f"${_decimal(share)} a share with a {minimum} minimum per order"


def _expression_words(node: Any) -> str | None:
    """A cost expression with its fields named by title; None when it reads a field with no title."""
    from sigmarail_spec.edits import plain_field_titles
    from sigmarail_spec.lang.nodes import FIELD_TITLES

    with plain_field_titles():
        titles, stack = FIELD_TITLES.get(), [node]
        while stack:
            part = stack.pop()
            if part.type == "ref" and (part.ns, part.field) not in titles:
                return None
            stack.extend(child for _, child in part.children())
        return node.describe()


def _costs(value: Any) -> tuple[str, dict[str, Any], dict[str, str | None]] | None:
    """Stated costs as (form, terms to compare, terms in words); None when none can be read.

    An expression cost isn't checked against today's fields: the run used it as it was written.
    """
    from sigmarail_spec.lang import parse_expr
    from sigmarail_spec.run_costs import COST_TERMS, parse_run_costs

    try:
        value = json.loads(value) if isinstance(value, str) else value
        if isinstance(value, dict) and "schema_version" in value:
            nodes = {term: parse_expr(value[term]) for term in COST_TERMS}
            return "expressions", nodes, {term: _expression_words(node) for term, node in nodes.items()}
        costs = parse_run_costs(value)
    except (KeyError, TypeError, ValueError):  # RunCostsError is a ValueError
        return None
    terms = {"slippage_bps": costs.slippage_bps, "commission": (costs.commission_per_share, costs.commission_minimum)}
    return "numbers", terms, {"slippage_bps": f"{_decimal(costs.slippage_bps)} bps", "commission": _commission(costs)}


def _submitted_settings(configuration: Any) -> Mapping[str, Any]:
    """The settings a run was submitted with, as its run spec names them; empty when none were kept.

    Runs of the older strategy format kept no run spec, only the submitted values as text.
    """
    configuration = configuration if isinstance(configuration, Mapping) else {}
    if isinstance(spec := configuration.get("v3_run_spec"), Mapping):
        return spec
    submitted = configuration.get("evaluation")
    submitted = submitted if isinstance(submitted, Mapping) else {}
    try:
        cash = float(submitted["initial-cash"])
    except (KeyError, TypeError, ValueError):
        cash = None
    return {"cash": cash, "benchmark": submitted.get("benchmark"), "costs": submitted.get("run-costs")}


def _unknown_setting(values: list[Any], setting: str) -> str | None:
    """The sentence for a setting one run or neither recorded; None when both did."""
    missing = [run for run, value in zip(RUNS, values, strict=True) if value is None]
    if not missing:
        return None
    who = f"{_named(missing[0])} didn't record" if len(missing) == 1 else "Neither run recorded"
    return f"{who} its {setting}, so whether they differ is unknown."


def _expression_difference(term: str, a: str | None, b: str | None) -> str:
    """Two different formulas in words, unless the words can't tell them apart."""
    clear = a is not None and b is not None and a != b
    return f"{COST_EXPRESSION_DIFFERS[term]} {COST_EXPRESSIONS.format(a=a, b=b) if clear else COST_EXPRESSIONS_UNCLEAR}"


def _cost_differences(specs: list[Mapping[str, Any]]) -> list[str]:
    costs = [_costs(spec.get("costs")) for spec in specs]
    if unknown := _unknown_setting(costs, "costs"):
        return [unknown]
    (form_a, a, words_a), (form_b, b, words_b) = costs
    if form_a != form_b:
        return [COST_FORMS_DIFFER]
    if form_a == "expressions":
        return [_expression_difference(term, words_a[term], words_b[term])
                for term in COST_EXPRESSION_DIFFERS if a[term] != b[term]]
    return [sentence.format(a=words_a[term], b=words_b[term])
            for term, sentence in COST_TERM_DIFFERS.items() if a[term] != b[term]]


def _benchmark_difference(specs: list[Mapping[str, Any]]) -> list[str]:
    values = [str(spec.get("benchmark") or "").strip().upper() or None for spec in specs]
    if unknown := _unknown_setting(values, "benchmark"):
        return [unknown]
    return [f"The benchmark differs: {values[0]} in run A, {values[1]} in run B."] if values[0] != values[1] else []


def _cash_difference(specs: list[Mapping[str, Any]]) -> list[str]:
    values = [_finite(spec.get("cash")) for spec in specs]
    if unknown := _unknown_setting(values, "starting cash"):
        return [unknown]
    return [f"Starting cash differs: {_dollars(values[0])} in run A, {_dollars(values[1])} in run B."] \
        if values[0] != values[1] else []


# -- the sessions ------------------------------------------------------------------------------


def _count(sessions: int) -> str:
    return f"{sessions:,} session{'' if sessions == 1 else 's'}"


def _period(days: list[str]) -> str:
    return f", {days[0]}" if len(days) == 1 else f", from {days[0]} to {days[-1]}"


def _session_difference(named: list[list[str]], shared: list[str]) -> str:
    """What the runs share, what each has when they differ, and the sessions left out."""
    a, b = named
    first, last = shared[0], shared[-1]
    if a == b and len(a) > 1:
        sentences = [f"Both runs cover the same {_count(len(a))}{_period(a)}."]
        first, last = a[0], a[-1]
    else:
        only = "that one" if len(shared) == 1 else "those"
        sentences = [f"These runs share {_count(len(shared))}{_period(shared)}. The comparison covers only {only}.",
                     f"Run A has {_count(len(a))}{_period(a)}; run B has {len(b):,}{_period(b)}."]
    left_out = len({day for day in (*a, *b) if first <= day <= last} - set(shared))
    if left_out:
        sentences.append(
            "1 session between those dates doesn't have an account value in both runs, so it is left out of the lines "
            "and max drawdowns." if left_out == 1 else
            f"{left_out:,} sessions between those dates don't have an account value in both runs, so they are left out "
            "of the lines and max drawdowns.")
    earlier = [days[0] < shared[0] for days in named]
    if earlier[0] != earlier[1]:
        early, late = RUNS if earlier[0] else RUNS[::-1]
        sentences.append(f"{_named(early)} started earlier, so it could already hold positions when the shared "
                         f"sessions began. {_named(late)} started in cash.")
    return " ".join(sentences)


def _over_shared(named: list[str], equity: Mapping[str, float], cash: Any, shared: list[str], run: str
                 ) -> tuple[dict[str, Any], list[float | None]]:
    """One run's return and max drawdown over the shared sessions, and its line."""
    before = named.index(shared[0]) - 1
    line = _line([equity[day] for day in shared], cash if before < 0 else equity.get(named[before]))
    if line[-1] is None:
        return {"total_return": None, "max_drawdown": None, "line": None, "reason": BASE_UNKNOWN.format(run=run)}, line
    return {"total_return": round(line[-1] / 100 - 1, 6), "max_drawdown": round(max(_drawdowns(line)), 6),
            "line": None, "reason": None}, line


def _shared_sessions(records: list[Mapping[str, Any]], equity: list[Mapping[str, float]], shared: list[str]
                     ) -> dict[str, Any]:
    named = [record["sessions"] for record in records]
    figures, lines = [], []
    for run, record, values in zip(RUNS, records, equity, strict=True):
        figure, line = _over_shared(record["sessions"], values, record["starting_equity"], shared, _named(run))
        figures.append(figure)
        lines.append(line)
    too_many = len(shared) > SERIES_MAX_SESSIONS
    known = [figure["reason"] is None for figure in figures]
    if not too_many:
        for figure, line in zip(figures, lines, strict=True):
            if figure["reason"] is None:
                figure["line"] = [{"session": day, "value": round(value, 6)}
                                  for day, value in zip(shared, line, strict=True)]
    same = named[0] == named[1]
    from_cash = same and shared[0] == named[0][0]
    return {
        "sessions": len(shared), "from": shared[0], "to": shared[-1],
        **dict(zip(KEYS, figures, strict=True)),
        "delta": {name: round(figures[1][name] - figures[0][name], 6) if all(known) else None
                  for name in ("total_return", "max_drawdown")},
        "notes": {
            "lines": TOO_MANY_SHARED.format(sessions=len(shared), most=SERIES_MAX_SESSIONS) if too_many
            else (LINES_FROM_CASH if from_cash else LINES_FROM_EQUITY) if all(known) else None,
            "max_drawdown": DRAWDOWN_BASIS if any(known) else None,
            "sharpe_ratio": None if same else SHARPE_LEFT_OUT,
        },
    }


def _missing(absent: list[bool], one: str, neither: str) -> str | None:
    if all(absent):
        return neither
    return next((one.format(run=_named(run)) for run, gone in zip(RUNS, absent, strict=True) if gone), None)


@safe_artifact_output
def _read_comparison(client: Any, runs: list[Mapping[str, Any]]) -> dict[str, Any]:
    strategy, one_version = _strategy_difference(runs)
    daily = [v3_run_daily(client, run["run_id"]) for run in runs]
    records = [read["record"] for read in daily]
    no_record = [record is None for record in records]
    specs = [_submitted_settings(run.get("configuration")) if record is None else record["run_spec"]
             for run, record in zip(runs, records, strict=True)]
    costs, benchmark, cash = _cost_differences(specs), _benchmark_difference(specs), _cash_difference(specs)
    settings = [*costs, *benchmark, *cash]
    if any(no_record):
        return {"differences": [strategy, *settings], "shared_sessions": None,
                "reason": _missing(no_record, NO_RECORD, NO_RECORDS)}
    equity = [{account["session"]: account["equity"] for account in read["accounts"]
               if _finite(account["equity"]) is not None} for read in daily]
    shared = sorted(equity[0].keys() & equity[1].keys())
    if not shared:
        reason = _missing([not values for values in equity], NO_VALUES, NO_VALUES_IN_EITHER) or NO_SHARED_SESSION
        return {"differences": [strategy, *settings], "shared_sessions": None, "reason": reason}

    named = [record["sessions"] for record in records]
    differences = [strategy, _session_difference(named, shared), *settings]
    if named[0] != named[1] or costs or cash:
        differences.append(NOT_THE_STRATEGY if one_version else MAY_NOT_BE_STRATEGY)
    elif not benchmark:
        differences.append(NOTHING_DIFFERS)
    return {"differences": differences, "shared_sessions": _shared_sessions(records, equity, shared), "reason": None}


def compare_runs(client: Any, runs: list[Mapping[str, Any]]) -> dict[str, Any]:
    """``differences``, ``shared_sessions`` and ``reason`` for two runs that both have a report.

    Each run is its ``run_id``, ``strategy_id``, ``strategy_hash``, stored ``strategy`` copy and stored
    ``configuration``, which gives the settings of a run that has no session record. A
    comparison that can't be read gives the read's error as the reason, so the reports still answer.
    """
    result = _read_comparison(client, runs)
    if "error" in result:
        return {"differences": [], "shared_sessions": None, "reason": f"{result['error']}."}
    return result
