"""Run reports state the effective cost model, or warn that none was stated."""

from sigmarail.features.backtest_report import _run_costs, _validity_warnings
from sigmarail_spec.run_costs import parse_run_costs

STATED = parse_run_costs({"commission_per_share": 0.005, "commission_minimum": 1, "slippage_bps": 5}).describe()


def _codes(costs):
    warnings = _validity_warnings({}, [], {"status": "available"}, {"status": "reconciled"},
                                  {"exact_reproduction_available": True}, costs)
    return {w["code"] for w in warnings}


def test_reports_stated_costs_from_the_ledger():
    assert _run_costs({"costs": STATED}) == STATED
    assert "costs_unstated" not in _codes(_run_costs({"costs": STATED}))


def test_runs_without_a_cost_model_are_flagged():
    for ledger in (None, {}, {"costs": None}, {"costs": {"commission_minimum": 1}}):
        costs = _run_costs(ledger)
        assert costs["stated"] is False
        assert "costs_unstated" in _codes(costs)
