"""v3 state services (ADR 0012) and the allocation step (ADR 0013), without LEAN."""

from datetime import date

import pytest

from sigmarail_lab.v3.allocation import AllocationConfig, AllocationError, Desired, allocate, target_shares
from sigmarail_lab.v3.state import StateBook, StateError

LIT = lambda v: {"type": "lit", "value": v}  # noqa: E731
SPY_ALLOCATION = {
    "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "ticker"}, "direction": "asc"}],
    "max_positions": LIT(1), "max_weight": LIT(0.95), "max_exposure": LIT(0.95),
    "cash_buffer": LIT(0), "overflow": "skip",
}


def _rows(**rs):
    return {s: {("row", "ticker"): s, ("row", "rs_rating"): r} for s, r in rs.items()}


def test_spy_reference_case_1_state_and_allocation():
    cfg = AllocationConfig.from_json(SPY_ALLOCATION)
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2))  # D0 completed: close 500
    book.mark("SPY", 500.0)
    ns = book.namespaces("SPY", max_positions=1)
    assert ns[("pos", "is_open")] is False and ns[("order", "is_pending")] is False

    result = allocate(cfg, desired={"SPY": Desired(weight=0.95)}, holdings={}, rows=_rows(SPY=0), params={})
    assert result.targets == {"SPY": 0.95}
    qty = target_shares(result.targets["SPY"], equity=book.equity(), price=book.last_prices["SPY"])
    assert qty == 190

    book.begin_session(date(2025, 1, 3))  # D1
    book.order_submitted("SPY", qty)
    assert book.namespaces("SPY", max_positions=1)[("order", "is_pending")] is True
    book.fill("SPY", 190, 502.00)
    book.mark("SPY", 505.00)
    assert book.cash == pytest.approx(4_620.00, abs=0.005)
    assert book.equity() == pytest.approx(100_570.00, abs=0.005)
    ns = book.namespaces("SPY", max_positions=1)
    assert ns[("pos", "is_open")] is True and ns[("pos", "days_held")] == 0
    assert ns[("acct", "slots_free")] == 0

    book.begin_session(date(2025, 1, 6)); book.mark("SPY", 504.00)  # noqa: E702
    assert book.equity() == pytest.approx(100_380.00, abs=0.005)
    book.begin_session(date(2025, 1, 7)); book.mark("SPY", 508.00)  # noqa: E702
    assert book.equity() == pytest.approx(101_140.00, abs=0.005)
    assert book.namespaces("SPY", max_positions=1)[("pos", "days_held")] == 2


def test_spy_reference_case_2_reject_then_retry():
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2)); book.mark("SPY", 500.0)  # noqa: E702
    book.begin_session(date(2025, 1, 3))
    book.order_submitted("SPY", 190)
    book.order_rejected("SPY")
    ns = book.namespaces("SPY", max_positions=1)
    assert ns[("order", "last_status")] == "rejected" and ns[("order", "is_pending")] is False
    assert ns[("order", "days_since_reject")] == 0
    book.mark("SPY", 505.00)
    assert book.cash == 100_000.00
    qty = target_shares(0.95, equity=book.equity(), price=book.last_prices["SPY"])
    assert qty == 188
    book.begin_session(date(2025, 1, 6))
    book.order_submitted("SPY", qty)
    book.fill("SPY", qty, 506.00)
    book.mark("SPY", 504.00)
    assert book.cash == pytest.approx(4_872.00, abs=0.005)
    assert book.equity() == pytest.approx(99_624.00, abs=0.005)
    book.begin_session(date(2025, 1, 7)); book.mark("SPY", 508.00)  # noqa: E702
    assert book.equity() == pytest.approx(100_376.00, abs=0.005)


def test_dividend_credits_cash_and_buys_nothing():
    book = StateBook(cash=1_000.0)
    book.begin_session(date(2025, 1, 2))
    book.order_submitted("SPY", 2); book.fill("SPY", 2, 100.0); book.mark("SPY", 100.0)  # noqa: E702
    assert book.dividend("SPY", 1.5) == 3.0
    assert book.cash == pytest.approx(803.0)
    assert book.positions["SPY"].quantity == 2


def test_split_rescales_quantity_prices_and_stops():
    book = StateBook(cash=0.0)
    book.begin_session(date(2025, 1, 2))
    book.order_submitted("X", 10); book.fill("X", 10, 100.0); book.mark("X", 110.0)  # noqa: E702
    book.set_stop("X", 90.0)
    value = book.position_value()
    book.split("X", 2)
    p = book.positions["X"]
    assert (p.quantity, p.entry_price, p.last_price, p.stop, p.initial_stop) == (20, 50.0, 55.0, 45.0, 45.0)
    assert book.position_value() == pytest.approx(value)


def test_full_close_records_exit_and_r_multiple():
    book = StateBook(cash=10_000.0)
    book.begin_session(date(2025, 1, 2))
    book.order_submitted("X", 10); book.fill("X", 10, 100.0); book.mark("X", 110.0)  # noqa: E702
    assert book.namespaces("X", max_positions=None)[("pos", "r")] is None  # no initial stop: unknown
    book.set_stop("X", 95.0)
    assert book.namespaces("X", max_positions=None)[("pos", "r")] == pytest.approx(2.0)
    book.begin_session(date(2025, 1, 3))
    book.order_submitted("X", -10); book.fill("X", -10, 112.0)  # noqa: E702
    ns = book.namespaces("X", max_positions=None)
    assert ns[("pos", "is_open")] is False and ns[("sym", "exit_count")] == 1 and ns[("sym", "days_since_exit")] == 0
    with pytest.raises(StateError):
        book.fill("X", -1, 100.0)


def test_allocation_orders_by_expression_then_ticker_and_caps_positions():
    cfg = AllocationConfig.from_json({**SPY_ALLOCATION, "max_positions": LIT(2), "max_weight": LIT(0.5),
                                      "max_exposure": LIT(1.0),
                                      "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "rs_rating"}, "direction": "desc"}]})
    desired = {s: Desired(weight=0.4) for s in ("AAA", "BBB", "CCC")}
    r = allocate(cfg, desired=desired, holdings={}, rows=_rows(AAA=80, BBB=90, CCC=90), params={})
    assert r.targets == {"BBB": 0.4, "CCC": 0.4}
    assert [d.status for d in r.decisions if d.symbol == "AAA"] == ["skipped"]


def test_overflow_skip_stops_at_first_misfit_and_scale_shrinks():
    base = {**SPY_ALLOCATION, "max_positions": LIT(5), "max_weight": LIT(0.5), "max_exposure": LIT(0.9)}
    desired = {"A": Desired(weight=0.5), "B": Desired(weight=0.5), "C": Desired(weight=0.1)}
    skip = allocate(AllocationConfig.from_json(base), desired=desired, holdings={}, rows=_rows(A=0, B=0, C=0), params={})
    assert skip.targets == {"A": 0.5}
    scale = allocate(AllocationConfig.from_json({**base, "overflow": "scale"}), desired=desired, holdings={},
                     rows=_rows(A=0, B=0, C=0), params={})
    assert sum(scale.targets.values()) == pytest.approx(0.9)
    assert scale.targets["A"] == pytest.approx(0.5 * 0.9 / 1.1)


def test_holdings_come_first_and_exits_free_room():
    cfg = AllocationConfig.from_json({**SPY_ALLOCATION, "max_positions": LIT(1), "max_weight": LIT(0.95)})
    kept = allocate(cfg, desired={"NEW": Desired(weight=0.95)}, holdings={"OLD": 0.9}, rows=_rows(NEW=0), params={})
    assert kept.targets == {} and [d.status for d in kept.decisions] == ["kept", "skipped"]
    swapped = allocate(cfg, desired={"OLD": Desired(exit=True), "NEW": Desired(weight=0.95)}, holdings={"OLD": 0.9},
                       rows=_rows(NEW=0), params={})
    assert swapped.targets == {"OLD": 0.0, "NEW": 0.95}


def test_limits_are_parameter_expressions_and_required():
    cfg = AllocationConfig.from_json({**SPY_ALLOCATION, "max_weight": {"type": "ref", "ns": "param", "field": "w"}})
    r = allocate(cfg, desired={"SPY": Desired(weight=0.95)}, holdings={}, rows=_rows(SPY=0), params={("param", "w"): 0.5})
    assert r.targets == {"SPY": 0.5}
    with pytest.raises(AllocationError, match="missing cash_buffer"):
        AllocationConfig.from_json({k: v for k, v in SPY_ALLOCATION.items() if k != "cash_buffer"})
    with pytest.raises(AllocationError, match="did not evaluate"):
        allocate(cfg, desired={}, holdings={}, rows={}, params={("param", "w"): None})


def test_entry_setup_comes_from_the_opening_order_and_clears_on_close():
    """ADR 0040: the opening fill takes the entry order's setup; adds keep it; a full close clears it."""
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2)); book.mark("AAA", 50.0)  # noqa: E702
    assert book.namespaces("AAA", max_positions=None)[("pos", "entry_setup")] is None
    book.order_submitted("AAA", 100, entry_setup="breakout")
    book.fill("AAA", 60, 50.0)  # partial: opens the position
    book.fill("AAA", 40, 51.0)
    assert book.namespaces("AAA", max_positions=None)[("pos", "entry_setup")] == "breakout"
    book.begin_session(date(2025, 1, 3))
    book.order_submitted("AAA", 50, entry_setup="pullback")  # an add keeps the entry setup
    book.fill("AAA", 50, 52.0)
    assert book.positions["AAA"].entry_setup == "breakout"
    book.order_submitted("AAA", -150)
    book.fill("AAA", -150, 53.0)
    assert book.namespaces("AAA", max_positions=None)[("pos", "entry_setup")] is None
    # A rejected entry leaves no setup behind for a later fill.
    book.order_submitted("AAA", 10, entry_setup="breakout")
    book.order_rejected("AAA")
    book.fill("AAA", 10, 53.0)
    assert book.positions["AAA"].entry_setup is None
