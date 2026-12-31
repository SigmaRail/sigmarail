"""Stop and sell inside the paper account, in the LEAN harness (ADR 0150 rule 4, #1582).

The world is the paper account's (``tests.test_v3_lean_paper_account``): Wednesday 2025-06-04, 10
AAA guarded by a stop at 45, 4 SATS with no stop, 1,000 of cash, and an order to buy 3 BBB at 19
that waits. The runner's part, the request file, is written here by hand.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from sigmarail_lab.v3 import paper_clock, paper_sale
from sigmarail_lab.v3.decision import OrderIntent
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_paper_account import MON, SAT, THU, _alerts, _decided, _lines, _sessions, paper  # noqa: F401
from tests.test_v3_lean_paper_clock import WED, _limit_of_4

TAG = "v3:stop_and_sell#r1"
FRI = THU + timedelta(days=1)


def _account(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, stops={"AAA": 45.0}, AAA=10, SATS=4)
    order = OrderIntent("BBB", 3, "limit_day", "v3:order", limit=19.0)
    order_id = first.algorithm._place(first.broker.symbols["BBB"], order).OrderId
    first.algorithm._orders[order_id] = first.algorithm._new_order_record(order_id, order, WED)
    first.algorithm._save_state()
    return first


def _ask(world, request="r1"):
    paper_sale.write_request(world.results, request, "2025-06-04T14:00:30+00:00")


def _result(world):
    path = world.results / paper_sale.RESULT_FILE
    if not path.exists():
        return None
    result = json.loads(path.read_text())
    return result["request"], result["sold"], result["unsold"]


def _sales(world):
    return sorted((r["symbol"], r["quantity"], r["status"], r["fill_quantity"])
                  for r in world.algorithm._orders.values() if r["tag"] == TAG)


def _saved(world):
    saved = world.saved()
    return ({h["ticker"]: h["quantity"] for h in saved["holdings"]},
            sorted((r["symbol"], r["order_type"]) for r in saved["orders"] if r["status"] in ("pending", "partially_filled")))


def test_during_the_session_the_orders_are_cancelled_and_each_holding_is_sold_once_at_the_next_minute(paper):  # noqa: F811
    world = _account(paper)
    world.run(WED, "09:59", "10:00")
    assert world.waiting() == [("limit_day", "BBB", 3, "2025-06-04"), ("stop", "AAA", -10, "2025-06-04")]
    _ask(world)
    world.trade("SATS", "10:01", 25.0, 25.5, 24.5, 25.2)
    world.trade("AAA", "10:01", 50.0, 50.5, 49.5, 50.0)
    world.trade("AAA", "10:02", 51.0, 51.5, 50.5, 51.2)
    world.trade("SATS", "10:02", 26.0, 26.5, 25.5, 26.2)

    world.run(WED, "10:00", "10:01")
    # 10:00: the buy and the stop are cancelled. SATS had no order, so its sale is already placed.
    assert world.waiting() == [("market", "SATS", -4, "2025-06-04")]
    assert _result(world) is None

    world.run(WED, "10:01", "10:06")
    # SATS sells at the open of 10:01, the next minute with a price. AAA's sale was placed at 10:01,
    # once its stop was gone, and sells at that minute's open too: 4 x 25 + 10 x 50 = 600.
    assert sorted(world.fills) == [("Wed 10:02", "market", -10, 50.0), ("Wed 10:02", "market", -4, 25.0)]
    assert world.amounts() == (1000.0, 600.0, {})
    assert world.waiting() == [] and world.stops() == []
    assert _result(world) == ("r1", {"AAA": 10, "SATS": 4}, {})
    assert _saved(world) == ({}, [])


def test_asked_before_the_open_nothing_is_decided_and_the_sale_waits_for_the_first_minute(paper):  # noqa: F811
    world = _account(paper)
    _ask(world)
    decisions = []
    world.algorithm._prepare_paper_decision = lambda now: decisions.append(now) or False
    world.trade("AAA", "09:30", 50.0, 50.5, 49.5, 50.0)
    world.trade("SATS", "09:30", 25.0, 25.5, 24.5, 25.0)

    world.run(WED, "09:01", "09:30")
    world.at(WED, "09:25")
    assert world.algorithm._decide_session() is None and decisions == []
    assert world.waiting() == [] and world.fills == [] and _result(world) is None

    world.run(WED, "09:30", "09:34")
    assert sorted(world.fills) == [("Wed 09:31", "market", -10, 50.0), ("Wed 09:31", "market", -4, 25.0)]
    assert _result(world) == ("r1", {"AAA": 10, "SATS": 4}, {})
    assert _saved(world) == ({}, [])


@pytest.mark.parametrize("day, clock, second, close, can", [
    (WED, "09:29", 59, "16:00", False),
    (WED, "09:30", 0, "16:00", True),
    (WED, "15:59", 0, "16:00", True),   # the 15:59 minute still starts
    (WED, "15:59", 1, "16:00", False),  # no whole minute is left
    (WED, "16:00", 0, "16:00", False),
    (WED, "12:59", 0, "13:00", True),   # an early close
    (WED, "13:30", 0, "13:00", False),
    (SAT, "10:00", 0, "16:00", False),  # the exchange is closed that day
], ids=["before the open", "the open", "last minute", "inside the last minute", "the close", "half day",
        "after a half day's close", "closed day"])
def test_a_sale_is_placed_only_when_a_whole_minute_of_a_regular_session_is_still_to_come(
        paper, day, clock, second, close, can):  # noqa: F811
    world = _account(paper)
    world.close = close
    world.at(day, clock, second)
    assert world.algorithm._sale_can_be_placed() is can


def test_asked_inside_the_last_minute_the_sale_waits_for_the_next_session(paper):  # noqa: F811
    world = _account(paper)
    world.run(WED, "15:58", "15:59")
    _ask(world)
    world.at(WED, "15:59", 30)
    world.algorithm._protection_pass()
    world.run(WED, "16:00", "16:05")
    assert _sales(world) == [] and _result(world) is None
    assert world.stops() == []  # cancelled at once, so a stop reached while the sale waits sells nothing

    world.trade("AAA", "09:30", 44.0, 44.5, 43.5, 44.0, day=THU)  # opens below the old stop at 45
    world.trade("SATS", "09:30", 27.0, 27.5, 26.5, 27.0, day=THU)
    world.run(THU, "09:29", "09:34")
    assert sorted(world.fills) == [("Thu 09:31", "market", -10, 44.0), ("Thu 09:31", "market", -4, 27.0)]
    assert _result(world) == ("r1", {"AAA": 10, "SATS": 4}, {})


def test_a_holding_with_no_price_all_session_is_reported_unsold_after_the_close(paper):  # noqa: F811
    world = _account(paper)
    world.run(WED, "09:59", "10:00")
    _ask(world)
    world.trade("SATS", "10:02", 25.0, 25.5, 24.5, 25.2)  # AAA never trades: halted, or no live price
    world.run(WED, "10:00", "10:06")
    assert world.fills == [("Wed 10:03", "market", -4, 25.0)]
    assert _sales(world) == [("AAA", -10, "pending", 0), ("SATS", -4, "filled", -4)]
    assert _result(world) is None  # never an answer while a sale still waits

    world.run(WED, "15:59", "16:06")
    assert _sales(world) == [("AAA", -10, "canceled", 0), ("SATS", -4, "filled", -4)]
    assert _result(world) == ("r1", {"SATS": 4}, {"AAA": 10})
    assert _saved(world) == ({"AAA": 10}, [])
    assert world.stops() == []

    world.run(THU, "09:29", "09:33")  # asked once for a request: nothing is tried again by itself
    assert _sales(world) == [("AAA", -10, "canceled", 0), ("SATS", -4, "filled", -4)]


def test_a_sale_that_fills_only_in_part_reports_the_rest_unsold(paper):  # noqa: F811
    world = _account(paper)
    _limit_of_4(world)
    world.run(WED, "09:59", "10:00")
    _ask(world)
    world.trade("AAA", "10:02", 50.0, 50.5, 49.5, 50.0)
    world.trade("SATS", "10:02", 25.0, 25.5, 24.5, 25.0)
    world.run(WED, "10:00", "10:06")
    world.run(WED, "15:59", "16:06")
    assert _result(world) == ("r1", {"AAA": 4, "SATS": 4}, {"AAA": 6})
    assert _saved(world) == ({"AAA": 6}, [])


def test_a_restart_during_the_sale_finishes_it_and_sells_nothing_twice(paper):  # noqa: F811
    first = _account(paper)
    first.run(WED, "09:59", "10:00")
    _ask(first)
    first.run(WED, "10:00", "10:01")
    assert first.waiting() == [("market", "SATS", -4, "2025-06-04")]

    again = paper(WED, "10:01")
    again.trade("AAA", "10:03", 51.0, 51.5, 50.5, 51.0)
    again.trade("SATS", "10:03", 26.0, 26.5, 25.5, 26.0)
    again.run(WED, "10:01", "10:07")
    assert sorted(again.fills) == [("Wed 10:04", "market", -10, 51.0), ("Wed 10:04", "market", -4, 26.0)]
    assert again.amounts() == (1000.0, 614.0, {})
    assert _result(again) == ("r1", {"AAA": 10, "SATS": 4}, {})
    assert _saved(again) == ({}, []) and again.stops() == []

    third = paper(WED, "10:08")  # and a restart after the answer sells and places nothing
    third.run(WED, "10:08", "10:11")
    assert third.fills == [] and third.waiting() == [] and third.amounts()[2] == {}


def test_a_request_taken_back_cancels_the_unfilled_sale_and_the_stop_is_placed_again(paper):  # noqa: F811
    world = _account(paper)
    world.run(WED, "09:59", "10:00")
    _ask(world)
    world.run(WED, "10:00", "10:03")
    assert world.waiting() == [("market", "AAA", -10, "2025-06-04"), ("market", "SATS", -4, "2025-06-04")]
    assert paper_sale.clear(world.results) is True
    world.run(WED, "10:03", "10:05")
    assert world.waiting() == [("stop", "AAA", -10, "2025-06-04")] and world.stops() == [(10, 45.0)]
    assert world.fills == [] and _result(world) is None


def test_an_account_with_nothing_to_sell_answers_at_once_also_while_the_market_is_closed(paper):  # noqa: F811
    world = paper(SAT, "12:00", cash=1000.0)
    world.algorithm._protection_pass()
    _ask(world)
    world.at(SAT, "12:01")
    world.algorithm._protection_pass()
    assert _result(world) == ("r1", {}, {})
    assert world.amounts() == (1000.0, 0.0, {})


def test_a_request_that_cannot_be_read_sells_nothing_and_alerts_once(paper):  # noqa: F811
    world = _account(paper)
    (world.results / paper_sale.REQUEST_FILE).write_text("{not json")
    world.run(WED, "10:00", "10:03")
    assert world.stops() == [(10, 45.0)] and _sales(world) == []
    alerts = [line for line in map(json.loads, (world.monitor / "alerts.jsonl").read_text().splitlines())
              if line["kind"] == "stop_and_sell"]
    assert [a["message"] for a in alerts] == [paper_sale.UNREADABLE]


# ----- review of the first build: the answer belongs to its request, and a stop that stays ----------


def _stops(world):
    return json.loads((world.results / paper_sale.RESULT_FILE).read_text())["stops"]


@pytest.mark.parametrize("left", [
    "{not json",
    json.dumps({"request": "r0", "finished_at": "2025-06-03T15:00:00+00:00", "sold": {"AAA": 10}, "unsold": {},
                "stops": []}),
], ids=["can't be read", "an earlier request's"])
def test_an_answer_that_is_not_this_requests_is_no_answer_and_the_sale_writes_its_own(paper, left):  # noqa: F811
    world = _account(paper)
    world.run(WED, "09:59", "10:00")
    (world.results / paper_sale.RESULT_FILE).write_text(left)
    _ask(world)
    world.trade("AAA", "10:02", 50.0, 50.5, 49.5, 50.0)
    world.trade("SATS", "10:02", 25.0, 25.5, 24.5, 25.0)

    world.run(WED, "10:00", "10:06")

    assert sorted(world.fills) == [("Wed 10:03", "market", -10, 50.0), ("Wed 10:03", "market", -4, 25.0)]
    assert _result(world) == ("r1", {"AAA": 10, "SATS": 4}, {}) and _stops(world) == []
    assert [a for a in _alerts(world) if a[0] == paper_sale.UNREADABLE_KIND] == []


def test_an_answer_that_becomes_unreadable_is_written_again_and_nothing_is_sold_twice(paper):  # noqa: F811
    world = paper(SAT, "12:00", cash=1000.0)
    world.algorithm._protection_pass()
    _ask(world)
    world.at(SAT, "12:01")
    world.algorithm._protection_pass()
    (world.results / paper_sale.RESULT_FILE).write_text("{not json")

    world.at(SAT, "12:02")
    world.algorithm._protection_pass()

    assert _result(world) == ("r1", {}, {}) and _sales(world) == []


def test_a_stop_that_cannot_be_cancelled_holds_the_answer_only_until_the_close_and_is_reported_kept(paper):  # noqa: F811
    world = _account(paper)
    world.run(WED, "09:59", "10:00")
    refused = []
    world.algorithm._protection.cancel_stop = lambda order_id, reason: refused.append(order_id) and False
    _ask(world)
    world.trade("SATS", "10:02", 25.0, 25.5, 24.5, 25.0)

    world.run(WED, "10:00", "10:06")
    # The buy is cancelled and SATS sold; AAA's stop is asked for every minute and stays.
    assert world.fills == [("Wed 10:03", "market", -4, 25.0)]
    assert len(set(refused)) == 1 and len(refused) >= 5
    assert _sales(world) == [("SATS", -4, "filled", -4)] and _result(world) is None

    world.run(WED, "15:58", "16:01")
    assert _result(world) == ("r1", {"SATS": 4}, {"AAA": 10}) and _stops(world) == ["AAA"]
    assert _saved(world) == ({"AAA": 10}, [("AAA", "protective_stop")])
    assert world.stops() == [(10, 45.0)]


def test_an_engine_restarted_after_the_close_still_answers_that_evening_a_sale_whose_stop_stayed(paper):  # noqa: F811
    """#1665: the session the sale ran in outlives the engine; without it the answer waited for the
    next session's close."""
    world = _account(paper)
    world.run(WED, "09:59", "10:00")
    world.algorithm._protection.cancel_stop = lambda order_id, reason: False
    _ask(world)
    world.trade("SATS", "10:02", 25.0, 25.5, 24.5, 25.0)
    world.run(WED, "10:00", "10:06")
    assert _result(world) is None

    again = paper(WED, "16:05")
    again.algorithm._live_protection().cancel_stop = lambda order_id, reason: False
    again.algorithm._protection_pass()

    # A restart places no stop again while a sale waits, so none is reported in place.
    assert _result(again) == ("r1", {"SATS": 4}, {"AAA": 10}) and _stops(again) == [] and again.stops() == []


@pytest.mark.parametrize("left", [
    "{not json",
    json.dumps({"request": "r0", "session": "2025-06-04", "blocked": ["AAA"]}),
    json.dumps({"request": "r1", "session": "soon", "blocked": ["AAA"]}),
    json.dumps({"request": "r1", "session": "2025-06-04", "blocked": 3}),
], ids=["can't be read", "an earlier request's", "no day", "no tickers"])
def test_a_saved_session_that_is_not_this_sales_is_ignored(paper, left):  # noqa: F811
    first = _account(paper)
    _ask(first)
    (first.results / paper_sale.SESSION_FILE).write_text(left)

    again = paper(WED, "16:05")
    again.algorithm._live_protection().cancel_stop = lambda order_id, reason: False
    again.algorithm._protection_pass()

    assert _result(again) is None  # AAA was never asked for in a session: its sale waits for the next one
    assert _alerts(again) == [("expired_while_down", "BBB", "2025-06-04")]  # its day order; none on the file


def test_a_cleared_request_takes_its_saved_session_with_it(paper):  # noqa: F811
    world = _account(paper)
    world.run(WED, "09:59", "10:00")
    _ask(world)
    world.run(WED, "10:00", "10:02")
    assert json.loads((world.results / paper_sale.SESSION_FILE).read_text()) == {
        "request": "r1", "session": "2025-06-04", "blocked": []}

    assert paper_sale.clear(world.results) is True

    assert not (world.results / paper_sale.SESSION_FILE).exists()


# ----- the sessions a sale waits through ------------------------------------------------------------


def _waiting_over_thursdays_decision(paper):  # noqa: F811
    """Asked inside Wednesday's last minute: the sale waits for Thursday's open, through its 09:00."""
    world = _account(paper)
    world.run(WED, "15:58", "15:59")
    _ask(world)
    world.at(WED, "15:59", 30)
    world.algorithm._protection_pass()
    world.run(THU, "08:59", "09:02")
    return world


def test_a_session_a_sale_waits_through_is_recorded_that_day_as_not_decided_because_of_the_sale(paper):  # noqa: F811
    world = _waiting_over_thursdays_decision(paper)

    assert _sessions(world) == [("2025-06-05", paper_clock.SALE_WAITING_REASON)]
    (alert,) = [a for a in _lines(world.monitor / "alerts.jsonl") if a["kind"] == "session_skipped"]
    assert alert["session"] == "2025-06-05" and alert["message"] == paper_clock.sale_waiting_words(THU)
    world.run(THU, "09:02", "09:05")  # once
    assert len([a for a in _lines(world.monitor / "alerts.jsonl") if a["kind"] == "session_skipped"]) == 1


def test_a_sale_taken_back_leaves_its_session_recorded_as_waited_and_not_as_an_engine_that_was_off(paper):  # noqa: F811
    world = _waiting_over_thursdays_decision(paper)
    assert paper_sale.clear(world.results) is True  # a start

    world.run(THU, "09:02", "09:05")
    world.run(FRI, "08:58", "08:59")

    assert _sessions(world) == [("2025-06-05", paper_clock.SALE_WAITING_REASON)]


def test_a_sale_taken_back_in_the_minute_after_nine_is_still_what_held_that_decision(paper):  # noqa: F811
    """#1665: the 09:00 event found the sale; a start took it back before the minute pass looked."""
    world = _account(paper)
    world.run(WED, "15:58", "15:59")
    _ask(world)
    world.run(THU, "08:58", "08:59")
    world.at(THU, "09:00")
    world.algorithm._decide_session()
    paper_sale.clear(world.results)

    world.run(THU, "09:01", "09:03")
    assert _sessions(world) == [("2025-06-05", paper_clock.SALE_WAITING_REASON)]
    world.run(FRI, "08:58", "08:59")

    assert _sessions(world) == [("2025-06-05", paper_clock.SALE_WAITING_REASON)]


def test_after_a_sale_is_done_a_later_start_records_the_waited_session_and_the_stopped_ones_truly(paper):  # noqa: F811
    world = _waiting_over_thursdays_decision(paper)
    world.trade("AAA", "09:30", 50.0, 50.5, 49.5, 50.0, day=THU)
    world.trade("SATS", "09:30", 25.0, 25.5, 24.5, 25.0, day=THU)
    world.run(THU, "09:29", "09:34")
    assert _result(world) == ("r1", {"AAA": 10, "SATS": 4}, {})
    paper_sale.clear(world.results)  # the runner stops the engine; days later a start

    again = paper(MON, "08:30")
    again.algorithm._protection_pass()

    assert _sessions(again) == [("2025-06-05", paper_clock.SALE_WAITING_REASON),
                                ("2025-06-06", paper_clock.MISSED_DECISION_REASON)]


def test_an_engine_started_for_a_sale_asked_before_nine_records_that_session_as_waited(paper):  # noqa: F811
    first = _account(paper)
    paper_sale.write_request(first.results, "r1", "2025-06-05T12:30:00+00:00")  # Thursday 08:30 in New York

    again = paper(THU, "09:10")  # the engine was down; the runner started it for the sale
    again.algorithm._protection_pass()

    assert _sessions(again) == [("2025-06-05", paper_clock.SALE_WAITING_REASON)]


def test_an_engine_started_for_a_sale_asked_after_nine_records_that_session_as_missed(paper):  # noqa: F811
    first = _account(paper)
    paper_sale.write_request(first.results, "r1", "2025-06-05T13:05:00+00:00")  # Thursday 09:05 in New York

    again = paper(THU, "09:10")
    again.algorithm._protection_pass()

    assert _sessions(again) == [("2025-06-05", paper_clock.MISSED_DECISION_REASON)]
