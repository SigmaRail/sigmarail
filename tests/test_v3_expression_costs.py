"""Expression run costs in the capture, the LEAN harness and the report (ADR 0046).

``AlgorithmImports`` is stubbed: the harness's cost step runs here on stand-in LEAN objects.
"""

from __future__ import annotations

import importlib
import sys
import types

import pytest
from sigmarail_spec.run_costs import parse_run_costs

from sigmarail.features.backtest_report import v3_cost_totals


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


V2 = {"schema_version": 2,
      "max_fill_quantity": {"type": "mul", "left": lit(0.01), "right": ref("row", "avg_vol_20d")},
      "slippage_bps": lit(10),
      "commission": lit(1),
      "fees": {"type": "if", "when": {"type": "eq", "left": ref("fill", "side"), "right": lit("sell")},
               "then": {"type": "mul", "left": lit(0.0000278), "right": ref("fill", "notional")}, "otherwise": lit(0)}}


# ----- capture ---------------------------------------------------------------------------------


class _Screener:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def query(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        wanted = {d.isoformat() for d in parameters["dates"]}
        out = [(d, t, *values) for (d, t), values in sorted(self.rows.items())
               if d in wanted and t in parameters["tickers"]]
        return types.SimpleNamespace(result_rows=out)


def test_the_capture_holds_the_row_fields_costs_read_for_each_dates_symbols():
    from sigmarail.v3_capture import cost_rows

    screener = _Screener({("2025-06-02", "AAA"): (50_000,), ("2025-06-02", "BBB"): (9,), ("2025-06-03", "AAA"): (60_000,)})
    rows = cost_rows({"2025-06-02": ["AAA"], "2025-06-03": ["AAA", "CCC"]}, ["avg_vol_20d"], client=screener)
    # BBB isn't traded on 06-02; CCC has no screener row on 06-03, so its fields are unknown.
    assert rows == {"2025-06-02": {"AAA": {"avg_vol_20d": 50_000.0}}, "2025-06-03": {"AAA": {"avg_vol_20d": 60_000.0}}}
    assert len(screener.calls) == 1
    with pytest.raises(ValueError, match="lacks: nope"):
        cost_rows({"2025-06-02": ["AAA"]}, ["nope"], client=screener)


# ----- harness -------------------------------------------------------------------------------


@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")

    class _Base:
        def __init__(self, *args, **kwargs):
            pass

    stub.QCAlgorithm = _Base
    stub.FeeModel = _Base
    stub.OrderStatus = types.SimpleNamespace(New=0, Submitted=1, UpdateSubmitted=2, CancelPending=3,
                                             PartiallyFilled=4, Filled=5, Canceled=6, Invalid=7)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _algorithm(harness, costs):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._package = types.SimpleNamespace(
        run_spec=types.SimpleNamespace(costs=parse_run_costs(costs)),
        capture={"cost_fields": ["avg_vol_20d"], "cost_rows": {"2025-06-02": {"AAA": {"avg_vol_20d": 50_000.0}}}})
    algorithm._last_data_through = "2025-06-02"
    algorithm._orders = {5: {"order_type": "moo"}}
    algorithm._ticker_of = lambda symbol: "AAA"
    algorithm.UtcTime = "now"
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(FillQuantity=0, FillPrice=0.0, Status="open")
    harness.OrderFee = type("OrderFee", (), {"Zero": 0, "__init__": lambda self, cash: setattr(self, "Value", cash)})
    harness.CashAmount = lambda amount, currency: types.SimpleNamespace(Amount=amount, Currency=currency)
    return algorithm


def _fill(algorithm, quantity, price=100.0):
    event = types.SimpleNamespace(FillQuantity=quantity, FillPrice=price, Status=5)
    order = types.SimpleNamespace(Id=5, Quantity=quantity)
    return algorithm._with_costs(types.SimpleNamespace(Symbol="sym-AAA"), order, event)


def test_a_fill_is_capped_slipped_and_charged_as_the_expressions_say(harness):
    algorithm = _algorithm(harness, V2)
    buy = _fill(algorithm, 1000)
    # 1% of 50,000 shares caps it at 500; the rest expires (partial); 10 bps against the buy.
    assert (buy.FillQuantity, buy.Status, buy.FillPrice) == (500, 4, pytest.approx(100.1))
    assert algorithm._fee_for(5) == pytest.approx(1.0)
    # The event carries the fee itself: LEAN's market fill may have asked the fee model earlier.
    assert (buy.OrderFee.Value.Amount, buy.OrderFee.Value.Currency) == (pytest.approx(1.0), "USD")
    sell = _fill(algorithm, -200)
    assert (sell.FillQuantity, sell.Status, sell.FillPrice) == (-200, 5, pytest.approx(99.9))
    assert algorithm._fee_for(5) == pytest.approx(1.0 + 0.0000278 * 200 * 100)


@pytest.mark.parametrize(("quantity", "limit", "fill_model_price", "expected"), [
    (100, 100.0, 99.95, 100.0),    # 10 bps on a 99.95 buy would be 100.05; the limit caps it
    (100, 100.0, 99.0, 99.099),    # inside the limit, slippage stays
    (-100, 100.0, 100.05, 100.0),  # a sell gets at least its limit
])
def test_expression_slippage_never_moves_a_limit_fill_past_its_limit(harness, quantity, limit, fill_model_price,
                                                                      expected):
    """ADR 0087 rules 2 and 4: the cap comes before commission and fees, which read fill_price."""
    algorithm = _algorithm(harness, {**V2, "max_fill_quantity": lit(1_000_000)})
    algorithm._orders = {5: {"order_type": "limit_day"}}
    event = types.SimpleNamespace(FillQuantity=quantity, FillPrice=fill_model_price, Status=5)
    order = types.SimpleNamespace(Id=5, Quantity=quantity, LimitPrice=limit)
    filled = algorithm._with_costs(types.SimpleNamespace(Symbol="sym-AAA"), order, event)
    assert filled.FillPrice == pytest.approx(expected)
    costs = algorithm._fill_costs[5]
    assert costs["slippage_bps"] == 10
    assert costs["slippage"] == pytest.approx(abs(expected - fill_model_price) * abs(quantity))


def test_a_stop_capped_at_the_held_shares_is_charged_for_those_shares_only(harness):
    """#763 review: the fill model caps a protective stop at the 60 shares still held after a
    limit sold 40; expression costs size the fill from that cap, not the stop's 100."""
    algorithm = _algorithm(harness, {**V2, "max_fill_quantity": lit(1_000_000)})
    algorithm._orders = {5: {"order_type": harness.PROTECTIVE_STOP}}
    event = types.SimpleNamespace(FillQuantity=-60, FillPrice=95.0, Status=4)
    order = types.SimpleNamespace(Id=5, Quantity=-100, LimitPrice=None)
    filled = algorithm._with_costs(types.SimpleNamespace(Symbol="sym-AAA"), order, event)
    assert (filled.FillQuantity, filled.Status) == (-60, 4)
    assert filled.FillPrice == pytest.approx(95.0 * (1 - 10 / 10_000))
    assert algorithm._fee_for(5) == pytest.approx(1.0 + 0.0000278 * 60 * 95.0)  # notional of 60, not 100


def test_a_failing_cost_stops_the_run_with_a_partial_artifact_naming_term_and_symbol(harness, monkeypatch):
    algorithm = _algorithm(harness, {**V2, "fees": lit(-1)})
    written = []
    monkeypatch.setattr(algorithm, "_write_sessions_artifact", lambda failure=None: written.append(failure))
    algorithm.Time = __import__("datetime").datetime(2025, 6, 3, 16, 0)
    with pytest.raises(Exception, match="fees for AAA"):
        _fill(algorithm, 100)
    assert "fees for AAA" in written[0]["error"]


def test_version_1_costs_leave_the_fill_to_lean(harness):
    algorithm = _algorithm(harness, {"commission_per_share": 0.005, "commission_minimum": 1, "slippage_bps": 5})
    event = _fill(algorithm, 1000)
    assert (event.FillQuantity, event.FillPrice, event.Status) == (1000, 100.0, 5)


# ----- report --------------------------------------------------------------------------------


def test_the_report_totals_each_term_and_counts_partial_orders():
    orders = [
        {"order_id": 1, "symbol": "AAA", "quantity": 1000, "status": "canceled",
         "events": [{"fill_quantity": 500, "costs": {"slippage": 50.0, "commission": 1.0, "fees": 0.0}}]},
        {"order_id": 2, "symbol": "AAA", "quantity": -500, "status": "filled",
         "events": [{"fill_quantity": -500, "costs": {"slippage": 50.0, "commission": 1.0, "fees": 1.39}}]},
    ]
    assert v3_cost_totals({"orders": orders}) == {"fills": 2, "slippage": 100.0, "commission": 2.0,
                                                  "fees": pytest.approx(1.39), "partial_orders": 1}
    assert v3_cost_totals({"orders": [{"events": [{"fill_quantity": 1}]}]}) is None


def test_a_cost_term_a_fill_left_out_is_unknown_and_a_recorded_zero_is_zero():
    """#1486: a missing term is never added as 0; a recorded 0.0 is a number."""
    def run(*costs):
        return {"orders": [{"order_id": i, "symbol": "AAA", "quantity": 100, "status": "filled",
                            "events": [{"fill_quantity": 100, **({} if c is None else {"costs": c})}]}
                           for i, c in enumerate(costs)]}

    recorded_zero = v3_cost_totals(run({"slippage": 50.0, "commission": 1.0, "fees": 0.0},
                                       {"slippage": 25.0, "commission": 1.0, "fees": 0.0}))
    assert recorded_zero == {"fills": 2, "slippage": 75.0, "commission": 2.0, "fees": 0.0, "partial_orders": 0}

    # One fill left fees out: fees aren't known; the terms every fill recorded still total.
    missing_term = v3_cost_totals(run({"slippage": 50.0, "commission": 1.0, "fees": 0.0},
                                      {"slippage": 25.0, "commission": 1.0}))
    assert missing_term == {"fills": 2, "slippage": 75.0, "commission": 2.0, "fees": None, "partial_orders": 0}

    # One fill recorded no costs at all: no term's total is known.
    missing_block = v3_cost_totals(run({"slippage": 50.0, "commission": 1.0, "fees": 0.0}, None))
    assert missing_block == {"fills": 1, "slippage": None, "commission": None, "fees": None, "partial_orders": 0}


COSTS = {"slippage": 50.0, "commission": 1.0, "fees": 1.39}


def _charged(order_id, costs=COSTS):
    """A fill the fill model made: an order type, and the costs block when the run recorded one."""
    event = {"fee": 2.39, "fill_price": 41.25, "fill_quantity": 100, "message": "", "status": "filled"}
    return {"order_id": order_id, "symbol": "AAA", "order_type": "market", "quantity": 100, "status": "filled",
            "events": [event if costs is None else {**event, "costs": costs}]}


def _delisting_sale(order_id, order_type=None, **event):
    """The engine's sale of a delisted holding, as a stored run records it: no costs block."""
    return {"order_id": order_id, "symbol": "BBB", "order_type": order_type, "quantity": -697, "status": "filled",
            "tag": "Liquidate from delisting",
            "events": [{"fee": 0.0, "fill_price": 67.58, "fill_quantity": -697,
                        "message": "Liquidate from delisting", "status": "filled", **event}]}


UNKNOWN = {"slippage": None, "commission": None, "fees": None}


def test_a_delisting_sale_is_a_fill_charged_zero():
    """#1486, ADR 0046 rule 5 as amended: the engine's sale of a delisted symbol has no costs
    block and is charged 0, so the other fills' totals stand and it counts as a fill."""
    totals = v3_cost_totals({"orders": [_charged(1), _charged(2), _delisting_sale(3)]})
    assert totals == {"fills": 3, "slippage": 100.0, "commission": 2.0, "fees": pytest.approx(2.78),
                      "partial_orders": 0}

    # An order that carries no order_type key at all is the same sale.
    untyped = _delisting_sale(3)
    del untyped["order_type"]
    assert v3_cost_totals({"orders": [_charged(1), untyped]}) == {
        "fills": 2, "slippage": 50.0, "commission": 1.0, "fees": 1.39, "partial_orders": 0}

    # A run whose only fills are delisting sales cost nothing.
    assert v3_cost_totals({"orders": [_delisting_sale(1), _delisting_sale(2)]}) == {
        "fills": 2, "slippage": 0.0, "commission": 0.0, "fees": 0.0, "partial_orders": 0}


@pytest.mark.parametrize("sale", [
    pytest.param(_delisting_sale(2, order_type="market"), id="an order type"),
    pytest.param(_delisting_sale(2, fee=1.0), id="a fee charged"),
    pytest.param(_delisting_sale(2, fee=None), id="no fee recorded"),
    pytest.param({**_delisting_sale(2), "events": [{"fill_price": 67.58, "fill_quantity": -697,
                                                    "message": "Liquidate from delisting", "status": "filled"}]},
                 id="no fee key"),
    pytest.param(_delisting_sale(2, fee=False), id="a bool fee"),
    pytest.param(_delisting_sale(2, message="Liquidate from delisting: BBB"), id="a longer message"),
    pytest.param(_delisting_sale(2, message="Margin call. Liquidate from delisting"), id="the text inside a message"),
    pytest.param(_delisting_sale(2, message="Margin Call"), id="a margin-call sale"),
])
def test_only_the_exact_delisting_sale_is_charged_zero(sale):
    """Anything short of the engine's own delisting sale is a fill whose costs weren't recorded."""
    assert v3_cost_totals({"orders": [_charged(1), sale]}) == {"fills": 1, **UNKNOWN, "partial_orders": 0}


def test_delisting_sales_do_not_give_a_run_without_recorded_costs_a_total():
    """A run from before per-fill costs were recorded has no totals; its delisting sales don't
    turn the other fills' unknown costs into $0.00."""
    assert v3_cost_totals({"orders": [_charged(1, costs=None), _delisting_sale(2)]}) is None
    assert v3_cost_totals({"orders": [_charged(1, costs=None)]}) is None


def test_a_capped_order_takes_no_second_fill_before_it_expires(harness):
    """#242's first LEAN run: LEAN offered the capped market order again the same session, and a
    second capped fill took it past its ordered quantity."""
    algorithm = _algorithm(harness, V2)
    first = _fill(algorithm, 1000)
    algorithm._orders[5]["fill_quantity"] = first.FillQuantity  # OnOrderEvent records the fill
    again = _fill(algorithm, 1000)
    assert (first.FillQuantity, again.FillQuantity) == (500, 0)


def test_a_limit_that_allows_no_shares_fills_nothing(harness):
    algorithm = _algorithm(harness, {**V2, "max_fill_quantity": lit(0)})
    assert _fill(algorithm, 1000).FillQuantity == 0


def test_a_paper_deployment_reads_its_cost_rows_from_the_date_files(harness):
    """ADR 0099 rule 2: live, the cost rows come from each session's capture file, not the package."""
    from sigmarail_lab.v3.runtime import Capture

    algorithm = _algorithm(harness, V2)
    algorithm._paper = True
    algorithm._package.capture = {}  # a paper package's capture holds no dates
    algorithm._runtime = types.SimpleNamespace(capture=Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"], "members": {},
        "cost_fields": ["avg_vol_20d"], "cost_rows": {"2025-06-02": {"AAA": {"avg_vol_20d": 50_000.0}}}}))
    buy = _fill(algorithm, 1000)
    assert buy.FillQuantity == 500  # 1% of the file's 50,000 shares


def test_a_backtest_fills_the_same_from_cost_rows_kept_on_disk(harness):
    """Issue #1331: a long run's cost rows stay in its package file."""
    from sigmarail_lab.v3.session_rows import SessionRows

    [cost_rows] = SessionRows.spool(1)
    cost_rows.add("2025-06-02", {"AAA": {"avg_vol_20d": 50_000.0}})
    algorithm = _algorithm(harness, V2)
    algorithm._package.capture["cost_rows"] = cost_rows
    buy = _fill(algorithm, 1000)
    assert (buy.FillQuantity, buy.Status, buy.FillPrice) == (500, 4, pytest.approx(100.1))
    assert algorithm._fee_for(5) == pytest.approx(1.0)
