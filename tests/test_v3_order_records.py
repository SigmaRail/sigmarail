"""What an order record says, defined once for the engine and the saved account (#1650)."""

from __future__ import annotations

import pytest

from sigmarail_lab.v3.order_records import (
    closed_sessions,
    expired_line,
    has_filled,
    is_open,
    last_filled_on,
    order_line,
    unsaved_results,
)


@pytest.mark.parametrize("record, filled", [
    ({"fill_quantity": -4}, True),
    ({"fill_quantity": 0, "filled_before_split": True}, True),  # a reverse split rounded its 4 shares to none
    ({"fill_quantity": 0}, False),
    ({"fill_quantity": None}, False),
])
def test_an_order_whose_filled_shares_a_split_rounded_to_none_has_still_filled(record, filled):
    assert has_filled(record) is filled


@pytest.mark.parametrize("status, still_works", [
    ("pending", True), ("partially_filled", True), ("filled", False), ("canceled", False), ("rejected", False)])
def test_an_order_works_until_it_is_filled_canceled_or_rejected(status, still_works):
    assert is_open({"status": status}) is still_works


def test_the_last_fill_day_is_that_of_the_last_event_with_shares():
    events = [{"time": "2025-06-03T09:31:00", "fill_quantity": -4}, {"time": "2025-06-04T09:31:00", "fill_quantity": -2},
              {"time": "2025-06-05T16:02:00", "fill_quantity": 0}]
    assert last_filled_on({"events": events}) == "2025-06-04"
    assert last_filled_on({"events": events[2:]}) == ""


def test_an_expired_order_s_line_has_its_last_event_and_why_it_did_not_fill():
    record = {"order_id": 7, "submitted_for": "2025-06-04", "symbol": "BBB", "order_type": "stop_limit_day",
              "quantity": 5, "stop": 21.0, "events": [{"status": "pending"}, {"status": "canceled", "message": "expired"}]}
    line = {"kind": "expired", "order_ref": None, "session": "2025-06-04", "order_id": 7, "symbol": "BBB",
            "order_type": "stop_limit_day", "quantity": 5, "tag": None, "setup": None, "BrokerId": [],
            "status": "canceled", "message": "expired"}
    assert expired_line(record) == line
    unfilled = {"outcome": "gapped_past_limit"}
    assert expired_line({**record, "unfilled": unfilled}) == {**line, "unfilled": unfilled}


def test_an_order_s_line_names_its_first_line_its_tag_and_the_brokerage_s_ids():
    record = {"order_id": 7, "order_ref": 12, "submitted_for": "2025-06-04", "symbol": "BBB", "order_type": "moo",
              "quantity": 5, "tag": "v3:order", "setup": "breakout",
              "events": [{"status": "pending"}, {"status": "rejected", "message": "no buying power"}]}
    assert order_line(record, broker_ids=(71, "b-72")) == {
        "kind": "order", "order_ref": 12, "session": "2025-06-04", "order_id": 7, "symbol": "BBB", "order_type": "moo",
        "quantity": 5, "tag": "v3:order", "setup": "breakout", "BrokerId": ["71", "b-72"],
        "status": "rejected", "message": "no buying power"}


def test_the_lines_a_saved_account_does_not_reflect_are_the_numbered_ones_above_its_mark_not_yet_voided():
    lines = [{"kind": "decision", "session": "2025-06-03"}, {"kind": "fill", "seq": 1}, {"kind": "close", "seq": 2},
             {"kind": "fill", "seq": 3}, {"kind": "void", "voids": 3, "time": "t"}, {"kind": "order", "seq": 4},
             {"kind": "close", "seq": 5, "session": "2025-06-04"}, {"kind": "held_sale", "seq": 9}]
    assert unsaved_results(lines, 1) == ([2, 4, 5], 5)  # 3 is voided already; a line that is no result has no number
    assert unsaved_results(lines, 5) == ([], 5)
    assert unsaved_results([], 7) == ([], 7)  # the account's own number, with no file left
    voided = [{"kind": "close", "seq": 1, "session": "2025-06-04"}, {"kind": "void", "voids": 1},
              {"kind": "close", "seq": 2, "session": "2025-06-05"}]
    assert closed_sessions(voided) == {"2025-06-05"}
