"""What an order record says, defined once for the engine and the saved account (#1650)."""

from __future__ import annotations

import pytest

from sigmarail_lab.v3.order_records import expired_line, has_filled, is_open, last_filled_on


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
    line = {"kind": "expired", "session": "2025-06-04", "order_id": 7, "symbol": "BBB", "order_type": "stop_limit_day",
            "quantity": 5, "status": "canceled", "message": "expired"}
    assert expired_line(record) == line
    unfilled = {"outcome": "gapped_past_limit"}
    assert expired_line({**record, "unfilled": unfilled}) == {**line, "unfilled": unfilled}
