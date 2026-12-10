"""ADR 0028 rule 4: daily-bar fills of resting orders, on synthetic bars."""

from __future__ import annotations

import pytest

from sigmarail_lab.v3.fills import (
    DailyBar,
    Fill,
    attached_stop_in_entry_bar,
    buy_stop,
    buy_stop_limit,
    limit_day,
    sell_stop,
    sell_stop_and_limit,
    stop_limit_miss,
)


def bar(o, h, l, c):
    return DailyBar(o, h, l, c)


# ----- buy stop ------------------------------------------------------------------------------


@pytest.mark.parametrize("b, expected", [
    (bar(98, 103, 97, 101), 100.0),   # trades through the stop during the session
    (bar(104, 106, 103, 105), 104.0),  # gaps above the stop: fills at the open
    (bar(97, 100, 96, 99), 100.0),    # the high just touches it
])
def test_a_buy_stop_fills_at_the_higher_of_the_open_and_the_stop(b, expected):
    fill = buy_stop(100.0, b)
    assert fill == Fill(expected, reason=fill.reason, at_open=b.open >= 100.0)
    assert not buy_stop(100.0, b).assumed


def test_a_buy_stop_below_the_high_never_fills():
    assert buy_stop(100.0, bar(97, 99.9, 95, 99)) is None


# ----- buy stop-limit ------------------------------------------------------------------------


def test_a_buy_stop_limit_fills_like_a_stop_up_to_its_limit():
    assert buy_stop_limit(100.0, 101.0, bar(98, 103, 97, 101)).price == 100.0
    assert buy_stop_limit(100.0, 101.0, bar(100.5, 103, 99, 102)).price == 100.5


def test_a_buy_stop_limit_gapping_above_its_limit_does_not_fill():
    assert buy_stop_limit(100.0, 101.0, bar(102, 105, 101.5, 104)) is None


def test_an_unfilled_stop_limit_says_whether_it_never_triggered_or_gapped_past_its_limit():
    """#815: read from the bar, never inferred."""
    assert stop_limit_miss(100.0, 101.0, bar(97, 99.5, 96, 99)) == (
        "never_triggered", "the high 99.5 stayed below the stop 100")
    assert stop_limit_miss(100.0, 101.0, bar(102, 105, 101.5, 104)) == (
        "gapped_past_limit", "the open 102 was above the limit 101")
    assert stop_limit_miss(100.0, 101.0, bar(98, 103, 97, 101)) is None  # it fills
    assert stop_limit_miss(100.0, 101.0, bar(101, 103, 99, 102)) is None  # opens at the limit: fills there


def test_a_stop_limit_below_its_stop_is_refused():
    with pytest.raises(ValueError, match="below its stop"):
        buy_stop_limit(100.0, 99.0, bar(98, 103, 97, 101))


# ----- day limits ----------------------------------------------------------------------------


@pytest.mark.parametrize("side, b, expected", [
    ("buy", bar(102, 103, 99, 101), 100.0),    # the low reaches the limit
    ("buy", bar(98, 101, 97, 100), 98.0),      # gaps below the limit: fills at the open
    ("buy", bar(101, 103, 100.5, 102), None),  # never reaches it
    ("sell", bar(98, 101, 97, 100), 100.0),    # the high reaches the limit
    ("sell", bar(102, 104, 101, 103), 102.0),  # gaps above: fills at the open
    ("sell", bar(97, 99.5, 96, 99), None),
])
def test_a_day_limit_fills_at_the_limit_or_a_better_open(side, b, expected):
    fill = limit_day(side, 100.0, b)
    assert (fill.price if fill else None) == expected


# ----- sell stop -----------------------------------------------------------------------------


@pytest.mark.parametrize("b, expected", [
    (bar(93, 94, 89, 91), 90.0),   # trades through the stop
    (bar(88, 89, 85, 86), 88.0),   # gaps below it: fills at the open, worse than the stop
    (bar(92, 95, 90.5, 94), None),
])
def test_a_resting_sell_stop_fills_at_the_lower_of_the_open_and_the_stop(b, expected):
    fill = sell_stop(90.0, b)
    assert (fill.price if fill else None) == expected


# ----- the attached stop in its entry bar ----------------------------------------------------


def test_an_entry_at_the_open_then_a_low_through_the_stop_stops_out():
    # A buy stop gapped open at 104; the low later reached the 96 stop.
    fill = attached_stop_in_entry_bar(96.0, entry_at_open=True, bar=bar(104, 105, 95, 98), entry_order_type="stop_day")
    assert (fill.price, fill.assumed) == (96.0, False)


def test_an_entry_during_the_session_and_a_close_below_the_stop_stops_out():
    fill = attached_stop_in_entry_bar(96.0, entry_at_open=False, bar=bar(98, 101, 94, 95), entry_order_type="stop_day")
    assert (fill.price, fill.assumed) == (96.0, False)


@pytest.mark.parametrize("entry_order_type", ["stop_day", "stop_limit_day"])
def test_a_stop_entry_during_the_session_and_a_low_through_the_stop_is_assumed_to_stop_out(entry_order_type):
    # The low may have come before the entry, or after; rule 4 assumes the worse.
    fill = attached_stop_in_entry_bar(96.0, entry_at_open=False, bar=bar(98, 101, 95, 99),
                                      entry_order_type=entry_order_type)
    assert (fill.price, fill.assumed) == (96.0, True)
    assert "assumed" in fill.reason


def test_a_limit_entry_during_the_session_and_a_low_through_the_stop_is_a_known_stop_out():
    # ADR 0028 rule 4 (amended, #818): the price fell through the 97 limit before it could reach
    # the 96 stop below it, so the entry came first. Same price; the fill isn't assumed.
    fill = attached_stop_in_entry_bar(96.0, entry_at_open=False, bar=bar(98, 101, 95, 99),
                                      entry_order_type="limit_day")
    assert (fill.price, fill.assumed) == (96.0, False)
    assert fill.reason == "a limit entry filled during the session before the low reached the stop below it"


def test_an_unknown_entry_order_type_is_refused():
    with pytest.raises(ValueError, match="entry order type"):
        attached_stop_in_entry_bar(96.0, entry_at_open=False, bar=bar(98, 101, 95, 99), entry_order_type="limit")


def test_an_entry_bar_that_stays_above_the_stop_keeps_the_position():
    assert attached_stop_in_entry_bar(96.0, entry_at_open=False, bar=bar(98, 101, 96.5, 99),
                                      entry_order_type="limit_day") is None


def test_an_entry_judged_at_the_open_stops_out_unflagged_whatever_its_slipped_price():
    # #248: a buy stop at 100 gaps up to 104 and fills at the open. Slippage makes the recorded
    # price 104.1, but the judgement, not the price, decides.
    entry = buy_stop(100.0, bar(104, 105, 95, 98))
    assert entry.at_open and entry.price == 104.0
    fill = attached_stop_in_entry_bar(96.0, entry_at_open=entry.at_open, bar=bar(104, 105, 95, 98),
                                      entry_order_type="stop_day")
    assert (fill.price, fill.assumed) == (96.0, False)


def test_an_open_below_the_stop_fills_the_attached_stop_at_the_open():
    # A day limit bought at an open of 95 under a 96 stop: the stop fills at the open, not at 96.
    entry = limit_day("buy", 97.0, bar(95, 99, 94, 98))
    assert entry.at_open
    fill = attached_stop_in_entry_bar(96.0, entry_at_open=entry.at_open, bar=bar(95, 99, 94, 98),
                                      entry_order_type="limit_day")
    assert (fill.price, fill.assumed) == (95.0, False)


@pytest.mark.parametrize(("judged", "at_open"), [
    (lambda: buy_stop(102.0, bar(100, 106, 94, 99)), False),
    (lambda: buy_stop(102.0, bar(102, 106, 94, 99)), True),
    (lambda: limit_day("buy", 95.0, bar(100, 106, 94, 99)), False),
    (lambda: limit_day("sell", 105.0, bar(107, 108, 104, 106)), True),
    (lambda: sell_stop(95.0, bar(100, 106, 94, 99)), False),
])
def test_each_fill_says_whether_the_open_met_it(judged, at_open):
    assert judged().at_open is at_open


# ----- a sell stop and a sell limit in one bar ------------------------------------------------


def test_a_bar_reaching_both_is_assumed_to_stop_out_first():
    which, fill = sell_stop_and_limit(90.0, 110.0, bar(100, 112, 88, 105))
    assert (which, fill.price, fill.assumed) == ("stop", 90.0, True)


@pytest.mark.parametrize("b, expected", [
    (bar(89, 112, 85, 100), ("stop", 89.0)),    # opens through the stop
    (bar(111, 115, 88, 100), ("limit", 111.0)),  # opens through the limit
    (bar(100, 112, 95, 105), ("limit", 110.0)),  # only the limit
    (bar(100, 105, 88, 95), ("stop", 90.0)),     # only the stop
])
def test_the_open_or_a_single_trigger_decides_without_assuming(b, expected):
    which, fill = sell_stop_and_limit(90.0, 110.0, b)
    assert (which, fill.price) == expected and not fill.assumed


def test_neither_reached_keeps_the_position():
    assert sell_stop_and_limit(90.0, 110.0, bar(100, 105, 95, 101)) is None


def test_an_entry_of_unknown_type_during_the_session_is_assumed_to_stop_out():
    fill = attached_stop_in_entry_bar(96.0, entry_at_open=False, bar=bar(98, 101, 95, 99), entry_order_type=None)
    assert (fill.price, fill.assumed) == (96.0, True)


# ----- reasons --------------------------------------------------------------------------------


@pytest.mark.parametrize(("judged", "reason"), [
    # #817: the YPF gap of 10 Jan 2025, a buy stop under an open of 47.42.
    (lambda: buy_stop(47.0, bar(47.42, 48.1, 47.1, 47.9)), "the open was at or above the stop, so it filled at the open"),
    (lambda: buy_stop(102.0, bar(100, 106, 94, 99)), "the high reached the stop"),
    (lambda: buy_stop_limit(100.0, 103.0, bar(101, 104, 99, 102)),
     "the open was at or above the stop, so it filled at the open"),
    (lambda: limit_day("buy", 95.0, bar(93, 97, 92, 96)), "the open was at or below the limit, so it filled at the open"),
    (lambda: limit_day("buy", 95.0, bar(100, 106, 94, 99)), "the low reached the limit"),
    (lambda: limit_day("sell", 105.0, bar(107, 108, 104, 106)), "the open was at or above the limit, so it filled at the open"),
    (lambda: limit_day("sell", 105.0, bar(100, 106, 94, 99)), "the high reached the limit"),
    (lambda: sell_stop(95.0, bar(93, 96, 90, 94)), "the open was at or below the stop, so it filled at the open"),
    (lambda: sell_stop(95.0, bar(100, 106, 94, 99)), "the low reached the stop"),
])
def test_a_gap_fill_says_it_filled_at_the_open(judged, reason):
    fill = judged()
    assert fill.reason == reason and fill.at_open is reason.endswith("at the open")
