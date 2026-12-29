"""What a paper account knows of splits and dividends, and the alerts' words agreed in #1581."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from sigmarail_lab.v3 import paper_actions
from sigmarail_lab.v3.paper_actions import (
    CorporateActions,
    SessionActions,
    UnreadSplit,
    is_far,
)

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
        stopped={"BBB"}, far_session=THU, far={"CCC"}, opened={"AAA"}, unpriced={"DDD"}, unread=WED,
        unreadable={"EEE": UnreadSplit(WED, None, "figures", THU), "FFF": UnreadSplit(WED, WED, "two_splits")},
        unapplied={"GGG": "unit split"}, caught_up={"AAA"}, lines=[{"kind": "dividend", "session": "2025-06-04"}])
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
        "AAA: the data file for 2025-06-05 lists a split that hasn't been applied to this strategy's account, so its "
        "share count may be wrong. SigmaRail has stopped trading AAA for the rest of this run. No order in it fills, and "
        "any protective stop no longer sells, even if its price is reached. Tell whoever runs the server.")
    two = paper_actions.split_unreadable_words("AAA", THU, UnreadSplit(WED, WED, "two_splits"), 0, None, [-1])
    assert two == (
        "AAA doesn't trade on 2025-06-05. Two different splits are listed for it on 2025-06-04, so SigmaRail can't apply "
        "it. Other stocks aren't affected. Its order to sell 1 share doesn't fill that day. You don't need to do "
        "anything.")
    assert "No cash was added, because SigmaRail has no price for AAA." in paper_actions.no_shares_left_words(
        "AAA", THU, 1.0, 20.0, 10, None)
    assert paper_actions.no_price_words("AAA", THU, 12, 48.0) == (
        "AAA: there is no price for 2025-06-05, and the strategy holds 12 shares. SigmaRail values them at the last "
        "close it has, $48.00, so the account's value may be out of date. Check whether AAA was renamed or stopped "
        "trading. If it was, tell whoever runs the server.")


def test_studios_copy_of_each_alert_is_the_engines_own():
    # Studio reads shares, prices and whether the ticker is held from these sentences.
    fixture = json.loads((Path(__file__).resolve().parents[1] /
                          "packages/webapp/src/sigmaRail/api/runnerAlerts.fixture.json").read_text(encoding="utf-8"))
    assert paper_actions.splits_unread_words(WED) == fixture["splits_unread"]
    assert paper_actions.far_open_words("AAA", WED, 5.0, 50.0, 10, 45.0) == fixture["far_open_held"]
    assert paper_actions.far_open_words("AAA", WED, 5.0, 50.0, 0, None) == fixture["far_open_not_held"]
    assert paper_actions.split_applied_words("AAA", WED, 2.0, 1.0, 10, 20, 45.0, 22.5) == fixture["split_applied"]
    assert paper_actions.split_applied_words("AAA", WED, 2.0, 1.0, 1, 2, None, None) == fixture["split_applied_no_stop"]
    assert paper_actions.no_shares_left_words("AAA", WED, 1.0, 20.0, 10, 25.0) == fixture["split_applied_no_shares"]
    assert paper_actions.no_shares_left_words("AAA", WED, 1.0, 20.0, 10, None) == fixture["split_applied_no_shares_no_price"]
    assert paper_actions.split_unreadable_words("AAA", THU, UnreadSplit(WED, WED, "figures"), 10, 45.0, []) == fixture["split_unreadable_held"]
    assert paper_actions.split_unreadable_words("AAA", THU, UnreadSplit(WED, WED, "two_splits"), 0, None, [5]) == fixture["split_unreadable_not_held"]
    undated = UnreadSplit(WED, None, "figures")
    assert paper_actions.split_unreadable_words("AAA", THU, undated, 10, 45.0, [-3]) == fixture["split_unreadable_no_date_held"]
    assert paper_actions.split_unreadable_words("AAA", THU, undated, 0, None, [5]) == fixture["split_unreadable_no_date_not_held"]
    assert paper_actions.action_not_applied_words("AAA", "stock dividend", WED, 10, 45.0) == fixture["action_not_applied_held"]
    assert paper_actions.action_not_applied_words("AAA", "unit split", WED, 0, None) == fixture["action_not_applied_not_held"]
    assert paper_actions.dividend_no_amount_words("AAA", WED) == fixture["dividend_no_amount"]
