"""A run's statistics against its benchmark, on hand-worked daily series (#1379)."""

import math

import pytest

from sigmarail.features.benchmark_statistics import REASONS, benchmark_statistics, reason_text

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
    assert reason_text(result) == {"alpha": "SigmaRail holds no risk-free rate series, so alpha can't be calculated."}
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
