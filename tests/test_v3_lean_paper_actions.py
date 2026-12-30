"""Splits and dividends on a paper account (ADR 0150 rules 3 and 8, #1581).

The world is ``tests.test_v3_lean_paper_account``'s. Wednesday is 2025-06-04: 10 AAA are held at a
last close of 50 with a stop at 45, and 1,000 of cash. LEAN's own split call is a copy there; that
the real one does the same only a LEAN run can prove.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest

from sigmarail_lab.v3 import morning_splits, paper_actions, paper_corporate_actions
from sigmarail_lab.v3.decision import OrderIntent
from sigmarail_lab.v3.live_protection import Waiting
from sigmarail_lab.v3.morning_splits import (
    ListedSplit,
    MorningList,
    UnappliedAction,
    UnreadableSplit,
)
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_paper_account import (  # noqa: F401
    FRI,
    MON,
    THU,
    WED,
    _alerts,
    _decided,
    _decides,
    _lines,
    _sessions,
    paper,
)

TUE = WED - timedelta(days=1)
STOP_10 = [("stop", "AAA", -10, "2025-06-04")]


def _list(world, day, *splits, since=None, unreadable=(), unapplied=()):
    morning_splits.write_list(world.project, day, since or WED - timedelta(days=30), MorningList(
        tuple(ListedSplit(*split) for split in splits), tuple(UnreadableSplit(*u) for u in unreadable),
        tuple(UnappliedAction(*a) for a in unapplied)))


def _no_list(world, *days):
    for day in days:
        morning_splits.list_path(world.project, day).unlink()


def _file(world, day, *, actions=None, closes=None, benchmark=(), index=True):
    """A session's data file, as the capture writes it."""
    as_of, folder = day.isoformat(), world.project / "capture"
    raw = json.dumps({
        "actions": {as_of: {t: [{"action": a, "value": v} for a, v in rows] for t, rows in (actions or {}).items()}},
        "bars": {as_of: {t: None if c is None else {"closeunadj": c} for t, c in (closes or {}).items()}},
        "benchmark": {as_of: {"ticker": "SPY", "closeunadj": 600.0,
                              "actions": [{"action": a, "value": v} for a, v in benchmark]}}}).encode()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{as_of}.json").write_bytes(raw)
    if index:
        with (folder / "index.jsonl").open("a") as lines:
            lines.write(json.dumps({"date": as_of, "sha256": "sha256:" + hashlib.sha256(raw).hexdigest()}) + "\n")


def _security(world, ticker="AAA"):
    return world.algorithm.Securities[world.broker.symbols[ticker]]


def _priced(world, price=50.0):
    _security(world).Price = price
    return world


def _held(paper, **account):  # noqa: F811
    """10 AAA through Wednesday's decision, saved with their stop at the broker."""
    first = _priced(_decided(paper, cash=1000.0, stops={"AAA": 45.0}, AAA=10, **account))
    first.algorithm._protection_pass()
    assert first.waiting() == STOP_10
    return first


def _moved(world):
    """The broker accepts the replaced stop."""
    for order_id in sorted(world.broker.pending_update):
        world.broker.confirm_update(order_id)


def _no_exit(monkeypatch):
    """What the engine says as it ends its process, which goes on here."""
    ended = []
    monkeypatch.setattr(paper_corporate_actions, "end_process", ended.append)
    return ended


def _messages(world, kind):
    return [line["message"] for line in _lines(world.monitor / "alerts.jsonl") if line["kind"] == kind]


# ----- the morning's splits --------------------------------------------------------------------------


@pytest.mark.parametrize("new, old, shares, stop, cash", [
    (2, 1, 20, 22.5, 1000.0),
    (3, 2, 15, 30.0, 1000.0),
    (1, 4, 2, 180.0, 1100.0),  # 2.5 shares: 2, and half of one at 200 in cash
], ids=["2-for-1", "3-for-2", "1-for-4"])
def test_a_split_after_the_start_changes_the_shares_and_the_stop_once_also_after_restarts(
        paper, new, old, shares, stop, cash):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", new, old))
    first.at(THU, "09:01")
    for _ in range(3):
        first.algorithm._protection_pass()
        _moved(first)
    assert first.amounts() == (cash, 0.0, {"AAA": shares}) and first.stops() == [(shares, stop)]

    for clock in ("09:05", "09:10"):  # two restarts the same morning
        again = paper(THU, clock)
        again.algorithm._protection_pass()
        _moved(again)
        assert again.amounts() == (cash, 0.0, {"AAA": shares}) and again.stops() == [(shares, stop)]
    assert _messages(again, "split_applied") == [paper_actions.split_applied_words(
        "AAA", THU, new, old, 10, shares, 45.0, stop)]


def test_a_split_while_the_engine_was_down_is_applied_when_it_starts_days_later(paper):  # noqa: F811
    first = _held(paper)
    _list(first, MON, (THU, "AAA", 2, 1), (MON, "AAA", 3, 1), since=THU)
    again = paper(MON, "08:30")
    again.algorithm._protection_pass()
    _moved(again)
    assert again.amounts() == (1000.0, 0.0, {"AAA": 60})  # 10 x 2 x 3
    assert again.stops() == [(60, 7.5)]
    assert _messages(again, "split_applied") == [
        paper_actions.split_applied_words("AAA", THU, 2, 1, 10, 20, 45.0, 22.5),
        paper_actions.split_applied_words("AAA", MON, 3, 1, 20, 60, 22.5, 7.5)]


def test_a_stop_in_the_middle_of_a_split_leaves_a_saved_account_that_applies_it_once(paper, monkeypatch):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", 2, 1))
    first.at(THU, "09:01")

    def stops(*note):
        raise RuntimeError("stopped")
    note, first.algorithm._note_split = first.algorithm._note_split, stops
    ended = _no_exit(monkeypatch)
    with pytest.raises(RuntimeError, match="stopped"):
        first.algorithm._protection_pass()
    assert ended == ["SigmaRail v3: the morning's splits couldn't be applied in full, so the engine stops and its "
                     "restart applies all of it (RuntimeError: stopped)"]
    # Were the process to go on, it would apply, save and fill nothing.
    first.algorithm._note_split = note
    first.trade("AAA", "09:30", 24.0, 24.0, 24.0, 24.0, day=THU)
    first.run(THU, "09:02", "09:32")
    assert first.amounts()[2] == {"AAA": 20} and first.fills == []
    assert first.saved()["holdings"][0]["quantity"] == 10 and _messages(first, "split_applied") == []

    again = paper(THU, "09:05")
    again.algorithm._protection_pass()
    assert again.amounts() == (1000.0, 0.0, {"AAA": 20})


def test_a_reverse_split_that_leaves_no_share_says_so_with_its_cash_and_nothing_of_a_stop(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", 1, 20))
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    assert first.amounts() == (1500.0, 0.0, {})  # half a share at 1,000
    assert _messages(first, "split_applied") == [
        "AAA: a 1-for-20 split took effect on 2025-06-05. The strategy's 10 shares came to less than one new share, so "
        "it now holds none. $500.00 was added to its cash instead. This isn't a trade: no order was placed. You don't "
        "need to do anything."]


def test_a_reverse_split_without_a_price_says_no_cash_was_added(paper):  # noqa: F811
    first = _held(paper)
    first.algorithm._set_lean_price(first.algorithm._symbols["AAA"], 0.0)
    _list(first, THU, (THU, "AAA", 1, 20))
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    assert first.amounts() == (1000.0, 0.0, {})
    assert ["No cash was added, because SigmaRail has no price for AAA." in m
            for m in _messages(first, "split_applied")] == [True]


def test_a_waiting_sale_is_rescaled_once(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", 2, 1))
    protection = first.algorithm._live_protection()
    protection.held_sales["AAA"] = [Waiting(OrderIntent("AAA", -4, "moo", "v3:sell"), THU, {})]
    first.at(THU, "08:59")
    for _ in range(2):
        first.algorithm._live_protection().run(lambda: first.algorithm._morning_splits(first.algorithm.Time))
    assert [w.intent.quantity for w in protection.held_sales["AAA"]] == [-8]


def test_the_last_close_and_the_first_minute_agree_after_a_split(paper):  # noqa: F811
    first = _held(paper)
    _file(first, WED, closes={"AAA": 50.0})
    _list(first, THU, (THU, "AAA", 2, 1))
    first.trade("AAA", "09:30", 25.2, 25.4, 25.1, 25.3, day=THU)
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    assert _security(first).Price == 25.0
    assert first.algorithm._splits_after(WED) == {"AAA": 2.0}  # what divides the file's close of 50
    first.run(THU, "09:29", "09:32")
    assert _security(first).Price == 25.3
    assert first.fills == [] and _messages(first, "far_open") == []


def test_the_old_stop_does_not_fill_on_the_new_price(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", 2, 1))
    first.trade("AAA", "09:30", 25.2, 25.4, 25.1, 25.3, day=THU)
    first.trade("AAA", "09:31", 22.4, 22.4, 22.4, 22.4, day=THU)
    first.run(THU, "09:29", "09:32")  # the broker hasn't accepted the new stop: 45 is still its price
    assert first.fills == [] and first.broker.pending_update
    again = paper(THU, "09:32", first.trades)  # nor after a restart before it did
    again.run(THU, "09:32", "09:33")
    assert again.fills == [] and again.stops() == [(20, 22.5)]
    _moved(first)
    first.trade("AAA", "09:33", 22.4, 22.4, 22.4, 22.4, day=THU)
    first.run(THU, "09:32", "09:36")
    assert [(kind, shares) for _, kind, shares, _ in first.fills] == [("protective_stop", -20)]


# ----- no list ---------------------------------------------------------------------------------------


def test_without_a_list_the_decision_waits_and_is_made_when_it_comes(paper):  # noqa: F811
    first = _decides(_priced(paper(WED, "08:59", cash=1000.0)))
    _file(first, TUE)
    _no_list(first, WED)
    first.algorithm._decide_session()
    first.at(WED, "09:01")
    first.algorithm._protection_pass()
    assert first.algorithm._runtime.fired == [] and _sessions(first) == [] and _alerts(first) == []
    _list(first, WED)  # empty: a valid answer
    first.at(WED, "09:02")
    first.algorithm._protection_pass()
    assert first.waiting() == [("moo", "BBB", 5, "2025-06-04")] and _sessions(first) == []


def test_a_day_without_a_list_trades_nothing_with_one_alert_and_the_next_list_covers_it(paper):  # noqa: F811
    first = _held(paper)
    _no_list(first, THU)
    first.trade("AAA", "09:30", 24.0, 24.0, 24.0, 24.0, day=THU)  # below 45: the split is in the price
    first.trade("AAA", "09:30", 21.0, 21.5, 20.5, 21.0, day=FRI)
    first.at(THU, "09:00")
    first.algorithm._decide_session()
    first.run(THU, "09:24", "09:35")
    assert first.fills == [] and first.stops() == [(10, 45.0)]
    assert _sessions(first)[-1] == ("2025-06-05", paper_actions.SPLITS_UNREAD_REASON)

    again = paper(THU, "09:40", first.trades)  # a restart that day changes nothing
    again.run(THU, "09:40", "09:42")
    assert again.fills == [] and _alerts(again) == [("splits_unread", None, "2025-06-05")]
    assert _messages(again, "splits_unread") == [paper_actions.splits_unread_words(THU)]

    # Friday's list has Thursday's split. LEAN's price of 24 is from Thursday, so in new shares.
    _list(again, FRI, (THU, "AAA", 2, 1), since=THU)
    again.at(FRI, "09:01")
    again.algorithm._protection_pass()
    _moved(again)
    assert again.stops() == [(20, 22.5)] and _security(again).Price == 24.0
    again.run(FRI, "09:29", "09:33")
    assert [(kind, shares) for _, kind, shares, _ in again.fills] == [("protective_stop", -20)]


# ----- a split that can't be read -------------------------------------------------------------------


def _unread_thursday(paper):  # noqa: F811
    """AAA's split of Thursday can't be read; BBB's can. AAA's price is already in new shares."""
    first = _held(paper, BBB=4)
    _security(first, "BBB").Price = 20.0
    _list(first, THU, (THU, "BBB", 2, 1), unreadable=[("AAA", THU, "figures")])
    first.trade("AAA", "09:30", 24.0, 24.0, 24.0, 24.0, day=THU)
    first.trade("BBB", "09:30", 10.0, 10.0, 10.0, 10.0, day=THU)
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    return first


def test_a_split_that_cant_be_read_stops_only_its_ticker_that_day_with_one_alert(paper):  # noqa: F811
    first = _unread_thursday(paper)
    first.place("moo", 3)
    first.place("moo", 1, "BBB")
    first.run(THU, "09:24", "09:33")
    assert [(kind, shares) for _, kind, shares, _ in first.fills] == [("moo", 1)]
    assert first.amounts()[2] == {"AAA": 10, "BBB": 9}
    words = ("AAA doesn't trade on 2025-06-05. The split listed for it on 2025-06-05 has figures that can't be read, so "
             "SigmaRail can't apply it. Other stocks aren't affected. The strategy still holds 10 shares, and that count "
             "doesn't include the split. Its protective stop at $45.00 doesn't act that day: it won't sell, even if its "
             "price is reached. Its order to buy 3 shares doesn't fill that day. Tell whoever runs the server before the "
             "next session.")
    assert _messages(first, "split_unreadable") == [words] and _messages(first, "far_open") == []
    again = paper(THU, "09:40", first.trades)
    again.run(THU, "09:40", "09:42")
    assert _messages(again, "split_unreadable") == [words]


def test_the_next_list_applies_the_split_once_it_can_be_read_and_the_ticker_trades(paper):  # noqa: F811
    first = _unread_thursday(paper)
    first.run(THU, "09:24", "09:33")
    _file(first, THU, closes={"AAA": 24.0, "BBB": 10.0},
          actions={"AAA": [("split", 2.0), ("dividend", 0.1)], "BBB": [("split", 2.0)]})
    assert first.algorithm._actions.record.ask_from() == THU
    _list(first, FRI, (THU, "AAA", 2, 1), (THU, "BBB", 2, 1), since=THU)  # BBB's again: applied already
    again = paper(FRI, "09:01", first.trades)
    again.algorithm._protection_pass()
    _moved(again)
    assert again.amounts()[2] == {"AAA": 20, "BBB": 8} and (20, 22.5) in again.stops()
    _settle(again, THU)
    assert _messages(again, "split_not_applied") == [] and again.amounts()[0] == 1002.0  # 20 x 0.10
    again.trade("AAA", "09:30", 22.0, 22.0, 22.0, 22.0, day=FRI)
    again.run(FRI, "09:29", "09:32")
    assert [(kind, shares) for _, kind, shares, _ in again.fills] == [("protective_stop", -20)]
    assert _messages(again, "split_applied")[-1] == paper_actions.split_applied_words("AAA", THU, 2, 1, 10, 20, 45.0, 22.5)


def test_a_split_still_unreadable_the_next_morning_keeps_the_ticker_stopped(paper):  # noqa: F811
    first = _unread_thursday(paper)
    first.run(THU, "09:24", "09:33")
    _list(first, FRI, unreadable=[("AAA", THU, "figures")], since=THU)
    first.trade("AAA", "09:30", 24.0, 24.0, 24.0, 24.0, day=FRI)
    first.run(FRI, "09:01", "09:33")
    assert first.fills == [] and first.stops()[0] == (10, 45.0)
    assert len(_messages(first, "split_unreadable")) == 2  # one a session
    _file(first, THU, closes={"AAA": 24.0})  # settled without the split: the old stop still can't fill
    _settle(first, THU)
    _list(first, MON, (THU, "AAA", 2, 1), since=THU)
    first.trade("AAA", "09:30", 24.0, 24.0, 24.0, 24.0, day=MON)
    first.run(MON, "09:01", "09:33")
    assert first.amounts()[2] == {"AAA": 20, "BBB": 8} and first.fills == []


def _between_two_unreadable_mornings(paper, ex_date=THU):  # noqa: F811
    """AAA can't be read on Thursday or on Friday. Thursday's file, read at Friday's decision, has its
    2-for-1 split and a dividend of 0.10 a new share, and one of 0.25 for BBB."""
    first = _unread_thursday(paper)
    first.run(THU, "09:24", "09:33")
    _file(first, WED, closes={"AAA": 50.0, "BBB": 20.0})
    _file(first, THU, closes={"AAA": 24.0, "BBB": 10.0}, benchmark=[("dividend", 1.5)],
          actions={"AAA": [("split", 2.0), ("dividend", 0.1)], "BBB": [("split", 2.0), ("dividend", 0.25)]})
    _list(first, FRI, unreadable=[("AAA", ex_date, "figures")], since=THU)
    first.trade("AAA", "09:30", 24.0, 24.0, 24.0, 24.0, day=FRI)
    first.at(FRI, "09:01")
    first.algorithm._protection_pass()
    _settle(first, THU)
    first.run(FRI, "09:24", "09:33")
    _file(first, FRI, closes={"AAA": 24.0, "BBB": 10.0})
    return first


@pytest.mark.parametrize("ex_date", [THU, None], ids=["figures", "no-day"])
@pytest.mark.parametrize("restarted", [False, True], ids=["running", "restarted"])
def test_a_split_the_file_has_first_is_applied_once_by_the_list_that_can_be_read(paper, restarted, ex_date):  # noqa: F811
    first = _between_two_unreadable_mornings(paper, ex_date)
    # BBB's 8 new shares are paid. AAA's count isn't known, so neither its split nor its dividend is taken.
    assert first.fills == [] and first.amounts() == (1002.0, 0.0, {"AAA": 10, "BBB": 8})
    assert _messages(first, "split_not_applied") == [] and first.stops()[0] == (10, 45.0)
    _list(first, MON, (THU, "AAA", 2, 1), (THU, "BBB", 2, 1), since=THU)
    again = paper(MON, "09:01", first.trades) if restarted else first
    again.at(MON, "09:01")
    again.algorithm._protection_pass()
    _moved(again)
    assert again.amounts()[2] == {"AAA": 20, "BBB": 8} and (20, 22.5) in again.stops()
    benchmark = []
    again.algorithm._take_benchmark = lambda as_of, _: benchmark.append(as_of)
    for _ in range(2):
        _settle(again, FRI)
    assert again.amounts()[0] == 1004.0 and benchmark == []  # and 20 x 0.10, once
    assert _messages(again, "split_not_applied") == [] and _messages(again, "split_applied") == [
        paper_actions.split_applied_words("BBB", THU, 2, 1, 4, 8, None, None),
        paper_actions.split_applied_words("AAA", THU, 2, 1, 10, 20, 45.0, 22.5)]
    assert [(line["symbol"], line["quantity_after"]) for line in _index(again, "dividend")] == [("BBB", 8), ("AAA", 20)]
    assert again.saved()["corporate_actions"]["sessions"].keys() == {"2025-06-09"}
    assert again.algorithm._actions.record.held_on()["2025-06-05"] == ["AAA", "BBB"]
    again.trade("AAA", "09:30", 22.0, 22.0, 22.0, 22.0, day=MON)
    again.run(MON, "09:29", "09:32")
    assert [(kind, shares) for _, kind, shares, _ in again.fills] == [("protective_stop", -20)]


def test_a_split_the_file_has_and_the_next_list_no_longer_names_stops_the_ticker(paper):  # noqa: F811
    first = _between_two_unreadable_mornings(paper)
    assert first.amounts()[0] == 1002.0 and _messages(first, "split_not_applied") == []  # not judged yet
    assert first.algorithm._actions.record.held_on()["2025-06-05"] == ["AAA", "BBB"]
    _list(first, MON, (THU, "BBB", 2, 1), since=THU)
    first.at(MON, "09:01")
    first.algorithm._protection_pass()
    for _ in range(2):
        _settle(first, FRI)
    assert first.amounts() == (1003.0, 0.0, {"AAA": 10, "BBB": 8})  # 10 x 0.10
    assert _messages(first, "split_not_applied") == [paper_actions.split_not_applied_words("AAA", THU)]


def test_an_unreadable_split_of_a_ticker_neither_held_nor_ordered_raises_no_alert(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, unreadable=[("BBB", None, "figures"), ("ZZZ", THU, "two_splits")])
    first.trade("AAA", "09:30", 44.0, 44.0, 44.0, 44.0, day=THU)
    first.run(THU, "09:01", "09:33")
    assert [(kind, shares) for _, kind, shares, _ in first.fills] == [("protective_stop", -10)]
    assert _messages(first, "split_unreadable") == []


# ----- a stock dividend or a unit split --------------------------------------------------------------


def test_a_stock_dividend_stops_a_held_ticker_for_the_rest_of_the_run_with_one_alert(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, unapplied=[(THU, "AAA", "stock dividend")])
    first.trade("AAA", "09:30", 44.0, 44.0, 44.0, 44.0, day=THU)
    first.trade("AAA", "09:30", 44.0, 44.0, 44.0, 44.0, day=FRI)
    first.run(THU, "09:01", "09:33")
    _file(first, THU, closes={"AAA": 44.0}, actions={"AAA": [("split", 1.05)]})
    again = paper(FRI, "09:01", first.trades)
    again.algorithm._protection_pass()
    _settle(again, THU)
    again.run(FRI, "09:01", "09:33")
    assert again.fills == [] and again.amounts() == (1000.0, 0.0, {"AAA": 10})
    assert _messages(again, "split_not_applied") == []
    assert _messages(again, "action_not_applied") == [
        "AAA: a stock dividend is listed for 2025-06-05. A paper run doesn't apply one, so the strategy's count of 10 "
        "shares may be wrong. SigmaRail has stopped trading AAA for the rest of this run. No order in it fills. Its "
        "protective stop at $45.00 no longer sells, even if its price is reached. The shares stay in the account. To "
        "trade AAA again, start a new paper run."]


@pytest.mark.parametrize("ordered", [True, False])
def test_a_unit_split_stops_a_ticker_that_isnt_held_only_when_it_was_ordered_that_day(paper, ordered):  # noqa: F811
    first = _held(paper)
    _list(first, THU, unapplied=[(THU, "BBB", "unit split")])
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    if ordered:
        first.place("moo", 2, "BBB")
    first.trade("BBB", "09:30", 20.0, 20.0, 20.0, 20.0, day=THU)
    first.trade("BBB", "09:30", 20.0, 20.0, 20.0, 20.0, day=FRI)
    first.run(THU, "09:24", "09:33")
    assert first.fills == [] and _messages(first, "action_not_applied") == ([
        "BBB: a unit split is listed for 2025-06-05. A paper run doesn't apply one, so SigmaRail has stopped trading BBB "
        "for the rest of this run. The strategy holds none of it, and its order doesn't fill. You don't need to do "
        "anything."] if ordered else [])
    first.at(FRI, "09:01")
    first.algorithm._protection_pass()
    first.place("moo", 2, "BBB")
    first.run(FRI, "09:24", "09:33")
    assert [shares for *_, shares, _ in first.fills] == ([] if ordered else [2])


@pytest.mark.parametrize("ex_date", [THU, None], ids=["figures", "no-day"])
@pytest.mark.parametrize("action", ["stock dividend", "unit split"])
def test_an_action_first_readable_a_day_late_stops_the_held_ticker_with_its_alert(paper, action, ex_date):  # noqa: F811
    first = _held(paper)
    _list(first, THU, unreadable=[("AAA", ex_date, "figures")])
    first.run(THU, "09:01", "09:33")
    _list(first, FRI, unapplied=[(THU, "AAA", action)], since=THU)
    first.trade("AAA", "09:30", 44.0, 44.0, 44.0, 44.0, day=FRI)
    first.run(FRI, "09:01", "09:33")
    assert first.fills == [] and first.amounts() == (1000.0, 0.0, {"AAA": 10})
    assert _messages(first, "action_not_applied") == [paper_actions.action_not_applied_words("AAA", action, THU, 10, 45.0)]
    assert first.algorithm._actions.record.stopped == {"AAA"}


def test_an_action_first_readable_a_day_late_leaves_a_ticker_not_held_trading(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, unreadable=[("BBB", None, "figures")])
    first.run(THU, "09:01", "09:33")
    _list(first, FRI, unapplied=[(THU, "BBB", "stock dividend")], since=THU)
    first.at(FRI, "09:01")
    first.algorithm._protection_pass()
    first.place("moo", 2, "BBB")
    first.trade("BBB", "09:30", 20.0, 20.0, 20.0, 20.0, day=FRI)
    first.run(FRI, "09:24", "09:33")
    assert [(kind, shares) for _, kind, shares, _ in first.fills] == [("moo", 2)]
    assert _messages(first, "action_not_applied") == []


# ----- an open far from the last close ---------------------------------------------------------------


@pytest.mark.parametrize("opens, trades", [(29.5, False), (30.5, True), (84.5, True), (85.5, False)],
                         ids=["59%", "61%", "169%", "171%"])
def test_a_ticker_that_opens_far_from_its_last_close_does_not_trade_that_day(paper, opens, trades):  # noqa: F811
    first = _held(paper)
    _file(first, TUE, closes={"AAA": 50.0})
    first.place("moo", 3)
    first.trade("AAA", "09:30", opens, opens, opens, opens)
    first.trade("AAA", "09:31", 46.0, 46.0, 46.0, 46.0)
    first.run(WED, "09:29", "09:33")
    if trades:
        assert ("moo", 3) in [(kind, shares) for _, kind, shares, _ in first.fills]
        assert _alerts(first) == []
        return
    assert first.fills == [] and _messages(first, "far_open") == [
        paper_actions.far_open_words("AAA", WED, opens, 50.0, 10, 45.0)]
    again = paper(WED, "09:40", first.trades)
    again.run(WED, "09:40", "09:42")
    assert again.fills == [] and len(_messages(again, "far_open")) == 1


def test_a_listed_split_explains_the_open(paper):  # noqa: F811
    first = _held(paper)
    _file(first, WED, closes={"AAA": 50.0})
    _list(first, THU, (THU, "AAA", 4, 1))
    first.trade("AAA", "09:30", 12.6, 12.6, 12.6, 12.6, day=THU)
    first.run(THU, "09:29", "09:32")
    assert _messages(first, "far_open") == [] and first.algorithm._actions.record.far == set()


# ----- the sessions' data files ----------------------------------------------------------------------


def _settle(world, previous):
    world.algorithm._live_protection().run(lambda: world.algorithm._actions.settle_files(previous))


def test_a_dividend_is_added_once_for_the_shares_held_before_the_open(paper):  # noqa: F811
    first = _held(paper, BBB=4)
    _security(first, "BBB").Price = 20.0
    first.place("moo", 5, "BBB")  # bought at the open of the ex-date: no dividend for these
    first.trade("BBB", "09:30", 20.0, 20.0, 20.0, 20.0)
    first.run(WED, "09:29", "09:32")
    assert first.amounts() == (900.0, 0.0, {"AAA": 10, "BBB": 9})
    _file(first, WED, closes={"AAA": 50.0, "BBB": 20.0},
          actions={"AAA": [("dividend", 0.5)], "BBB": [("dividend", 0.25)], "SATS": [("dividend", 9.0)]})
    first.at(THU, "09:01")
    for _ in range(2):
        _settle(first, WED)
    assert first.amounts()[0] == 906.0  # 10 x 0.50 + 4 x 0.25
    again = paper(THU, "09:05")
    again.algorithm._protection_pass()
    _settle(again, WED)
    assert again.amounts()[0] == 906.0


def test_a_dividend_of_unknown_amount_adds_nothing_and_says_so_once(paper):  # noqa: F811
    first = _held(paper)
    _file(first, WED, closes={"AAA": 50.0}, actions={"AAA": [("dividend", None)]})
    first.at(THU, "09:01")
    _settle(first, WED)
    _settle(first, WED)
    assert first.amounts()[0] == 1000.0
    assert _messages(first, "dividend_no_amount") == [
        "AAA: a dividend is listed for 2025-06-04, but its amount isn't known. No cash is added for it. If the amount "
        "arrives later, another alert says so, but it isn't added to this run's cash. You don't need to do anything now."]


def test_an_error_between_two_dividends_pays_neither_and_the_restart_pays_both_once(paper, monkeypatch):  # noqa: F811
    first = _held(paper, BBB=4)
    _file(first, WED, closes={"AAA": 50.0, "BBB": 20.0},
          actions={"AAA": [("dividend", 0.5)], "BBB": [("dividend", 0.25)]})
    first.at(THU, "09:01")
    ended, pay = _no_exit(monkeypatch), first.algorithm._actions._pay

    def stops(day, ticker, *paid):
        if ticker == "BBB":
            raise RuntimeError("stopped")
        pay(day, ticker, *paid)
    first.algorithm._actions._pay = stops
    with pytest.raises(RuntimeError, match="stopped"):
        _settle(first, WED)
    first.algorithm._account.save()
    assert len(ended) == 1
    again = paper(THU, "09:05")
    _settle(again, WED)
    assert again.amounts()[0] == 1006.0


def _index(world, *kinds):
    return [line for line in world.algorithm._read_paper_index() if line["kind"] in kinds]


def test_each_split_and_dividend_has_one_line_in_the_sessions_index_also_after_a_crash(paper, monkeypatch):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", 2, 1))
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    _file(first, WED, closes={"AAA": 50.0})
    _file(first, THU, closes={"AAA": 25.0}, actions={"AAA": [("dividend", 0.1), ("split", 2.0)]})
    split = {"kind": "split", "seq": 1, "session": "2025-06-05", "symbol": "AAA", "split_factor": 0.5, "reference_price": 50.0,
             "quantity_after": 20, "cash_after": 1000.0}
    dividend = {"kind": "dividend", "seq": 2, "session": "2025-06-05", "symbol": "AAA", "distribution": 0.1,
                "reference_price": None, "quantity_after": 20, "cash_after": 1002.0}
    assert _index(first, "split", "dividend") == [split]
    first.at(FRI, "09:01")
    first.algorithm._protection_pass()
    append = first.algorithm._append_paper_index

    def written_then_stopped(line):
        append(line)
        raise OSError("stopped")
    monkeypatch.setattr(first.algorithm, "_append_paper_index", written_then_stopped)
    with pytest.raises(OSError, match="stopped"):
        _settle(first, THU)
    assert first.saved()["corporate_actions"]["lines"] == [dividend]
    again = paper(FRI, "09:05")
    again.algorithm._protection_pass()
    assert _index(again, "split", "dividend") == [split, dividend]
    assert again.saved()["corporate_actions"]["lines"] == []


def test_a_split_in_both_the_list_and_the_data_file_is_applied_once(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", 2, 1))
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    _file(first, WED, closes={"AAA": 50.0})
    # The dividend is per share after the split: 20 x 0.10.
    _file(first, THU, closes={"AAA": 25.0}, actions={"AAA": [("dividend", 0.1), ("split", 2.0)]})
    first.at(FRI, "09:01")
    first.algorithm._protection_pass()
    _settle(first, THU)
    assert first.amounts() == (1002.0, 0.0, {"AAA": 20})
    assert _messages(first, "split_not_applied") == []
    # Who held what before each open stays known, for an action that arrives late.
    saved = paper(FRI, "09:02", first.trades).saved()["corporate_actions"]
    assert saved["settled"] == {"2025-06-04": ["AAA"], "2025-06-05": ["AAA"]}
    assert paper_actions.CorporateActions.from_json(saved).held_on() == {
        "2025-06-04": ["AAA"], "2025-06-05": ["AAA"], "2025-06-06": ["AAA"]}


@pytest.mark.parametrize("value", [2.0, None])
def test_a_split_only_the_data_file_has_stops_trading_in_that_ticker(paper, value):  # noqa: F811
    first = _held(paper)
    _file(first, WED, closes={"AAA": 25.0}, actions={"AAA": [("split", value)]})
    first.at(THU, "09:01")
    _settle(first, WED)
    assert first.amounts() == (1000.0, 0.0, {"AAA": 10})
    assert _messages(first, "split_not_applied") == [paper_actions.split_not_applied_words("AAA", WED)]
    again = paper(FRI, "09:29")
    again.trade("AAA", "09:30", 40.0, 40.0, 40.0, 40.0, day=FRI)
    again.run(FRI, "09:29", "09:32")
    assert again.fills == [] and len(_messages(again, "split_not_applied")) == 1


def test_a_split_and_the_benchmarks_actions_in_a_skipped_session_count_once_at_the_next_decision(paper):  # noqa: F811
    first = _held(paper)
    _list(first, THU, (THU, "AAA", 2, 1))
    first.at(THU, "09:01")
    first.algorithm._protection_pass()
    first.algorithm._benchmark = {"closes": [], "corporate_actions": []}
    _file(first, THU, closes={"AAA": 25.0}, actions={"AAA": [("split", 2.0)]}, benchmark=[("split", 4.0)])
    first.at(MON, "09:01")
    first.algorithm._protection_pass()
    _file(first, FRI, closes={"AAA": 25.0})  # Wednesday's file is missing, so it stays to be settled
    for _ in range(2):
        _settle(first, FRI)
    assert first.amounts() == (1000.0, 0.0, {"AAA": 20})
    assert first.algorithm._benchmark == {
        "closes": [{"session": "2025-06-05", "close": 600.0}],
        "corporate_actions": [{"session": "2025-06-05", "type": "split", "split_factor": 0.25,
                               "reference_price": None}]}
    assert list(first.algorithm._actions.record.sessions) == [WED, MON]


def test_a_held_ticker_without_a_price_raises_one_alert_until_its_price_is_back(paper):  # noqa: F811
    first = _held(paper)
    first.algorithm._runtime.book.last_prices["AAA"] = 50.0
    _file(first, WED, closes={"AAA": None})
    _file(first, THU, closes={})
    for day, previous in ((THU, WED), (FRI, THU)):
        first.at(day, "09:01")
        first.algorithm._protection_pass()
        _settle(first, previous)
    assert _messages(first, "no_price") == [paper_actions.no_price_words("AAA", WED, 10, 50.0)]


def test_a_data_file_that_is_not_the_indexs_is_not_used(paper):  # noqa: F811
    first = _held(paper)
    _file(first, WED, closes={"AAA": 50.0})
    _file(first, WED, closes={"AAA": 50.0}, actions={"AAA": [("dividend", 0.5)]}, index=False)
    first.at(THU, "09:01")
    _settle(first, WED)
    assert first.amounts()[0] == 1000.0 and list(first.algorithm._actions.record.sessions) == [WED]


def test_the_decision_takes_the_files_before_it_reads_the_account(paper):  # noqa: F811
    first = _held(paper)
    _file(first, WED, closes={"AAA": 50.0}, actions={"AAA": [("dividend", 0.5)]})
    _decides(first, THU)
    seen = []
    first.algorithm._decide = lambda context: seen.append(first.amounts()[0]) or []
    first.algorithm._decide_session()
    assert seen == [1005.0]
