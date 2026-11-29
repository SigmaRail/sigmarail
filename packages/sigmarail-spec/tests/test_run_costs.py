import pytest

from sigmarail_spec.run_costs import RUN_COSTS_JSON_SCHEMA, RunCosts, RunCostsError, parse_run_costs

STATED = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5}


def test_parses_stated_costs():
    costs = parse_run_costs(STATED)
    assert costs == RunCosts(0.005, 1.0, 5.0)
    assert costs.slippage_fraction == pytest.approx(0.0005)


def test_zero_costs_are_a_stated_value():
    costs = parse_run_costs({"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0})
    assert costs.commission(1000) == 0
    assert costs.slippage_fraction == 0


def test_commission_applies_minimum_and_per_share():
    costs = parse_run_costs(STATED)
    assert costs.commission(10) == 1.0
    assert costs.commission(-1000) == pytest.approx(5.0)


def test_round_trips_through_json():
    costs = parse_run_costs(STATED)
    assert parse_run_costs(costs.to_json()) == costs


@pytest.mark.parametrize(
    "value, message",
    [
        (None, "must be an object"),
        ({}, "commission_per_share is required"),
        ({**STATED, "fee_bps": 1}, "unknown cost fields: fee_bps"),
        ({**STATED, "slippage_bps": -1}, "slippage_bps must be between 0"),
        ({**STATED, "slippage_bps": 5000}, "slippage_bps must be between 0"),
        ({**STATED, "commission_minimum": "1"}, "commission_minimum must be a number"),
        ({**STATED, "commission_per_share": True}, "commission_per_share must be a number"),
        ({**STATED, "commission_per_share": float("nan")}, "commission_per_share must be between 0"),
        ("{not json", "must be a JSON object"),
    ],
)
def test_rejects_missing_unknown_and_out_of_range(value, message):
    with pytest.raises(RunCostsError, match=message):
        parse_run_costs(value)


def test_reports_every_problem_at_once():
    with pytest.raises(RunCostsError) as excinfo:
        parse_run_costs({"slippage_bps": -1, "extra": 1})
    text = str(excinfo.value)
    for fragment in ("unknown cost fields: extra", "commission_per_share is required",
                     "commission_minimum is required", "slippage_bps must be between 0"):
        assert fragment in text


def test_json_schema_matches_fields():
    assert RUN_COSTS_JSON_SCHEMA["required"] == sorted(STATED)
    assert RUN_COSTS_JSON_SCHEMA["additionalProperties"] is False


def test_describe_reports_effective_model():
    described = parse_run_costs(STATED).describe()
    assert described["stated"] is True
    assert described["slippage_bps"] == 5.0
