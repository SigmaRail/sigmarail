"""The paper fill rules on one-minute bars, as pure functions (ADR 0150 rule 3, #1579).

Every price here is worked by hand from the bars in the test. The session is 2025-06-04, whose
regular hours are 13:30 to 20:00 UTC.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import pytest

from sigmarail_lab.v3 import fills
from sigmarail_lab.v3.minute_fills import SessionMinutes, Waiting, judge, stop_limit_miss

OPEN = datetime(2025, 6, 4, 13, 30, tzinfo=timezone.utc)
CLOSE = datetime(2025, 6, 4, 20, 0, tzinfo=timezone.utc)
BEFORE = OPEN - timedelta(minutes=30)


@dataclass(frozen=True)
class Bar:
    start: datetime
    open: float
    high: float
    low: float
    close: float
    ticker: str = "AAA"
    length: timedelta = timedelta(minutes=1)

    @property
    def end(self):
        return self.start + self.length


def at(minute):
    return OPEN + timedelta(minutes=minute)


def day(*prices, first=0):
    return tuple(Bar(at(first + i), *p) for i, p in enumerate(prices))


def order(kind, side="buy", placed=BEFORE, **more):
    return Waiting(kind=kind, side=side, placed_at=placed, **more)


def result(judged):
    return None if judged is None else (judged[0].price, judged[0].assumed, judged[1].start)


# ----- the store -------------------------------------------------------------------------------


def _store(*bars, session_open=OPEN, session_close=CLOSE):
    minutes = SessionMinutes()
    minutes.add(bars, session_open=session_open, session_close=session_close)
    return minutes


def test_the_store_keeps_the_sessions_minutes_in_order_whatever_order_they_came_in():
    first, second = day((10, 11, 9, 10), (12, 13, 11, 12))
    assert _store(second, first).of("AAA") == (first, second)
    assert _store(second, first).of("BBB") == ()


@pytest.mark.parametrize("bar", [
    Bar(at(-1), 10, 11, 9, 10),  # the minute before the open
    Bar(CLOSE, 10, 11, 9, 10),  # the minute after the close
    Bar(OPEN, 10, 11, 9, 10, length=CLOSE - OPEN),  # the whole day
    Bar(at(-240), 10, 11, 9, 10, length=timedelta(days=1)),  # the calendar day
])
def test_the_store_refuses_a_bar_that_is_not_one_minute_of_the_session(bar):
    good = Bar(at(1), 20, 21, 19, 20)
    assert _store(bar, good).of("AAA") == (good,)


def test_a_minute_already_stored_keeps_its_prices():
    first = Bar(at(0), 10, 11, 9, 10)
    assert _store(first, replace(first, low=1.0)).of("AAA") == (first,)


def test_a_new_session_drops_the_last_sessions_minutes():
    minutes = _store(Bar(at(0), 10, 11, 9, 10))
    minutes.end()
    tomorrow = Bar(at(0) + timedelta(days=1), 20, 21, 19, 20)
    minutes.add([tomorrow], session_open=OPEN + timedelta(days=1), session_close=CLOSE + timedelta(days=1))
    assert (minutes.of("AAA"), minutes.over, minutes.close) == ((tomorrow,), False, CLOSE + timedelta(days=1))


# ----- which minutes count -----------------------------------------------------------------------

MINUTES = day((100, 101, 99, 100.5), (90, 112, 88, 95))
KINDS = [
    (order("moo"), (100, False, at(0)), (90, False, at(1))),
    (order("market", "sell"), (100, False, at(0)), (90, False, at(1))),
    (order("limit_day", limit=99.5), (99.5, False, at(0)), (90, False, at(1))),
    (order("limit_day", "sell", limit=100.8), (100.8, False, at(0)), (100.8, False, at(1))),
    (order("stop_day", stop=100.6), (100.6, False, at(0)), (100.6, False, at(1))),
    (order("stop_limit_day", stop=100.6, limit=101.0), (100.6, False, at(0)), (100.6, False, at(1))),
    (order("protective_stop", "sell", stop=99.2), (99.2, False, at(0)), (90, False, at(1))),
]


@pytest.mark.parametrize(("waiting", "early", "late"), KINDS, ids=lambda v: getattr(v, "kind", ""))
def test_an_order_fills_at_its_first_minute_and_never_in_one_already_running_when_it_was_placed(waiting, early, late):
    assert result(judge(waiting, MINUTES)) == early
    assert result(judge(replace(waiting, placed_at=at(0)), MINUTES)) == early  # placed as the minute starts
    assert result(judge(replace(waiting, placed_at=at(0) + timedelta(microseconds=1)), MINUTES)) == late
    assert judge(replace(waiting, placed_at=at(1) + timedelta(seconds=30)), MINUTES) is None
    assert judge(replace(waiting, placed_at=None), MINUTES) is None  # unknown stays unfilled
    assert judge(replace(waiting, open=False), MINUTES) is None


@pytest.mark.parametrize("kind", ["moo", "market"])
def test_an_order_at_the_open_has_one_try(kind):
    assert judge(order(kind, tried=at(0)), MINUTES) is None


def test_a_filled_order_takes_no_later_minute():
    done = {"tried": at(0), "filled": at(0)}
    assert judge(order("limit_day", limit=99.5, **done), MINUTES) is None
    assert judge(order("stop_day", stop=100.6, **done), MINUTES) is None
    assert judge(order("protective_stop", "sell", stop=99.2, **done), MINUTES) is None


def test_an_order_type_the_rules_do_not_know_fills_nothing():
    assert judge(order(None, stop=100.0, limit=100.0), MINUTES) is None


# ----- at the close -------------------------------------------------------------------------------


def test_at_the_close_waits_for_the_last_minute():
    early, last = Bar(at(0), 10, 11, 9, 10), Bar(at(389), 20, 22, 19, 21)
    assert judge(order("moc"), [early], session_close=CLOSE) is None
    assert result(judge(order("moc"), [early, last], session_close=CLOSE)) == (21, False, at(389))


def test_at_the_close_takes_the_last_minute_that_traded_once_the_session_is_over():
    early, later = Bar(at(0), 10, 11, 9, 10), Bar(at(300), 20, 22, 19, 21)
    assert result(judge(order("moc"), [early, later], session_close=CLOSE, over=True)) == (21, False, at(300))
    assert judge(order("moc", placed=at(301)), [early, later], session_close=CLOSE, over=True) is None


# ----- gaps, and a stop and a sell limit together ----------------------------------------------------


def test_a_gap_through_a_stop_fills_at_that_minutes_open():
    gap = day((100, 101, 99, 100), (94, 95, 93, 94))
    assert result(judge(order("protective_stop", "sell", stop=97.0), gap)) == (94, False, at(1))
    up = day((100, 101, 99, 100), (108, 109, 107, 108))
    assert result(judge(order("stop_day", stop=105.0), up)) == (108, False, at(1))


STOP = order("protective_stop", "sell", stop=95.0)
LIMIT = order("limit_day", "sell", limit=105.0)


def both(minutes, stop=STOP, limit=LIMIT):
    return result(judge(stop, minutes, others=[limit])), result(judge(limit, minutes, others=[stop]))


@pytest.mark.parametrize(("minute", "stop_fill", "limit_fill"), [
    ((100, 106, 94, 100), (95.0, True, at(0)), None),  # unknown which came first: the stop, assumed
    ((94, 106, 93, 100), (94, False, at(0)), None),  # opened at the stop's side
    ((106, 107, 94, 100), None, (106, False, at(0))),  # opened at the limit's side
])
def test_one_minute_that_reaches_both_the_stop_and_the_limit_fills_one(minute, stop_fill, limit_fill):
    assert both(day(minute)) == (stop_fill, limit_fill)


def test_the_earlier_minute_wins_whichever_order_is_offered_first():
    assert both(day((100, 106, 99, 100), (100, 101, 94, 95))) == (None, (105.0, False, at(0)))
    assert both(day((100, 101, 94, 95), (100, 106, 99, 100))) == ((95.0, False, at(0)), None)


def test_the_order_that_lost_a_minute_waits_for_a_later_one():
    minutes = day((100, 106, 94, 100), (100, 107, 99, 106))
    filled = replace(STOP, tried=at(0), filled=at(0))
    assert result(judge(LIMIT, minutes[:1], others=[filled])) is None
    assert result(judge(LIMIT, minutes, others=[filled])) == (105.0, False, at(1))


def test_a_stop_offered_a_minute_without_selling_does_not_hold_up_the_limit():
    minutes = day((100, 106, 94, 100))
    assert result(judge(LIMIT, minutes, others=[replace(STOP, tried=at(0))])) == (105.0, False, at(0))


@pytest.mark.parametrize("change", [{"open": False}, {"placed_at": at(0) + timedelta(seconds=1)}])
def test_an_order_that_cannot_fill_in_a_minute_does_not_compete_for_it(change):
    assert result(judge(LIMIT, day((100, 106, 94, 100)), others=[replace(STOP, **change)])) == (105.0, False, at(0))


# ----- stop-limits --------------------------------------------------------------------------------


def test_a_stop_limit_whose_first_minute_opened_above_its_limit_is_done_as_in_a_backtest():
    minutes = day((110, 111, 109, 110), (101, 104, 100, 103))
    waiting = order("stop_limit_day", stop=102.0, limit=103.0)
    assert judge(waiting, minutes) is None
    assert stop_limit_miss(waiting, minutes) == {
        "outcome": "gapped_past_limit", "reason": "the open 110 was above the limit 103", "open": 110.0,
        "high": 111.0, "stop": 102.0, "limit": 103.0}


def test_a_stop_limit_given_no_shares_is_judged_by_the_sessions_first_minute_not_by_its_next():
    # Offered the first minute, which its fill limit gave no shares, it still waits. The next one
    # opens above its limit and comes back to it: only the first minute's open ends the order.
    minutes = day((100, 102.5, 99, 101), (110, 111, 100, 103))
    waiting = order("stop_limit_day", stop=102.0, limit=103.0, tried=at(0))
    assert result(judge(waiting, (*minutes, *day((101, 104, 100, 103), first=2)))) == (102.0, False, at(2))


def test_a_stop_limit_that_missed_says_why():
    waiting = order("stop_limit_day", stop=102.0, limit=103.0)
    quiet = day((100, 101, 99, 100), (100, 101.5, 99, 101))
    assert stop_limit_miss(waiting, quiet) == {
        "outcome": "never_triggered", "reason": "the high 101.5 stayed below the stop 102", "open": 100.0,
        "high": 101.5, "stop": 102.0, "limit": 103.0}
    jumped = day((100, 101, 99, 100), (104, 105, 103.5, 104))
    assert judge(waiting, jumped) is None
    assert stop_limit_miss(waiting, jumped) == {
        "outcome": "gapped_past_limit", "reason": "the open 104 was above the limit 103", "open": 104.0,
        "high": 105.0, "stop": 102.0, "limit": 103.0}
    assert stop_limit_miss(waiting, ()) is None
    assert stop_limit_miss(waiting, day((101, 102.5, 100, 102))) is None  # one that could fill it


# ----- a day of minutes against the backtest's day ----------------------------------------------------

#: A day whose minutes trade through each other's prices, with its daily bar: 100, 106, 94, 98.
PATH = day((100, 102, 99, 101), (101, 104, 100, 103), (103, 106, 102, 104), (104, 104, 97, 98), (98, 99, 94, 98))
DAILY = fills.DailyBar(100, 106, 94, 98)


@pytest.mark.parametrize(("waiting", "daily", "price"), [
    (order("stop_day", stop=103.5), fills.buy_stop(103.5, DAILY), 103.5),
    (order("stop_day", stop=99.0), fills.buy_stop(99.0, DAILY), 100.0),
    (order("stop_day", stop=107.0), fills.buy_stop(107.0, DAILY), None),
    (order("stop_limit_day", stop=103.5, limit=104.0), fills.buy_stop_limit(103.5, 104.0, DAILY), 103.5),
    (order("stop_limit_day", stop=98.0, limit=99.0), fills.buy_stop_limit(98.0, 99.0, DAILY), None),
    (order("limit_day", limit=96.0), fills.limit_day("buy", 96.0, DAILY), 96.0),
    (order("limit_day", limit=101.0), fills.limit_day("buy", 101.0, DAILY), 100.0),
    (order("limit_day", "sell", limit=105.0), fills.limit_day("sell", 105.0, DAILY), 105.0),
    (order("protective_stop", "sell", stop=95.0), fills.sell_stop(95.0, DAILY), 95.0),
    (order("protective_stop", "sell", stop=93.0), fills.sell_stop(93.0, DAILY), None),
])
def test_a_day_of_minutes_gives_the_backtests_price(waiting, daily, price):
    judged = judge(waiting, PATH)
    assert (daily.price if daily else None) == price
    assert (judged[0].price if judged else None) == price


def test_the_open_and_the_close_of_the_minutes_are_the_days():
    assert result(judge(order("moo"), PATH)) == (DAILY.open, False, at(0))
    assert result(judge(order("moc"), PATH, over=True)) == (DAILY.close, False, at(4))
