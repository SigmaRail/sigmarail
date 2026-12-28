"""Version 2 run costs: expressions over each fill (ADR 0046)."""

from __future__ import annotations

import pytest
from sigmarail_spec.run_costs import (
    FILL_FIELD_TITLES,
    CostEvaluationError,
    ExpressionCosts,
    RunCosts,
    RunCostsError,
    fill_fields,
    parse_run_costs,
)


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def mul(a, b):
    return {"type": "mul", "left": a, "right": b}


def div(a, b):
    return {"type": "div", "left": a, "right": b}


def add(a, b):
    return {"type": "add", "left": a, "right": b}


#: A square-root impact on participation, an SEC-style sell fee and a 1%-of-ADV fill limit.
IMPACT = add(lit(2), mul(lit(50), {"type": "pow", "base": div(mul(ref("fill", "ordered_quantity"), ref("fill", "price")),
                                                              ref("row", "adv20_dollar")), "exponent": lit(0.5)}))
SEC_FEE = {"type": "if", "when": {"type": "eq", "left": ref("fill", "side"), "right": lit("sell")},
           "then": mul(lit(0.0000278), ref("fill", "notional")), "otherwise": lit(0)}
ADV_LIMIT = mul(lit(0.01), ref("row", "avg_vol_20d"))
V2 = {"schema_version": 2, "max_fill_quantity": ADV_LIMIT, "slippage_bps": IMPACT,
      "commission": {"type": "max", "args": [lit(1), mul(lit(0.005), ref("fill", "quantity"))]}, "fees": SEC_FEE}
ROW = {"adv20_dollar": 1_000_000.0, "avg_vol_20d": 50_000.0}


def fill(costs, side="buy", quantity=1000, price=100.0, row=ROW):
    return costs.apply(symbol="AAA", side=side, opens=side == "buy", order_type="moo", session="open",
                       ordered_quantity=quantity, price=price, row=row)


def test_a_version_2_object_parses_round_trips_and_names_its_row_fields():
    costs = parse_run_costs(V2)
    assert isinstance(costs, ExpressionCosts)
    assert parse_run_costs(costs.to_json()) == costs
    assert costs.row_fields() == ["adv20_dollar", "avg_vol_20d"]
    described = costs.describe()
    assert described["schema_version"] == 2 and set(described["terms"]) == {"max_fill_quantity", "slippage_bps",
                                                                            "commission", "fees"}


def test_version_1_objects_are_unchanged():
    costs = parse_run_costs({"commission_per_share": 0.005, "commission_minimum": 1, "slippage_bps": 5})
    assert isinstance(costs, RunCosts) and "schema_version" not in costs.to_dict()


def test_each_term_changes_the_fill_as_its_expression_says():
    buy = fill(parse_run_costs(V2))
    # 1% of 50,000 shares of volume caps the 1,000-share order at 500.
    assert buy.quantity == 500
    # Impact: 2 + 50 × sqrt(1,000 × 100 ÷ 1,000,000) bps on the ordered size.
    bps = 2 + 50 * (0.1 ** 0.5)
    assert buy.slippage_bps == pytest.approx(bps) and buy.fill_price == pytest.approx(100 * (1 + bps / 1e4))
    assert (buy.commission, buy.fees) == (pytest.approx(2.5), 0.0)
    sell = fill(parse_run_costs(V2), side="sell", quantity=200)
    assert sell.quantity == 200 and sell.fill_price < 100
    assert sell.fees == pytest.approx(0.0000278 * 200 * 100)  # on the notional at the fill-model price


def test_an_unknown_or_negative_result_or_slippage_above_1000_bps_fails_naming_term_and_symbol():
    with pytest.raises(CostEvaluationError, match="max_fill_quantity for AAA"):
        fill(parse_run_costs(V2), row={"adv20_dollar": 1e6, "avg_vol_20d": None})
    negative = {**V2, "fees": lit(-1)}
    with pytest.raises(CostEvaluationError, match="fees for AAA"):
        fill(parse_run_costs(negative))
    wild = {**V2, "slippage_bps": lit(1500)}
    with pytest.raises(CostEvaluationError, match="slippage_bps for AAA gave 1500"):
        fill(parse_run_costs(wild))


def test_terms_read_only_their_fill_fields_rows_and_literals():
    with pytest.raises(RunCostsError, match="fill.fill_price"):
        parse_run_costs({**V2, "slippage_bps": ref("fill", "fill_price")})
    with pytest.raises(RunCostsError, match="param"):
        parse_run_costs({**V2, "fees": ref("param", "x")})
    with pytest.raises(RunCostsError, match="fees is required"):
        parse_run_costs({k: v for k, v in V2.items() if k != "fees"})
    with pytest.raises(RunCostsError, match="schema_version must be 2"):
        parse_run_costs({**V2, "schema_version": 3})
    assert [n for n, _, _ in fill_fields("max_fill_quantity")] == ["side", "opens", "order_type", "session",
                                                                  "ordered_quantity"]


def test_basis_rules_apply_to_cost_expressions():
    # Slippage in basis points can't be a price; a commission in dollars may come from raw prices.
    with pytest.raises(RunCostsError, match="slippage_bps gives a raw price"):
        parse_run_costs({**V2, "slippage_bps": ref("fill", "price")})
    with pytest.raises(RunCostsError, match="basis"):
        parse_run_costs({**V2, "fees": mul(ref("row", "close"), ref("fill", "fill_price"))})
    parse_run_costs({**V2, "commission": mul(lit(0.0001), mul(ref("fill", "fill_price"), ref("fill", "quantity")))})


#: 10 bps of slippage, a commission that reads the price after slippage, no fees or fill limit.
CAPPED = {"schema_version": 2, "max_fill_quantity": lit(1_000_000), "slippage_bps": lit(10),
          "commission": mul(lit(0.01), ref("fill", "fill_price")), "fees": lit(0)}


@pytest.mark.parametrize(("side", "price", "limit", "expected"), [
    ("buy", 99.95, 100.0, 100.0),    # 10 bps would fill at 100.04995; the limit caps the buy
    ("buy", 99.0, 100.0, 99.099),    # inside the limit, slippage applies in full
    ("sell", 100.05, 100.0, 100.0),  # 10 bps would fill at 99.94995; the sale gets its limit
    ("sell", 101.0, 100.0, 100.899),
])
def test_slippage_never_moves_a_limit_fill_past_its_limit(side, price, limit, expected):
    """ADR 0087: the cap comes before commission and fees, which read the capped fill_price."""
    capped = parse_run_costs(CAPPED).apply(symbol="AAA", side=side, opens=side == "buy", order_type="limit",
                                           session="day", ordered_quantity=100, price=price, row={}, limit=limit)
    assert capped.fill_price == pytest.approx(expected)
    assert capped.slippage_bps == 10  # recorded as evaluated, even when the cap binds
    assert capped.commission == pytest.approx(0.01 * expected)


def test_without_a_limit_the_fill_is_unchanged():
    costs = parse_run_costs(CAPPED)
    args = dict(symbol="AAA", side="buy", opens=True, order_type="moo", session="open", ordered_quantity=100,
                price=99.95, row={})
    assert costs.apply(**args) == costs.apply(**args, limit=None)
    assert costs.apply(**args).fill_price == pytest.approx(99.95 * 1.001)


def test_every_fill_field_has_a_title():
    """A new fill field needs a title, or a cost that reads it can't be put in words (#1557)."""
    assert list(FILL_FIELD_TITLES) == [name for name, _type, _basis in fill_fields("fees")]
