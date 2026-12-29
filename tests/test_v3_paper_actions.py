"""What a paper account knows of splits and dividends, and the alerts' words agreed in #1581."""

from __future__ import annotations

import json
from datetime import date

import pytest

from sigmarail_lab.v3 import paper_actions
from sigmarail_lab.v3.paper_actions import CorporateActions, SessionActions, is_far

WED, THU, FRI = date(2025, 6, 4), date(2025, 6, 5), date(2025, 6, 6)


@pytest.mark.parametrize("price, far", [
    (59.0, True), (59.99, True), (60.0, False), (61.0, False), (169.0, False), (170.0, False), (170.01, True),
    (171.0, True)])
def test_an_open_below_60_or_above_170_percent_of_the_last_close_is_far(price, far):
    assert is_far(price, 100.0) is far


def test_only_the_first_price_of_the_session_is_judged_and_the_next_session_starts_again():
    actions = CorporateActions(through=THU)
    assert actions.judge_open(THU, "AAA", 59.0, 100.0) is True
    assert actions.judge_open(THU, "AAA", 59.0, 100.0) is False  # already named
    assert actions.judge_open(THU, "BBB", 61.0, 100.0) is False
    assert actions.judge_open(THU, "BBB", 40.0, 100.0) is False  # a fall during the day is a real one
    assert actions.judge_open(THU, "NEW", 40.0, None) is False
    assert [actions.trades(t, THU) for t in ("AAA", "BBB", "NEW")] == [False, True, True]
    actions.through = FRI
    assert actions.trades("AAA", FRI) is True


def test_nothing_trades_in_a_session_whose_splits_arent_applied_nor_a_stopped_ticker_ever():
    actions = CorporateActions(through=WED, stopped={"AAA"})
    assert (actions.trades("BBB", WED), actions.trades("BBB", THU), actions.trades("AAA", WED)) == (True, False, False)


def test_a_held_ticker_without_a_price_is_named_once_until_its_price_returns():
    actions = CorporateActions(through=WED)
    assert actions.note_prices(["AAA", "BBB"], ["BBB"]) == ["AAA"]
    assert actions.note_prices(["AAA", "BBB"], ["BBB"]) == []
    assert actions.note_prices(["AAA", "BBB"], ["AAA", "BBB"]) == []
    assert actions.note_prices(["AAA", "BBB"], ["BBB"]) == ["AAA"]


def test_the_record_is_the_same_after_a_restart():
    actions = CorporateActions(
        through=THU, sessions={WED: SessionActions({"AAA": 20}, {"AAA": 2.0}), THU: SessionActions({"AAA": 20})},
        stopped={"BBB"}, far_session=THU, far={"CCC"}, opened={"AAA"}, unpriced={"DDD"}, unread=WED)
    assert CorporateActions.from_json(json.loads(json.dumps(actions.to_json()))) == actions


def test_the_agreed_words():
    assert paper_actions.splits_unread_words(THU) == (
        "Nothing trades for this strategy on 2025-06-05. SigmaRail couldn't read that morning's list of stock splits, "
        "and without it a split can't be told from a real change in price. No order fills that day, and no protective "
        "stop sells, even if its price is reached. The cash and positions are kept. SigmaRail asks again before the "
        "next session, for every day it still needs. If this happens again, tell whoever runs the server.")
    start = ("AAA doesn't trade on 2025-06-05. It opened at $59.97, which is 59.9% of its last close of $100.00, and no "
             "split is listed for it. SigmaRail doesn't trade a stock that day if it opens below 60% or above 170% of "
             "its last close with no split listed, because the stock may have split. ")
    held = ("Check whether AAA split. If it did, tell whoever runs the server before the next session, because the "
            "strategy's share count and any stop don't include the split. If it didn't, you don't need to do anything.")
    assert paper_actions.far_open_words("AAA", THU, 59.97, 100.0, 0, None) == start + "You don't need to do anything."
    assert paper_actions.far_open_words("AAA", THU, 59.97, 100.0, 1, None) == (
        start + "The strategy still holds 1 share. " + held)
    assert paper_actions.far_open_words("AAA", THU, 59.97, 100.0, 12, 90.0) == (
        start + "The strategy still holds 12 shares. Its protective stop at $90.00 doesn't act that day: it won't sell, "
        "even if the price is below it. " + held)
    assert "which is 170.1% of" in paper_actions.far_open_words("AAA", THU, 170.01, 100.0, 0, None)
    assert paper_actions.split_applied_words("AAA", THU, 1.0, 10.0, 25, 2, 9.0, 90.0) == (
        "AAA: a 1-for-10 split took effect on 2025-06-05. The strategy now holds 2 shares instead of 25. Its protective "
        "stop is now $90.00 instead of $9.00. This isn't a trade: nothing was bought or sold. You don't need to do "
        "anything.")
    assert "Its protective stop" not in paper_actions.split_applied_words("AAA", THU, 2.0, 1.0, 10, 20, None, None)
    assert paper_actions.split_not_applied_words("AAA", THU) == (
        "AAA: the data file for 2025-06-05 lists a split that hasn't been applied to this strategy's account. SigmaRail "
        "has stopped trading AAA for this strategy, because its share count may be wrong. Tell whoever runs the server.")
    assert paper_actions.no_price_words("AAA", THU, 12, 48.0) == (
        "AAA: there is no price for 2025-06-05, and the strategy holds 12 shares. SigmaRail values them at the last "
        "close it has, $48.00, so the account's value may be out of date. Check whether AAA was renamed or stopped "
        "trading. If it was, tell whoever runs the server.")
