"""The market regime answers can be written as JSON (#1512).

The fake client stands in for the ClickHouse server: these tests are about the answer built from
a row, with the ``date`` the driver returns, and not about the SQL.
"""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from sigmarail.features.platform_tools import explain_regime_allocation, get_market_regime

DAILY = {"date": date(2026, 12, 23), "spy_close": 512.5, "allocation_tier": "full"}
DAILY_TEXT = {"date": "2026-12-23", "spy_close": 512.5, "allocation_tier": "full"}
COMPOSED = {"policy_name": "steady", "ticker": "SPY", "date": date(2026, 12, 23), "frac": 0.75}
COMPOSED_TEXT = {"policy_name": "steady", "ticker": "SPY", "date": "2026-12-23", "frac": 0.75}
HINT = "Set policy_name for regime_composed_daily explainability."


@pytest.fixture(autouse=True)
def no_policy_from_the_environment(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_REGIME_POLICY_NAME", raising=False)


def _client(row):
    """A client whose every query returns ``row``, or no rows for None."""
    answer = SimpleNamespace(column_names=tuple(row or ()), result_rows=[tuple(row.values())] if row else [])
    return SimpleNamespace(query=lambda sql, parameters: answer)


@pytest.mark.parametrize(("row", "regime"), [(DAILY, DAILY_TEXT), (None, None)])
def test_the_market_regime_answer_is_json_with_its_date_as_text(row, regime):
    answer = get_market_regime(_client(row), date="2026-12-23")
    assert json.loads(json.dumps(answer)) == {
        "date": "2026-12-23", "regime": regime, "source_table": "market_regime_signals_daily"}


@pytest.mark.parametrize(("row", "composed"), [(COMPOSED, COMPOSED_TEXT), (None, None)])
def test_the_allocation_answer_with_a_policy_is_json_with_its_date_as_text(row, composed):
    answer = explain_regime_allocation(_client(row), date="2026-12-23", policy_name="steady")
    assert json.loads(json.dumps(answer)) == {
        "date": "2026-12-23", "ticker": "SPY", "policy_name": "steady", "composed": composed,
        "source": "regime_composed_daily"}


@pytest.mark.parametrize(("row", "regime"), [(DAILY, DAILY_TEXT), (None, None)])
def test_the_allocation_answer_without_a_policy_is_json_with_its_date_as_text(row, regime):
    answer = explain_regime_allocation(_client(row), date="2026-12-23")
    assert json.loads(json.dumps(answer)) == {
        "date": "2026-12-23", "ticker": "SPY", "daily_regime": regime, "v3_daily": regime,
        "source": "market_regime_signals_daily", "hint": HINT}
