"""Strategy-stage evidence must observe the LEAN loop without changing targets."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sigmarail_lab.runtime.qc_sigmarail_screener_framework import (
    SigmaRailScreenerExecutionModel,
)
from sigmarail_lab.runtime.store_backed_loop import (
    fill_session_minutes_before,
    fill_session_time_rule_kind,
    run_store_backed_rebalance,
)


class _Symbol:
    def __init__(self, value: str):
        self.Value = value


class _Target:
    def __init__(self, ticker: str, quantity: int):
        self.Symbol = _Symbol(ticker)
        self.Quantity = quantity


def test_store_loop_records_stages_and_preserves_returned_targets() -> None:
    session = date(2026, 11, 19)
    algorithm = SimpleNamespace(
        Time=SimpleNamespace(date=lambda: session),
        _decision_universe_rows={"AAPL": {"rs_rating": 95, "close": 210.0}},
        _strategy_content_hash="a" * 64,
        Portfolio=SimpleNamespace(items=list),
    )
    insight = SimpleNamespace(
        Symbol=_Symbol("AAPL"), Direction="Up", Confidence=0.8,
        Magnitude=0.05, Weight=0.1, Period="timedelta(days=1)",
    )
    alpha = MagicMock()
    alpha.Update.return_value = [insight]
    target = _Target("AAPL", 10)
    portfolio = MagicMock()
    portfolio.CreateTargets.return_value = [target]
    risk = MagicMock()
    risk.ManageRisk.return_value = []
    execution = MagicMock()

    result = run_store_backed_rebalance(algorithm, alpha, portfolio, risk, execution)

    assert result == [target]
    assert [event["stage"] for event in algorithm._strategy_decision_events] == [
        "universe", "alpha", "portfolio", "risk", "execution",
    ]
    assert all(event["strategy_content_hash"] == "a" * 64 for event in algorithm._strategy_decision_events)
    assert all(event["as_of"] == "2026-11-18" for event in algorithm._strategy_decision_events)
    assert algorithm._strategy_decision_events[-1]["outcome"] == "target passed to execution model"
    execution.Execute.assert_called_once_with(algorithm, [target])


@pytest.mark.parametrize(
    ("session", "rule_kind", "minutes"),
    [("moo", "before_market_open", 30), ("moc", "before_market_close", 10)],
)
def test_execution_schedule_requires_and_uses_explicit_fill_session(
    session: str, rule_kind: str, minutes: int
) -> None:
    assert fill_session_time_rule_kind(session) == rule_kind
    assert fill_session_minutes_before(session) == minutes


@pytest.mark.parametrize("session", [None, "", "next_bar"])
def test_execution_schedule_rejects_missing_or_unknown_fill_session(
    session: str | None,
) -> None:
    with pytest.raises(ValueError, match="fill_session must be explicitly set"):
        fill_session_time_rule_kind(session)
    with pytest.raises(ValueError, match="fill_session must be explicitly set"):
        fill_session_minutes_before(session)


def test_execution_model_requires_an_explicit_valid_fill_session() -> None:
    with pytest.raises(TypeError, match="fill_session"):
        SigmaRailScreenerExecutionModel(object())
    with pytest.raises(ValueError, match="fill_session must be explicitly set"):
        SigmaRailScreenerExecutionModel(object(), fill_session="")
    model = SigmaRailScreenerExecutionModel(object(), fill_session="moc")
    assert model._fill_session == "moc"
