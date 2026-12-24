"""v3 state services (ADR 0012) and the allocation step (ADR 0013), without LEAN."""

from datetime import date

import pytest

from sigmarail_lab.v3.allocation import AllocationConfig, AllocationError, Desired, allocate
from sigmarail_lab.v3.decision import whole_shares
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
    qty = whole_shares(result.targets["SPY"], book.equity(), book.last_prices["SPY"])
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
    qty = whole_shares(0.95, book.equity(), book.last_prices["SPY"])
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


# --- ADR 0044: entries and increases ----------------------------------------------------------

def _entries(book, symbol="AAA"):
    ns = book.namespaces(symbol, max_positions=None)
    return tuple(ns[("pos", f)] for f in ("entry_count", "first_entry_price", "last_entry_price",
                                          "sessions_since_entry", "last_entry_setup"))


def test_an_entry_is_one_order_at_its_average_fill_price():
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2)); book.mark("AAA", 50.0)  # noqa: E702
    assert _entries(book) == (None, None, None, None, None)
    book.order_submitted("AAA", 100, entry_setup="breakout")
    book.fill("AAA", 60, 50.0)  # partial fills of one order: one entry at their average
    book.fill("AAA", 40, 51.0)
    assert _entries(book) == (1, pytest.approx(50.4), pytest.approx(50.4), 0, "breakout")
    book.begin_session(date(2025, 1, 3)); book.mark("AAA", 52.0)  # noqa: E702
    assert _entries(book)[3] == 1
    book.order_submitted("AAA", 50, entry_setup="add")
    book.fill("AAA", 20, 52.0)
    book.fill("AAA", 30, 53.0)
    # The add is the latest entry; the first entry and pos.entry_setup stay; entry_price is the average cost.
    assert _entries(book) == (2, pytest.approx(50.4), pytest.approx(52.6), 0, "add")
    assert book.positions["AAA"].entry_setup == "breakout"
    assert book.positions["AAA"].entry_price == pytest.approx((50.4 * 100 + 52.6 * 50) / 150)


def test_trims_keep_the_entries_a_split_rescales_them_and_a_full_close_clears_them():
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2)); book.mark("AAA", 50.0)  # noqa: E702
    book.order_submitted("AAA", 100, entry_setup="breakout"); book.fill("AAA", 100, 50.0)  # noqa: E702
    book.order_submitted("AAA", 50, entry_setup="add"); book.fill("AAA", 50, 60.0)  # noqa: E702
    book.order_submitted("AAA", -30); book.fill("AAA", -30, 61.0)  # noqa: E702
    assert _entries(book) == (2, 50.0, 60.0, 0, "add")
    book.split("AAA", 2.0)
    assert _entries(book)[:3] == (2, 25.0, 30.0)
    book.order_submitted("AAA", -240); book.fill("AAA", -240, 31.0)  # noqa: E702
    assert _entries(book) == (None, None, None, None, None)
    book.order_submitted("AAA", 10, entry_setup="pullback"); book.fill("AAA", 10, 32.0)  # noqa: E702
    assert _entries(book) == (1, 32.0, 32.0, 0, "pullback")


def test_a_position_without_recorded_entries_reads_as_one_entry_and_an_add_counts_from_it():
    from sigmarail_lab.v3.state import Position

    book = StateBook(cash=10_000.0)
    book.begin_session(date(2025, 1, 2))
    # Adopted from the broker: no entries recorded.
    book.positions["AAA"] = Position(quantity=10, entry_price=40.0, entry_date=date(2025, 1, 2), entry_session=1,
                                     last_price=40.0, highest_price=40.0, lowest_price=40.0, entry_setup="legacy")
    book.begin_session(date(2025, 1, 3)); book.begin_session(date(2025, 1, 6))  # noqa: E702
    assert _entries(book) == (1, 40.0, 40.0, 2, "legacy")
    book.order_submitted("AAA", 10)  # an add with no insight behind it: unknown setup
    book.fill("AAA", 10, 44.0)
    assert _entries(book) == (2, 40.0, 44.0, 0, None)


def _pyramid_cfg(**limits):
    return AllocationConfig.from_json({**SPY_ALLOCATION, "max_positions": LIT(2), "max_weight": LIT(0.4),
                                       "max_exposure": LIT(0.9), "cash_buffer": LIT(0.05),
                                       "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "rs_rating"},
                                                     "direction": "desc"}], **limits})


def test_an_increase_comes_with_holdings_before_new_candidates_inside_the_limits():
    # Room is min(0.9, 1 - 0.05) = 0.9. Holdings use 0.6; OLD's increase to 0.4 takes 0.1 first,
    # though NEW ranks higher, and NEW's 0.3 no longer fits the 0.2 left.
    desired = {"OLD": Desired(weight=0.4), "NEW": Desired(weight=0.3)}
    r = allocate(_pyramid_cfg(max_positions=LIT(3)), desired=desired, holdings={"OLD": 0.3, "KEEP": 0.3},
                 rows=_rows(OLD=50, NEW=99, KEEP=0), params={})
    assert r.targets == {"OLD": pytest.approx(0.4)}
    assert [(d.symbol, d.status) for d in r.decisions] == [("KEEP", "kept"), ("OLD", "increased"), ("NEW", "skipped")]
    assert "room 0.2" in r.decisions[-1].reason
    # An increase needs no position slot: with both slots held it still applies.
    full = allocate(_pyramid_cfg(), desired=desired, holdings={"OLD": 0.3, "KEEP": 0.3},
                    rows=_rows(OLD=50, NEW=99, KEEP=0), params={})
    assert full.targets == {"OLD": pytest.approx(0.4)} and "max_positions" in full.decisions[-1].reason


def test_an_increase_is_capped_by_max_weight_and_the_room_left_and_ordered_like_candidates():
    r = allocate(_pyramid_cfg(), desired={"A": Desired(weight=0.6), "B": Desired(weight=0.4)},
                 holdings={"A": 0.3, "B": 0.3, "C": 0.2}, rows=_rows(A=10, B=90, C=0), params={})
    # B ranks first and fits (0.3 -> 0.4); A is capped at max_weight 0.4, then by the room: 0.9 - 0.9 = 0.
    assert r.targets == {"B": pytest.approx(0.4), "A": pytest.approx(0.3)}
    by_symbol = {d.symbol: d for d in r.decisions}
    assert (by_symbol["B"].status, by_symbol["B"].held, by_symbol["B"].requested) == ("increased", 0.3, 0.4)
    assert (by_symbol["A"].status, by_symbol["A"].held, by_symbol["A"].requested) == ("capped_room", 0.3, 0.6)
    # A lower target is a plain retarget and frees room.
    lower = allocate(_pyramid_cfg(), desired={"A": Desired(weight=0.1)}, holdings={"A": 0.3}, rows=_rows(A=0), params={})
    assert lower.targets == {"A": 0.1} and lower.decisions[0].status == "retargeted"


def test_a_holding_already_above_the_room_keeps_its_weight_and_adds_nothing():
    # Prices lifted the holdings to 0.95 of equity; room is 0.9. An add finds no room: the
    # holding stays at its current weight, neither added to nor sold down.
    r = allocate(_pyramid_cfg(max_positions=LIT(3)), desired={"A": Desired(weight=0.4)},
                 holdings={"A": 0.35, "B": 0.6}, rows=_rows(A=0, B=0), params={})
    (a,) = [d for d in r.decisions if d.symbol == "A"]
    assert (a.status, a.weight, a.held, a.requested) == ("capped_room", 0.35, 0.35, 0.4)
    assert r.targets == {"A": 0.35}


def test_an_increase_reduced_only_by_max_weight_is_an_increase():
    r = allocate(_pyramid_cfg(), desired={"A": Desired(weight=0.7)}, holdings={"A": 0.2}, rows=_rows(A=0), params={})
    (a,) = r.decisions
    assert (a.status, a.weight, a.held, a.requested) == ("increased", 0.4, 0.2, 0.7)
    assert "capped to max_weight 0.4" in a.reason


def test_a_lower_target_for_a_holding_above_max_weight_is_not_cut_to_max_weight():
    """#638: allocation doesn't reduce holdings (ADR 0013, 0045 rule 3). A holding that drifted to
    0.5, above max_weight 0.4, whose rule asks for 0.45 gets 0.45: the reduction the rule asked
    for, not a cut to 0.4 that no rule asked for."""
    r = allocate(_pyramid_cfg(), desired={"A": Desired(weight=0.45)}, holdings={"A": 0.5}, rows=_rows(A=0), params={})
    (a,) = r.decisions
    assert (a.status, a.weight) == ("retargeted", 0.45)
    assert r.targets == {"A": 0.45}
    # The same holding while entries are paused keeps its weight (ADR 0033 holds it at 0.5).
    held = allocate(_pyramid_cfg(), desired={"A": Desired(weight=0.5)}, holdings={"A": 0.5}, rows=_rows(A=0), params={})
    assert held.targets == {"A": 0.5}


def test_an_increase_for_a_holding_already_above_max_weight_keeps_its_weight():
    """#638: an increase is capped by max_weight (ADR 0044 rule 4), but a holding already above it
    is neither raised nor cut: it keeps its weight, as if no rule changed it."""
    r = allocate(_pyramid_cfg(), desired={"A": Desired(weight=0.6)}, holdings={"A": 0.5}, rows=_rows(A=0), params={})
    (a,) = r.decisions
    assert (a.status, a.weight, a.held, a.requested) == ("capped_max_weight", 0.5, 0.5, 0.6)
    assert "max_weight 0.4" in a.reason
    assert r.targets == {}


def test_a_replacement_buy_order_after_a_partial_fill_is_a_second_entry():
    """One entry per order: a canceled order's partial fill was one entry, its replacement is another."""
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2)); book.mark("AAA", 50.0)  # noqa: E702
    book.order_submitted("AAA", 100, entry_setup="breakout")
    book.fill("AAA", 40, 50.0)
    book.order_canceled("AAA")
    book.order_submitted("AAA", 60, entry_setup="breakout")  # the replacement
    book.fill("AAA", 60, 51.0)
    assert _entries(book) == (2, 50.0, 51.0, 0, "breakout")
    # An order canceled before any fill is no entry.
    book.order_submitted("AAA", 10, entry_setup="add")
    book.order_canceled("AAA")
    assert _entries(book)[0] == 2
