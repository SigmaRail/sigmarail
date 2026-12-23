"""A run's statistics against its benchmark, on hand-worked daily series (#1379)."""

import math

import pytest

from sigmarail.features.benchmark_statistics import (
    REASONS, benchmark_statistics, reason_text, run_benchmark_statistics, session_equity,
)

DAYS = ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05"]
# Daily returns: portfolio +10%, -10%, +10%; benchmark +5%, -5%, +5%. The portfolio moves twice as far.
PORTFOLIO = dict(zip(DAYS, [100.0, 110.0, 99.0, 108.9]))
BENCHMARK = dict(zip(DAYS, [100.0, 105.0, 99.75, 104.7375]))


def test_statistics_from_daily_returns_match_the_hand_worked_values():
    result = benchmark_statistics(PORTFOLIO, BENCHMARK, risk_free_annual=0.04)

    assert result["sessions"] == 4
    assert result["beta"] == pytest.approx(2.0)
    assert result["correlation"] == pytest.approx(1.0)
    # Differences +5%, -5%, +5%: mean 0.05 / 3, times 252.
    assert result["annualized_excess_return"] == pytest.approx(4.2)
    # Sample variance of the differences is 0.02 / 6; times 252 is 0.84.
    assert result["tracking_error"] == pytest.approx(math.sqrt(0.84))
    assert result["information_ratio"] == pytest.approx(math.sqrt(21))
    # 8.4 - 0.04 - 2 x (4.2 - 0.04).
    assert result["alpha"] == pytest.approx(0.04)
    assert result["reasons"] == {}


def test_alpha_is_unknown_without_a_risk_free_rate_and_is_not_the_return_above_the_benchmark():
    result = benchmark_statistics(PORTFOLIO, BENCHMARK)

    assert result["alpha"] is None
    assert result["reasons"] == {"alpha": "no_risk_free_rate"}
    assert reason_text(result) == {"alpha": "SigmaRail holds no risk-free rate, so alpha can't be calculated."}
    assert result["beta"] == pytest.approx(2.0)
    assert result["annualized_excess_return"] == pytest.approx(4.2)


def test_fewer_than_three_matching_sessions_is_unknown_not_zero():
    # Three portfolio sessions, but the benchmark has a value on only two of them.
    benchmark = {DAYS[0]: 100.0, DAYS[2]: 99.75}
    result = benchmark_statistics({day: PORTFOLIO[day] for day in DAYS[:3]}, benchmark, risk_free_annual=0.04)

    assert result["sessions"] == 2
    for name in ("alpha", "beta", "correlation", "annualized_excess_return", "tracking_error", "information_ratio"):
        assert result[name] is None
        assert result["reasons"][name] == "too_few_sessions"
    assert reason_text(result)["beta"] == REASONS["too_few_sessions"]


def test_only_sessions_both_series_have_are_compared():
    # Without 06-03 the returns are -1% and +10% against -0.25% and +5%.
    portfolio = {day: PORTFOLIO[day] for day in DAYS if day != "2025-06-03"}
    result = benchmark_statistics(portfolio, BENCHMARK)

    assert result["sessions"] == 3
    # Two return pairs lie on one line, so beta is its slope: 0.11 / 0.0525.
    assert result["beta"] == pytest.approx(0.11 / 0.0525)
    assert result["annualized_excess_return"] == pytest.approx((0.09 / 2 - 0.0475 / 2) * 252)


def test_a_flat_benchmark_leaves_beta_correlation_and_alpha_unknown():
    result = benchmark_statistics(PORTFOLIO, dict.fromkeys(DAYS, 100.0), risk_free_annual=0.04)

    assert (result["beta"], result["correlation"], result["alpha"]) == (None, None, None)
    assert result["reasons"] == {"beta": "benchmark_flat", "correlation": "benchmark_flat", "alpha": "benchmark_flat"}
    # Still known: the portfolio's mean daily return 0.1 / 3 times 252.
    assert result["annualized_excess_return"] == pytest.approx(8.4)


def test_matching_the_benchmark_every_session_leaves_the_ratio_unknown():
    result = benchmark_statistics(BENCHMARK, BENCHMARK)

    assert result["tracking_error"] == 0.0
    assert result["annualized_excess_return"] == 0.0
    assert result["information_ratio"] is None
    assert result["reasons"]["information_ratio"] == "no_tracking_error"
    assert result["beta"] == pytest.approx(1.0)


def _levels(returns, start=100.0):
    levels = [start]
    for value in returns:
        levels.append(levels[-1] * (1.0 + value))
    return dict(zip(FIVE_DAYS, levels))


FIVE_DAYS = ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05", "2025-06-06"]
# 1% a session. In floating point the fourth level is 103.03010000000002, so the daily returns
# differ in their last digits.
ONE_PERCENT_A_SESSION = dict(zip(FIVE_DAYS, [100 * 1.01 ** session for session in range(5)]))


def test_a_constant_gap_to_the_benchmark_is_no_tracking_error_despite_rounding():
    """The portfolio returns the benchmark's return + 0.001 every session. The differences are
    equal in exact arithmetic; in floating point their deviation is about 1e-17, which gave an
    information ratio of about 1e14."""
    benchmark = [0.02, -0.02, 0.04, -0.01]
    result = benchmark_statistics(_levels([b + 0.001 for b in benchmark]), _levels(benchmark))

    assert result["tracking_error"] == 0.0
    assert result["information_ratio"] is None
    assert result["reasons"]["information_ratio"] == "no_tracking_error"
    assert reason_text(result)["information_ratio"] == (
        "The portfolio's daily return differed from the benchmark's by the same amount every "
        "session, so the tracking error is 0 and the information ratio can't be calculated.")
    # 0.001 a session times 252.
    assert result["annualized_excess_return"] == pytest.approx(0.252)
    assert result["beta"] == pytest.approx(1.0)


def test_a_benchmark_growing_the_same_every_session_has_no_beta_despite_rounding():
    """The benchmark's returns differ only by rounding: the variance is about 1e-34, which gave
    a beta of about 1e14."""
    portfolio = [0.02, -0.02, 0.04, -0.01]
    result = benchmark_statistics(_levels(portfolio), ONE_PERCENT_A_SESSION, risk_free_annual=0.04)

    assert (result["beta"], result["correlation"], result["alpha"]) == (None, None, None)
    assert result["reasons"] == {"beta": "benchmark_flat", "correlation": "benchmark_flat", "alpha": "benchmark_flat"}
    assert reason_text(result)["beta"] == (
        "The benchmark's daily return was the same every session, so beta, correlation and alpha "
        "can't be calculated.")
    # Mean difference (0.03 / 4 - 0.01) times 252.
    assert result["annualized_excess_return"] == pytest.approx(-0.63)
    assert result["information_ratio"] is not None


def test_a_portfolio_growing_the_same_every_session_has_no_correlation_despite_rounding():
    result = benchmark_statistics(ONE_PERCENT_A_SESSION, _levels([0.02, -0.02, 0.04, -0.01]))

    assert result["correlation"] is None
    assert result["reasons"]["correlation"] == "portfolio_flat"


def test_a_small_but_real_tracking_error_is_still_served():
    """Differences of 3, 1, 3 and 1 millionths: mean 2e-6, sample deviation 1e-6 x sqrt(4 / 3).
    The ratio is 2 x 252 / (sqrt(4 / 3) x sqrt(252)) = sqrt(756)."""
    benchmark = [0.01, -0.01, 0.01, -0.01]
    gaps = [3e-6, 1e-6, 3e-6, 1e-6]
    result = benchmark_statistics(_levels([b + g for b, g in zip(benchmark, gaps)]), _levels(benchmark))

    assert result["reasons"] == {"alpha": "no_risk_free_rate"}
    assert result["annualized_excess_return"] == pytest.approx(5.04e-4, rel=1e-6)
    assert result["tracking_error"] == pytest.approx(math.sqrt(3.36e-10), rel=1e-6)
    assert result["information_ratio"] == pytest.approx(math.sqrt(756), rel=1e-6)


def test_session_equity_reads_the_runs_own_record_of_each_session():
    record = {"sessions": [
        {"session": "2025-06-02", "cash": 5.0, "equity": 100000.0},
        {"session": "2025-06-03", "cash": 5.0, "equity": "110000.5"},  # a report reads numbers as text
        {"session": "2025-06-04", "cash": 5.0},                          # recorded before equity was kept
        {"session": "2025-06-05", "equity": 0.0},                        # no return can be taken from 0
    ]}

    assert session_equity(record) == {"2025-06-02": 100000.0, "2025-06-03": 110000.5}
    assert session_equity({"sessions": [{"session": "2025-06-02"}]}) == {}
    assert session_equity(None) == {}


def test_a_run_with_no_recorded_session_equity_is_unknown_and_says_so():
    result = run_benchmark_statistics({}, BENCHMARK)

    assert result["beta"] is None and result["sessions"] == 0
    assert reason_text(result)["beta"] == (
        "The run recorded no daily portfolio values, so there are no daily returns to compare.")
