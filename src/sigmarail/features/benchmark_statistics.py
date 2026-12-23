"""A run's statistics against its benchmark, from daily returns (#1379).

One calculation serves the run report, Compare and Studio's benchmark panel, so one run never
shows two values under one name. A value that can't be calculated is ``None`` with a reason in
``reasons``; it is never 0 and never another measure.

Formulas, over the sessions on which both the portfolio and the benchmark have a value:

- daily return: ``level / previous level - 1`` (simple, close to close), for each series;
- ``beta``: covariance of the two daily returns / variance of the benchmark's;
- ``correlation``: that covariance / (the two standard deviations multiplied);
- ``annualized_excess_return``: mean of (portfolio return - benchmark return) x 252;
- ``tracking_error``: sample standard deviation (n - 1) of those differences x sqrt(252);
- ``information_ratio``: ``annualized_excess_return / tracking_error``;
- ``alpha``: ``mean portfolio return x 252 - rf - beta x (mean benchmark return x 252 - rf)``,
  where ``rf`` is the yearly risk-free rate as a fraction.

Variances and covariances are sample ones (n - 1); beta and correlation are the same either way.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

SESSIONS_PER_YEAR = 252
MIN_SESSIONS = 3

VALUES = ("alpha", "beta", "correlation", "annualized_excess_return", "tracking_error", "information_ratio")

# Text agreed on #1379; change a word only through the issue.
DEFINITIONS: dict[str, str] = {
    "alpha": (
        "The yearly return left after the benchmark's effect and the risk-free rate are taken out. "
        "It is the average daily return times 252, less the yearly risk-free rate, less beta times "
        "the benchmark's same figure, as a fraction (0.02 = 2% a year)."),
    "beta": (
        "How much the portfolio's daily return moved, on average, when the benchmark's moved 1%. "
        "It is the covariance of the two daily returns divided by the variance of the benchmark's; "
        "0.5 means half as much."),
    "information_ratio": (
        "The yearly return above the benchmark divided by the tracking error. The first is the "
        "average daily return above the benchmark's times 252; the second is the sample standard "
        "deviation of those daily differences times the square root of 252."),
    "annualized_excess_return": (
        "The average daily return above the benchmark's, times 252 sessions, as a fraction "
        "(0.02 = 2% a year). It is not adjusted for beta or the risk-free rate, so it is not alpha."),
}

REASONS: dict[str, str] = {
    "too_few_sessions": (
        "The run and the benchmark share fewer than 3 sessions, so there are too few daily returns "
        "to calculate this."),
    "no_risk_free_rate": "SigmaRail holds no risk-free rate series, so alpha can't be calculated.",
    "benchmark_flat": "The benchmark's daily return was the same every session, so this can't be calculated.",
    "portfolio_flat": "The portfolio's daily return was the same every session, so this can't be calculated.",
    "no_tracking_error": (
        "The portfolio's daily return differed from the benchmark's by the same amount every "
        "session, so the tracking error is 0 and the ratio can't be calculated."),
    "no_benchmark_return": (
        "No benchmark return could be calculated for the run's period, so this can't be calculated."),
    "no_benchmark_series": (
        "The run did not capture its benchmark's daily values, so there are no daily returns to compare."),
    "no_daily_equity": (
        "The run recorded no daily portfolio values, so there are no daily returns to compare."),
}


def unknown_statistics(reason: str, sessions: int = 0) -> dict[str, Any]:
    """Every value unknown for one reason (a key of ``REASONS``)."""
    return {**{name: None for name in VALUES}, "sessions": sessions,
            "reasons": {name: reason for name in VALUES}}


def reason_text(statistics: Mapping[str, Any]) -> dict[str, str]:
    """The sentence for each unknown value, by value name."""
    return {name: REASONS[code] for name, code in statistics["reasons"].items()}


def _level(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def benchmark_statistics(
    portfolio: Mapping[str, Any], benchmark: Mapping[str, Any], risk_free_annual: float | None = None,
) -> dict[str, Any]:
    """The statistics in this module's docstring, from two daily level series keyed by ISO date.

    ``portfolio`` is the run's equity at each session's close and ``benchmark`` the benchmark's
    level (a price or a total-return index). ``risk_free_annual`` is the yearly risk-free rate
    over the run as a fraction; the platform holds no such series today, so callers pass none and
    ``alpha`` is unknown with the reason ``no_risk_free_rate``.
    """
    levels = [(day, _level(portfolio[day]), _level(benchmark.get(day))) for day in sorted(portfolio)]
    levels = [row for row in levels if row[1] is not None and row[2] is not None]
    if len(levels) < MIN_SESSIONS:
        return unknown_statistics("too_few_sessions", len(levels))

    ours = [levels[i][1] / levels[i - 1][1] - 1.0 for i in range(1, len(levels))]
    theirs = [levels[i][2] / levels[i - 1][2] - 1.0 for i in range(1, len(levels))]
    count = len(ours)
    mean_ours, mean_theirs = math.fsum(ours) / count, math.fsum(theirs) / count
    covariance = math.fsum((a - mean_ours) * (b - mean_theirs) for a, b in zip(ours, theirs)) / (count - 1)
    variance_ours = math.fsum((a - mean_ours) ** 2 for a in ours) / (count - 1)
    variance_theirs = math.fsum((b - mean_theirs) ** 2 for b in theirs) / (count - 1)
    differences = [a - b for a, b in zip(ours, theirs)]
    mean_difference = math.fsum(differences) / count
    tracking_error = math.sqrt(
        math.fsum((d - mean_difference) ** 2 for d in differences) / (count - 1)) * math.sqrt(SESSIONS_PER_YEAR)

    result: dict[str, Any] = {name: None for name in VALUES}
    reasons: dict[str, str] = {}
    result["annualized_excess_return"] = mean_difference * SESSIONS_PER_YEAR
    result["tracking_error"] = tracking_error
    if tracking_error > 0:
        result["information_ratio"] = result["annualized_excess_return"] / tracking_error
    else:
        reasons["information_ratio"] = "no_tracking_error"
    if variance_theirs > 0:
        result["beta"] = covariance / variance_theirs
        if variance_ours > 0:
            result["correlation"] = covariance / math.sqrt(variance_ours * variance_theirs)
        else:
            reasons["correlation"] = "portfolio_flat"
    else:
        reasons["beta"] = reasons["correlation"] = "benchmark_flat"
    if result["beta"] is None:
        reasons["alpha"] = "benchmark_flat"
    elif risk_free_annual is None:
        reasons["alpha"] = "no_risk_free_rate"
    else:
        result["alpha"] = (mean_ours * SESSIONS_PER_YEAR - risk_free_annual
                           - result["beta"] * (mean_theirs * SESSIONS_PER_YEAR - risk_free_annual))
    return {**result, "sessions": len(levels), "reasons": reasons}


def equity_by_session(points: Any) -> dict[str, float]:
    """A run's equity at each session's close, keyed by ISO date, from ``(time, equity)`` points.

    The points are LEAN's Strategy Equity chart: Unix time in seconds, or in milliseconds when
    above 1e12. A session is the point's UTC date, and the last point of a date is its close.
    """
    from datetime import datetime, timezone

    by_session: dict[str, float] = {}
    for point in points or []:
        try:
            stamp, equity = float(point[0]), float(point[1])
            if not math.isfinite(equity):
                continue
            seconds = stamp / 1000.0 if stamp > 1e12 else stamp
            by_session[datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%d")] = equity
        except (TypeError, ValueError, IndexError, KeyError, OverflowError, OSError):
            continue
    return by_session


def run_benchmark_statistics(
    points: Any, benchmark_levels: Mapping[str, Any] | None, *, benchmark_return_known: bool = True,
) -> dict[str, Any]:
    """A run's statistics against one benchmark, with the reason when an input is missing.

    ``points`` are the run's Strategy Equity chart points (``equity_by_session``) and
    ``benchmark_levels`` the benchmark's daily level by ISO date. The platform holds no risk-free
    rate series, so none is passed on and alpha is unknown with that reason.
    """
    if not benchmark_return_known:
        return unknown_statistics("no_benchmark_return")
    if not benchmark_levels:
        return unknown_statistics("no_benchmark_series")
    equity = equity_by_session(points)
    if not equity:
        return unknown_statistics("no_daily_equity")
    return benchmark_statistics(equity, benchmark_levels)
