"""The regime entry gate, transition weight and rank answers need no ``vera`` package (#1204).

The fake client stands in for the ClickHouse server: these tests are about the imports and the
answer built from the rows, with the ``date`` the driver returns, and not about the SQL.
"""

import json
import sys
from datetime import date
from types import SimpleNamespace

import pytest

GATE_COLUMNS = ("date", "effective_source", "daily_demote_streak", "distribution_count_25d", "ftd",
                "breadth_thrust", "effective_allocation_tier", "ma_stack_score")
#: Weekly with one demote day and four distribution days: rule 4's caution, in the descending zone.
GATE_ROW = (date(2026, 12, 23), "weekly", 1, 4, 0, 0, 100, 3)
ANSWERS = {
    "market_regime_signals_daily": (GATE_COLUMNS, [GATE_ROW]),
    "kb_mentions": (("channel", "entity_value", "evidence", "sentiment_label"), []),
    "screener_price_tech_daily": (("ticker", "overall_score", "minervini_score", "rs_rating"),
                                  [("AAA", 60.5, 5, 80), ("BBB", 70.25, 6, 90)]),
}


def _query(sql, parameters):
    columns, rows = next(answer for table, answer in ANSWERS.items() if f"FROM {table}" in sql)
    return SimpleNamespace(column_names=columns, result_rows=rows)


CLIENT = SimpleNamespace(query=_query)


@pytest.fixture(autouse=True)
def no_vera_package(monkeypatch):
    """Importing ``vera`` fails, and the modules behind the three tools are imported afresh."""
    for name in [name for name in sys.modules if name.startswith("vera.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "vera", None)
    for name in ("gate_tools", "narrative_tools", "risk_sizing"):
        monkeypatch.delitem(sys.modules, f"sigmarail.features.{name}", raising=False)


def test_the_entry_gate_answers_without_vera():
    from sigmarail.features.gate_tools import evaluate_entry_gate

    answer = json.loads(json.dumps(evaluate_entry_gate(CLIENT, as_of_date="2026-12-24")))

    assert (answer["gate"], answer["hit_rules"], answer["caution_rules"]) == (
        "caution", [], ["vera.rule.entry_gate.4"])
    assert (answer["constraints"]["new_entries"], answer["constraints"]["size_multiplier"]) == ("pilot_only", 0.5)
    assert (answer["as_of_date"], answer["row_date"]) == ("2026-12-24", "2026-12-23")
    assert answer["fields"] == {**dict(zip(GATE_COLUMNS[1:], GATE_ROW[1:])), "lookback_demote_dates": []}


def test_the_transition_weight_answers_without_vera():
    from sigmarail.features.narrative_tools import regime_transition_weight

    answer = json.loads(json.dumps(regime_transition_weight(CLIENT, as_of_date="2026-12-24", base_weight=0.5)))

    # The descending zone without agreeing commentary takes a tenth off: 0.5 * 0.9.
    assert (answer["weight"], answer["adjusted"], answer["direction"]) == (0.45, True, "descending")
    assert answer["convergence_verdict"] == "insufficient_coverage"


def test_the_ranking_answers_without_vera():
    from sigmarail.features.narrative_tools import rank_candidates_for_selection

    answer = json.loads(json.dumps(
        rank_candidates_for_selection(CLIENT, passing_tickers=["aaa", "BBB"], as_of_date="2026-12-24")))

    assert answer["gate"]["gate"] == "caution"
    assert [(row["ticker"], row["rank_score"]) for row in answer["ranked"]] == [("BBB", 70.25), ("AAA", 60.5)]
