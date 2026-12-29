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

from sigmarail_lab.v3 import morning_splits, paper_actions
from sigmarail_lab.v3.decision import OrderIntent
from sigmarail_lab.v3.live_protection import Waiting
from sigmarail_lab.v3.morning_splits import ListedSplit
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_paper_account import (  # noqa: F401
    FRI, MON, THU, WED, _alerts, _decided, _decides, _lines, _sessions, paper)

TUE = WED - timedelta(days=1)
STOP_10 = [("stop", "AAA", -10, "2025-06-04")]


def _list(world, day, *splits, since=None):
    morning_splits.write_list(world.project, day, since or WED - timedelta(days=30),
                              tuple(ListedSplit(*split) for split in splits))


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
    first.algorithm._note_split = stops
    with pytest.raises(RuntimeError, match="stopped"):
        first.algorithm._protection_pass()
    first.algorithm._account.save()
    assert first.saved()["holdings"][0]["quantity"] == 10

    again = paper(THU, "09:05")
    again.algorithm._protection_pass()
    assert again.amounts() == (1000.0, 0.0, {"AAA": 20})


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


def test_a_dividend_of_unknown_amount_adds_nothing(paper):  # noqa: F811
    first = _held(paper)
    _file(first, WED, closes={"AAA": 50.0}, actions={"AAA": [("dividend", None)]})
    first.at(THU, "09:01")
    _settle(first, WED)
    assert first.amounts()[0] == 1000.0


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
