"""Paper orders in the LEAN harness fill from the session's minutes only (ADR 0150 rule 3, #1579).

``AlgorithmImports`` is stubbed, so LEAN's own dispatch, settlement and buying-power check aren't
exercised here. The session is 2025-06-04, 09:30 to 16:00 in New York (UTC-4).
"""

from __future__ import annotations

import types
from datetime import datetime, timedelta, timezone

import pytest
from sigmarail_spec.run_costs import parse_run_costs

from sigmarail_lab.v3.decision import Bar as DailyBar
from sigmarail_lab.v3.decision import OrderIntent
from tests.test_v3_lean_harness_unpriced import PREVIOUS, _algorithm, harness  # noqa: F401
from tests.v3_fake_broker import FakeBroker

OPEN = datetime(2025, 6, 4, 13, 30, tzinfo=timezone.utc)
CLOSE = datetime(2025, 6, 4, 20, 0, tzinfo=timezone.utc)
V1 = {"slippage_bps": 10, "commission_per_share": 0.0, "commission_minimum": 1.0}


class _Asset:
    """A security none of whose own prices may be read."""

    Symbol = "sym-AAA"

    def __getattr__(self, name):
        raise AssertionError(f"a paper fill read LEAN's {name}")


class _LeanFills:
    """LEAN's equity fill model: every one of its own rules refuses."""

    def _own(self, asset, order):
        raise AssertionError("LEAN's own rule filled an order")

    MarketFill = MarketOnOpenFill = MarketOnCloseFill = LimitFill = StopMarketFill = StopLimitFill = _own
    LimitIfTouchedFill = TrailingStopFill = _own


def _stubs(harness):  # noqa: F811
    harness.EquityFillModel = _LeanFills
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(
        OrderId=order.Id, Symbol=order.Symbol, Status=None, FillQuantity=0, FillPrice=0.0, Message="",
        OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)))
    harness.OrderFee = type("OrderFee", (), {"Zero": 0, "__init__": lambda self, cash: setattr(self, "Value", cash)})
    harness.CashAmount = lambda amount, currency: types.SimpleNamespace(Amount=amount, Currency=currency)


@pytest.fixture
def paper(harness):  # noqa: F811
    """A paper algorithm holding 10 AAA, its clock at 09:00 New York."""
    _stubs(harness)
    algorithm = _algorithm(harness, {})
    algorithm._paper = True
    algorithm._package = types.SimpleNamespace(run_spec=types.SimpleNamespace(costs=None))
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    algorithm._count_record_bytes = algorithm._uncount_record_bytes = lambda *items: None
    algorithm._append_paper_index = lambda line: None
    algorithm._write_engine_status = lambda force=False: None
    algorithm.LiveMode = False
    algorithm.held = 10
    algorithm.Portfolio = type("P", (), {
        "__getitem__": lambda self, symbol: types.SimpleNamespace(Quantity=algorithm.held)})()
    algorithm.model = harness._daily_fill_model(algorithm)
    algorithm.lean = {}
    return algorithm


def _clock(algorithm, minute, second=0):
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 30) + timedelta(minutes=minute, seconds=second)
    algorithm.Time = algorithm.UtcTime - timedelta(hours=4)


def _minutes(algorithm, *prices, first=0):
    bars = [types.SimpleNamespace(ticker="AAA", start=OPEN + timedelta(minutes=first + i),
                                  end=OPEN + timedelta(minutes=first + i + 1), open=o, high=h, low=low, close=c)
            for i, (o, h, low, c) in enumerate(prices)]
    algorithm._session_minutes().add(bars, session_open=OPEN, session_close=CLOSE)


def _place(algorithm, order_id, order_type, quantity, stop=None, limit=None):
    algorithm._orders[order_id] = {
        **algorithm._new_order_record(order_id, OrderIntent("AAA", quantity, order_type, stop=stop, limit=limit),
                                      datetime(2025, 6, 4).date()),
        "stop": stop, "limit": limit, "order_type": order_type}
    algorithm.lean[order_id] = types.SimpleNamespace(Id=order_id, Symbol="sym-AAA", Quantity=quantity, Status=1,
                                                     StopPrice=stop, LimitPrice=limit, Tag="")


METHOD = {"moo": "MarketOnOpenFill", "market": "MarketFill", "moc": "MarketOnCloseFill", "limit_day": "LimitFill",
          "stop_day": "StopMarketFill", "protective_stop": "StopMarketFill", "stop_limit_day": "StopLimitFill"}


def _scan(algorithm, handle=True):
    """LEAN's scan: each open order offered in id order, its fill in the holdings at once and,
    unless ``handle`` is false, in our record."""
    out = []
    for order_id, order in sorted(algorithm.lean.items()):
        if order.Status == 3:
            continue
        event = getattr(algorithm.model, METHOD[algorithm._orders[order_id]["order_type"]])(_Asset(), order)
        if event.FillQuantity:
            algorithm.held += event.FillQuantity
            order.Status = event.Status
            out.append((order_id, event.FillQuantity, round(event.FillPrice, 6)))
            if handle:
                algorithm._handle_order_event(event)
    return out


MINUTE = (100, 104, 96, 101)


@pytest.mark.parametrize(("order_type", "quantity", "prices", "price"), [
    ("moo", 5, {}, 100), ("market", 5, {}, 100), ("limit_day", 5, {"limit": 98.0}, 98.0),
    ("stop_day", 5, {"stop": 103.0}, 103.0), ("stop_limit_day", 5, {"stop": 103.0, "limit": 103.5}, 103.0),
    ("protective_stop", -5, {"stop": 97.0}, 97.0), ("moc", 5, {}, 101),
])
def test_each_order_type_fills_once_at_its_minutes_price(paper, order_type, quantity, prices, price):
    _place(paper, 1, order_type, quantity, **prices)
    first = 389 if order_type == "moc" else 0
    _clock(paper, first)
    assert _scan(paper) == []  # no minute yet, and LEAN's own data isn't read
    _minutes(paper, MINUTE, first=first)
    _clock(paper, first + 1, 5)
    assert _scan(paper, handle=False) == [(1, quantity, price)]
    paper.lean[1].Status = 1  # offered again before our record shows the fill
    _minutes(paper, MINUTE, first=first + 1)
    assert _scan(paper) == []


def test_a_paper_fill_is_timed_at_the_end_of_its_minute(paper):
    _place(paper, 1, "moo", 5)
    _minutes(paper, MINUTE, first=2)
    _clock(paper, 4, 7)
    _scan(paper)
    (event,) = paper._orders[1]["events"]
    assert (event["time"], event["processed_at"]) == ("2025-06-04T09:33:00", "2025-06-04T09:34:07")
    assert paper._fills_since_decision[0].session.isoformat() == "2025-06-04"


@pytest.mark.parametrize("zoned", [True, False])
@pytest.mark.parametrize(("utc_open", "hours"), [
    (datetime(2025, 7, 1, 13, 30), 4), (datetime(2025, 1, 15, 14, 30), 5)])
def test_a_fills_time_is_new_yorks_whichever_form_leans_utc_clock_has(paper, utc_open, hours, zoned):
    """LEAN's ``Time`` has no zone; its ``UtcTime`` may have one, and the two can't be subtracted then."""
    def clock(**after):
        now = utc_open + timedelta(**after)
        paper.Time = now - timedelta(hours=hours)
        paper.UtcTime = now.replace(tzinfo=timezone.utc) if zoned else now

    clock(minutes=-30)
    _place(paper, 1, "moo", 5)
    start = utc_open.replace(tzinfo=timezone.utc)
    paper._session_minutes().add(
        [types.SimpleNamespace(ticker="AAA", start=start, end=start + timedelta(minutes=1), open=100, high=104, low=96,
                               close=101)], session_open=start, session_close=start + timedelta(minutes=390))
    clock(minutes=1, seconds=7)
    assert _scan(paper) == [(1, 5, 100)]
    (event,) = paper._orders[1]["events"]
    day = utc_open.date().isoformat()
    assert (event["time"], event["processed_at"]) == (f"{day}T09:31:00", f"{day}T09:31:07")


def test_a_stop_placed_partway_through_a_minute_waits_for_a_later_one(paper):
    _clock(paper, 10, 20)
    _place(paper, 1, "protective_stop", -10, stop=97.0)
    assert paper._orders[1]["placed_at"] == "2025-06-04T13:40:20+00:00"
    _minutes(paper, (100, 101, 90, 100), (100, 101, 99, 100), first=10)
    assert _scan(paper) == []
    _minutes(paper, (99, 100, 96, 98), first=12)
    assert _scan(paper) == [(1, -10, 97.0)]


def test_two_minutes_stored_between_scans_are_judged_in_order(paper):
    _place(paper, 1, "protective_stop", -10, stop=97.0)
    _place(paper, 2, "limit_day", -10, limit=105.0)
    # The limit is reached in the first minute and the stop in the second. LEAN offers the stop first.
    _minutes(paper, (100, 106, 99, 100), (100, 101, 95, 96))
    assert _scan(paper) == [(2, -10, 105.0)]
    assert _scan(paper) == []
    assert paper.held == 0


def test_a_minute_that_reaches_the_stop_and_the_limit_fills_the_stop_and_says_it_is_assumed(paper):
    _place(paper, 1, "limit_day", -4, limit=105.0)
    _place(paper, 2, "protective_stop", -6, stop=97.0)
    _minutes(paper, (100, 106, 95, 100))
    assert _scan(paper) == [(2, -6, 97.0)]
    assert paper._orders[2]["assumed_fill"] is True
    assert _scan(paper) == []  # not in the same minute
    _minutes(paper, (100, 106, 99, 100), first=1)
    assert _scan(paper) == [(1, -4, 105.0)]
    assert "assumed_fill" not in paper._orders[1]


@pytest.mark.parametrize("order_type", ["moo", "market", "limit_day", "moc"])
def test_a_stop_and_a_sale_on_one_day_sell_the_shares_once(paper, order_type):
    _place(paper, 1, "protective_stop", -10, stop=97.0)
    _place(paper, 2, order_type, -10, limit=99.0 if order_type == "limit_day" else None)
    _minutes(paper, (98, 98.5, 95, 96), (100, 101, 99, 100))
    paper._session_minutes().end()
    # Our records don't show the first fill yet: LEAN's holdings do.
    assert _scan(paper, handle=False) == [(1, -10, 97.0)]
    assert _scan(paper, handle=False) == []
    assert paper.held == 0


def test_a_sale_larger_than_the_shares_held_sells_what_is_held(paper):
    paper.held = 4
    _place(paper, 1, "moo", -10)
    _minutes(paper, MINUTE)
    assert _scan(paper) == [(1, -4, 100)]
    assert paper._orders[1]["status"] == "partially_filled"


def test_an_order_with_no_record_or_whose_cancel_was_asked_fills_nothing(paper):
    _minutes(paper, MINUTE)
    unknown = types.SimpleNamespace(Id=9, Symbol="sym-AAA", Quantity=5, Status=1)
    assert paper.model.MarketFill(_Asset(), unknown).FillQuantity == 0
    _place(paper, 1, "moo", 5)
    paper._orders[1]["cancel_requested"] = True
    assert _scan(paper) == []


@pytest.mark.parametrize("status", [5, 8])
def test_an_order_lean_has_cancelled_or_is_cancelling_fills_nothing(paper, status):
    _place(paper, 1, "moo", 5)
    _minutes(paper, MINUTE)
    paper.lean[1].Status = status
    assert paper._orders[1]["status"] == "pending"  # our record doesn't show it yet
    assert _scan(paper) == []


def test_another_tickers_stop_does_not_hold_back_a_sell_limit(paper):
    _place(paper, 1, "limit_day", -10, limit=105.0)
    _place(paper, 2, "protective_stop", -10, stop=97.0)
    paper._orders[2]["symbol"] = "BBB"
    del paper.lean[2]
    _minutes(paper, (100, 106, 95, 100))  # reaches both prices, but the stop guards BBB
    assert _scan(paper) == [(1, -10, 105.0)]


def test_a_buy_limit_does_not_hold_back_the_tickers_stop(paper):
    _place(paper, 1, "protective_stop", -10, stop=97.0)
    _place(paper, 2, "limit_day", 5, limit=98.0)
    _minutes(paper, (100, 101, 95, 96))
    assert _scan(paper) == [(1, -10, 97.0), (2, 5, 98.0)]


def _lit(value):
    return {"type": "lit", "value": value}


def _fill_limit(algorithm, shares):
    """Costs that only cap each fill at ``shares``."""
    costs = {"schema_version": 2, "slippage_bps": _lit(0), "commission": _lit(0), "fees": _lit(0),
             "max_fill_quantity": _lit(shares)}
    algorithm._package = types.SimpleNamespace(run_spec=types.SimpleNamespace(costs=parse_run_costs(costs)))
    algorithm._runtime = types.SimpleNamespace(capture=types.SimpleNamespace(cost_row=lambda date, ticker: {}))
    algorithm._ticker_of = lambda symbol: "AAA"


@pytest.mark.parametrize("recorded", [True, False])
@pytest.mark.parametrize("ordered", [10, 6])
def test_a_stop_cut_by_the_fill_limit_sells_once_and_its_rest_expires(paper, ordered, recorded):
    _fill_limit(paper, 4)
    _place(paper, 1, "protective_stop", -ordered, stop=50.0)
    _minutes(paper, (51, 51, 49, 49.5), first=46)
    assert _scan(paper, handle=recorded) == [(1, -4, 50.0)]
    _minutes(paper, (49, 49.5, 48, 48.5), (48, 49, 47, 48), first=47)
    # Not even while our record doesn't show the first fill yet.
    assert _scan(paper, handle=recorded) == []
    assert _scan(paper, handle=recorded) == []
    assert (paper.held, paper.lean[1].Status) == (6, 2)  # 2: partially filled


@pytest.mark.parametrize("status", ["partially_filled", "pending"])  # a confirmed change sets "pending" again
def test_an_order_whose_record_shows_a_fill_is_done_whatever_minutes_it_was_offered(paper, status):
    _place(paper, 1, "protective_stop", -10, stop=97.0)
    paper._orders[1].update(status=status, fill_quantity=-4)
    _minutes(paper, MINUTE)
    assert _scan(paper) == []


def test_a_sell_limit_does_not_wait_for_a_stop_that_has_filled(paper):
    _fill_limit(paper, 4)
    _place(paper, 1, "limit_day", -10, limit=105.0)
    _place(paper, 2, "protective_stop", -10, stop=97.0)
    _minutes(paper, (100, 101, 96, 98))
    assert _scan(paper) == [(2, -4, 97.0)]
    _minutes(paper, (100, 106, 95, 100), first=1)  # reaches both prices
    assert _scan(paper) == [(1, -4, 105.0)]


def test_slippage_never_takes_a_limit_order_past_its_limit(paper):
    paper._package = types.SimpleNamespace(run_spec=types.SimpleNamespace(costs=parse_run_costs(V1)))
    _place(paper, 1, "limit_day", 5, limit=98.0)
    _place(paper, 2, "limit_day", -10, limit=103.0)
    _minutes(paper, MINUTE)
    # 10 basis points would buy at 98.098 and sell at 102.897.
    assert _scan(paper) == [(1, 5, 98.0), (2, -10, 103.0)]


def test_a_sale_at_the_close_takes_the_last_minute_that_traded_once_the_session_is_over(paper):
    _place(paper, 1, "moc", -10)
    _minutes(paper, MINUTE, first=386)  # the last trade was in the minute from 15:56
    assert _scan(paper) == []
    paper._session_minutes().end()
    assert _scan(paper) == [(1, -10, 101)]


def test_version_1_slippage_is_a_fraction_of_the_minutes_price(paper):
    paper._package = types.SimpleNamespace(run_spec=types.SimpleNamespace(costs=parse_run_costs(V1)))
    _place(paper, 1, "moo", 5)
    _place(paper, 2, "protective_stop", -10, stop=97.0)
    _minutes(paper, MINUTE)
    # 10 basis points: 100 + 0.1 to buy, 97 - 0.097 to sell.
    assert _scan(paper) == [(1, 5, 100.1), (2, -10, 96.903)]
    assert paper._orders[1]["events"][0]["costs"] == {
        "slippage_bps": 10.0, "slippage": pytest.approx(0.5), "commission": 1.0, "fees": 0.0}


def test_an_order_at_the_open_that_its_fill_limit_gives_no_shares_is_not_offered_again(paper):
    rows = {"avg_vol_20d": 0.0}
    costs = {"schema_version": 2, "slippage_bps": _lit(0), "commission": _lit(0), "fees": _lit(0),
             "max_fill_quantity": {"type": "mul", "left": _lit(0.01),
                                   "right": {"type": "ref", "ns": "row", "field": "avg_vol_20d"}}}
    paper._package = types.SimpleNamespace(run_spec=types.SimpleNamespace(costs=parse_run_costs(costs)))
    paper._runtime = types.SimpleNamespace(capture=types.SimpleNamespace(cost_row=lambda date, ticker: rows))
    paper._ticker_of = lambda symbol: "AAA"
    _place(paper, 1, "moo", 5)
    _minutes(paper, MINUTE)
    assert _scan(paper) == []
    rows["avg_vol_20d"] = 1e6  # room for the whole order, one minute later
    _minutes(paper, MINUTE, first=1)
    assert _scan(paper) == []


def test_a_canceled_stop_limit_records_why_it_did_not_fill(paper):
    _place(paper, 1, "stop_limit_day", 5, stop=102.0, limit=103.0)
    _minutes(paper, (100, 101, 99, 100))
    assert _scan(paper) == []
    paper._handle_order_event(types.SimpleNamespace(
        OrderId=1, Symbol="sym-AAA", Status=5, FillQuantity=0, FillPrice=0.0, Message="",
        OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0))))
    assert paper._orders[1]["unfilled"] == {
        "session": "2025-06-04", "outcome": "never_triggered", "reason": "the high 101 stayed below the stop 102",
        "open": 100.0, "high": 101.0, "stop": 102.0, "limit": 103.0}


# ----- the live protection's stop --------------------------------------------------------------------


@pytest.fixture
def desk(harness):  # noqa: F811
    _stubs(harness)
    algorithm = _algorithm(harness, {"AAA": DailyBar(PREVIOUS, 50.0, 51.0, 49.0, 50.0, 1e5)})
    algorithm.LiveMode = algorithm._paper = True
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 40, 20)
    algorithm._count_record_bytes = algorithm._uncount_record_bytes = lambda *items: None
    algorithm.broker = FakeBroker(algorithm, harness, held={"AAA": 10}, first_id=20)
    return harness._LeanDesk(algorithm)


def test_the_protections_stop_records_when_it_was_placed_and_when_its_price_changed(desk):
    algorithm = desk.algorithm
    order_id = desk.place_stop("AAA", 10, 45.0, "c1")
    record = algorithm._orders[order_id]
    assert record["placed_at"] == "2025-06-04T13:40:20+00:00"

    algorithm.UtcTime = datetime(2025, 6, 4, 13, 50, 5)
    desk.asked[order_id] = (-8, 45.0)
    desk.confirmed(order_id, 8, 45.0, "t")  # a smaller size at the same price
    assert (record["quantity"], record["placed_at"]) == (-8, "2025-06-04T13:40:20+00:00")

    desk.asked[order_id] = (-8, 47.0)
    desk.confirmed(order_id, 8, 47.0, "t")
    assert (record["stop"], record["placed_at"]) == (47.0, "2025-06-04T13:50:05+00:00")


# ----- settlement, and the backtest ------------------------------------------------------------------


def _initialized(harness, algorithm):  # noqa: F811
    harness.ConstantSlippageModel = lambda fraction: ("slippage", fraction)
    harness.DataNormalizationMode = types.SimpleNamespace(Raw="raw")
    calls = []

    class Security:
        def __getattr__(self, name):
            return lambda value: calls.append((name, value))

    harness._security_initializer_for(parse_run_costs(V1), algorithm)(Security())
    return calls


@pytest.mark.parametrize("model", ["next trading day", "at once"])
def test_paper_settles_as_leans_brokerage_model_says_for_the_account(paper, harness, model):  # noqa: F811
    paper.BrokerageModel = types.SimpleNamespace(GetSettlementModel=lambda security: model)
    assert [value for name, value in _initialized(harness, paper) if name == "SetSettlementModel"] == [model]


def test_a_backtest_sets_no_settlement_model_and_keeps_its_own_fill_model(harness):  # noqa: F811
    _stubs(harness)
    algorithm = _algorithm(harness, {})
    algorithm._paper = False
    calls = _initialized(harness, algorithm)
    assert [name for name, _ in calls] == [
        "SetLeverage", "SetDataNormalizationMode", "SetFeeModel", "SetSlippageModel", "SetFillModel"]
    assert type(calls[-1][1]).__name__ == "SigmaRailDailyFillModel"
    record = algorithm._new_order_record(1, OrderIntent("AAA", 5, "moo"), datetime(2025, 6, 4).date())
    assert "placed_at" not in record
