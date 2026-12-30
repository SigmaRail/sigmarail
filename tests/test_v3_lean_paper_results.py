"""The result lines of a paper run's sessions index (ADR 0161, #1654): one ``close`` line a
session, an ``order`` line for each status change that is no fill, ``seq`` and ``order_ref``,
and the ``void`` lines of a restart.

The world is ``tests.test_v3_lean_paper_account``'s: Wednesday is 2025-06-04, the broker and the
clock are copies, and the files are real. What LEAN's own brokerage reports as ``BrokerId`` only
a LEAN run can prove.
"""

from __future__ import annotations

import json
import types
from datetime import timedelta

import pytest

from sigmarail_lab.live.alpaca import Keys
from sigmarail_lab.live.minute_prices import MinutePriceSource
from sigmarail_lab.v3 import account_file, morning_splits, paper_account, paper_clock
from sigmarail_lab.v3.decision import OrderIntent
from sigmarail_lab.v3.morning_splits import ListedSplit, MorningList, UnreadableSplit
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_paper_account import (  # noqa: F401
    FRI,
    PACKAGE,
    THU,
    WED,
    _decided,
    _first_day,
    _limit_of_4,
    _lines,
    paper,
)

TUE = WED - timedelta(days=1)


def _index(world, *kinds):
    lines = _lines(world.results / "sessions" / "index.json")
    return [line for line in lines if not kinds or line["kind"] in kinds]


def _limit(world, quantity=3, ticker="BBB"):
    """A day's limit order, placed as the engine places a decision's."""
    return world.algorithm._submit(OrderIntent(ticker, quantity, "limit_day", "v3:order", limit=19.0), WED)


def _order(seq, order_id, status, at, *, ref=None, kind="order", message="", **more):
    return {"kind": kind, "seq": seq, "order_ref": seq if ref is None else ref, "session": "2025-06-04",
            "order_id": order_id, "symbol": "BBB", "order_type": "limit_day", "quantity": 3, "tag": "v3:order",
            "setup": None, "BrokerId": [], "time": f"2025-06-04T{at}", "processed_at": f"2025-06-04T{at}",
            "status": status, "fill_price": 0.0, "fill_quantity": 0, "fee": 0.0, "message": message, **more}


def _dies(world):
    """The process ends here: nothing it does from now on reaches the saved account."""
    world.algorithm._account.save = lambda: None


# ----- the close line --------------------------------------------------------------------------------


def test_a_session_has_one_close_line_with_the_equity_and_all_the_cash(paper):  # noqa: F811
    first = _first_day(paper)  # 1,000 of cash; 5 BBB bought at 20, 4 SATS sold at 25
    first.algorithm.Portfolio.TotalPortfolioValue = 1600.0
    first.run(WED, "09:29", "09:32")
    assert first.amounts()[:2] == (900.0, 100.0)  # the sale's 100 hasn't settled
    first.run(WED, "15:58", "16:10")

    close = {"kind": "close", "seq": 3, "session": "2025-06-04", "time": "2025-06-04T16:00:00",
             "equity": 1600.0, "cash": 1000.0}
    assert _index(first, "close") == [close]
    # the two fills came before it, and the day's order expires after it
    assert [(line["kind"], line["seq"]) for line in _index(first) if "seq" in line] == [
        ("fill", 1), ("fill", 2), ("close", 3), ("expired", 4)]
    assert first.saved()["results_seq"] == 4

    again = paper(WED, "16:20")
    again.run(WED, "16:20", "16:22")
    assert _index(again, "close", "void") == [close]


def test_a_session_nobody_priced_at_its_close_has_no_close_line_however_often_it_restarts(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.run(WED, "09:29", "09:32")
    again = paper(WED, "16:20")  # down from 09:32 through the close: the saved prices are the morning's
    again.run(WED, "16:20", "16:22")
    assert again.saved()["saved_at"] > "2025-06-04T20:20"  # saved after the close, and of no close price
    third = paper(WED, "16:25")
    third.run(WED, "16:25", "16:27")
    assert _index(third, "close") == []
    assert third.saved()["close_priced"] is None


def test_a_close_the_price_source_never_answered_for_has_no_close_line(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.run(WED, "15:57", "15:59")
    first.down = {"AAA"}  # asked at 16:00 and 16:01, and no answer comes
    first.run(WED, "15:59", "16:10")
    assert [at for at, _ in first.asks[-2:]] == ["16:00:10", "16:01:10"]
    assert _index(first, "close") == []
    assert first.saved()["close_priced"] is None


def test_a_close_priced_from_the_sessions_own_bars_is_kept_by_the_saved_account(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.trade("AAA", "15:58", 60.0, 60.5, 59.5, 60.0)
    first.run(WED, "15:58", "16:00")
    assert first.saved()["close_priced"] is None  # the asks so far were for minutes before the close
    first.run(WED, "16:00", "16:02")
    assert first.saved()["close_priced"] == "2025-06-04"


def test_a_ticker_held_with_no_bar_of_the_session_leaves_the_close_unknown(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.trade("AAA", "15:59", 60.0, 60.5, 59.5, 60.0, day=TUE)  # its last trade was yesterday
    first.run(WED, "15:58", "16:10")
    assert [at for at, _ in first.asks[-2:]] == ["16:00:10", "16:01:10"]  # asked, and answered with Tuesday's bar
    assert _index(first, "close") == []
    assert first.saved()["close_priced"] is None


@pytest.mark.parametrize(("restart", "last_trade"), [
    ("16:01", "15:59"),  # down through the close: the session's last bar finished before this process started
    ("15:50", "15:40"),  # back late in the session, and no trade after it
])
def test_a_restart_prices_the_close_from_the_sessions_last_bar_and_never_from_saved_prices(
        paper, restart, last_trade):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.trade("AAA", "09:30", 50.0, 50.5, 49.5, 50.0)
    first.run(WED, "09:29", "09:32")

    again = paper(WED, restart, first.trades)
    again.trade("AAA", last_trade, 61.0, 62.5, 60.5, 62.0)
    # the real source, started when this process did: it gives no bar that finished before then as new
    again.algorithm._price_source = MinutePriceSource("alpaca_iex", Keys("k", "s"), fetch=again._alpaca, now=again._now)
    given = []
    again.algorithm.Securities[again.broker.symbols["AAA"]].SetMarketPrice = given.append
    again.algorithm.Portfolio.TotalPortfolioValue = 1620.0  # LEAN's, at the 62 it was given
    again.run(WED, restart, "16:10")

    assert [(bar.Time.strftime("%H:%M"), bar.Close) for bar in given] == [(last_trade, 62.0)]
    assert again.algorithm._session_minutes().of("AAA") == ()  # no order can fill on that minute
    assert _index(again, "close") == [{"kind": "close", "seq": 1, "session": "2025-06-04",
                                       "time": "2025-06-04T16:00:00", "equity": 1620.0, "cash": 1000.0}]
    assert again.saved()["close_priced"] == "2025-06-04"


def _restarted(world, day, clock, second):
    """The process starts at this second, with a price source of its own that is as old as it is."""
    world.at(day, clock, second)
    world.algorithm.orders_at = world._on(day, "09:00")
    world.algorithm._price_source = MinutePriceSource("alpaca_iex", Keys("k", "s"), fetch=world._alpaca, now=world._now)
    given = []
    world.algorithm.Securities[world.broker.symbols["AAA"]].SetMarketPrice = given.append
    return given


def _seconds(world, day, end):
    while world.algorithm.Time < world._on(day, end):
        world.second()
        world.algorithm.Time += timedelta(seconds=1)
        world.algorithm.UtcTime += timedelta(seconds=1)


def test_a_later_bar_of_the_session_replaces_the_one_the_close_was_first_priced_from(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.trade("AAA", "09:30", 50.0, 50.5, 49.5, 50.0)
    first.run(WED, "09:29", "09:32")

    again = paper(WED, "16:00", first.trades)
    again.late = timedelta(seconds=15)  # the 15:59 bar isn't out yet at the ask of 16:00:10
    again.trade("AAA", "15:58", 60.0, 60.0, 60.0, 60.0)
    again.trade("AAA", "15:59", 61.0, 62.5, 60.5, 62.0)
    given = _restarted(again, WED, "16:00", 5)
    again.algorithm.Portfolio.TotalPortfolioValue = 1620.0  # LEAN's, at the 62 it was given last
    _seconds(again, WED, "16:10")

    assert [(bar.Time.strftime("%H:%M"), bar.Close) for bar in given] == [("15:58", 60.0), ("15:59", 62.0)]
    assert again.algorithm._session_minutes().of("AAA") == ()
    assert _index(again, "close") == [{"kind": "close", "seq": 1, "session": "2025-06-04",
                                       "time": "2025-06-04T16:00:00", "equity": 1620.0, "cash": 1000.0}]


def _held_into_thursday(paper):  # noqa: F811
    """10 AAA at 50 on Wednesday, and a process that stops before Thursday."""
    first = _decided(paper, cash=1000.0, AAA=10)
    first.algorithm.Securities[first.broker.symbols["AAA"]].Price = 50.0
    first.algorithm._save_state()
    return first


def test_a_restart_after_the_close_of_a_split_day_applies_the_split_before_it_prices_the_close(paper):  # noqa: F811
    first = _held_into_thursday(paper)
    morning_splits.write_list(first.project, THU, WED - timedelta(days=30),
                              MorningList((ListedSplit(THU, "AAA", 2, 1),), (), ()))
    again = paper(THU, "16:00", first.trades)
    again.trade("AAA", "15:59", 25.0, 25.0, 25.0, 25.0, day=THU)
    _restarted(again, THU, "16:00", 20)
    security = again.algorithm.Securities[again.broker.symbols["AAA"]]
    security.SetMarketPrice = lambda bar: again._set_price(again.broker.symbols["AAA"], bar)

    again.algorithm._price_pass()
    again.algorithm._protection_pass()

    # 20 shares at the 25 they closed at: 500, never the 250 of a new price halved once more
    assert (again.amounts()[2], security.Price) == ({"AAA": 20}, 25.0)
    assert again.algorithm._account.close_priced == "2025-06-05"


def test_a_day_whose_list_of_splits_never_came_has_no_priced_close(paper):  # noqa: F811
    first = _held_into_thursday(paper)
    again = paper(THU, "16:00", first.trades)
    path = morning_splits.list_path(again.project, THU)
    if path.exists():
        path.unlink()
    again.trade("AAA", "15:59", 25.0, 25.0, 25.0, 25.0, day=THU)
    _restarted(again, THU, "16:00", 20)
    _seconds(again, THU, "16:10")

    assert again.algorithm._account.close_priced is None  # 25 may be in old shares or new: unknown
    assert _index(again, "close") == []


def test_a_held_ticker_whose_split_cannot_be_applied_leaves_the_close_unknown(paper):  # noqa: F811
    first = _held_into_thursday(paper)
    morning_splits.write_list(first.project, THU, WED - timedelta(days=30),
                              MorningList((), (UnreadableSplit("AAA", THU, "figures"),), ()))
    again = paper(THU, "16:00", first.trades)
    again.trade("AAA", "15:59", 25.0, 25.0, 25.0, 25.0, day=THU)
    _restarted(again, THU, "16:00", 20)
    _seconds(again, THU, "16:10")

    account = again.algorithm._account
    assert account.close_priced is None and _index(again, "close") == []  # 10 shares or 20: unknown
    # no number was taken for a close line, and nothing stops the saves
    assert (account.results_seq, account.unwritten, again.saved()["results_seq"]) == (0, set(), 0)
    assert again.saved()["saved_at"] >= "2025-06-05T20:02"  # saved after the close's wait, in UTC


def test_a_close_line_that_cannot_be_written_is_tried_again_before_anything_expires(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    order_id = _limit(first)
    append, failed, saved = first.algorithm._append_paper_index, [], []

    def fails_for_over_a_minute(line):
        if line["kind"] == "close":
            saved.append((first.results / account_file.ACCOUNT_FILE).read_bytes())
            if len(failed) < 14:
                failed.append(line["seq"])
                raise OSError("no space left")
        append(line)
    monkeypatch.setattr(first.algorithm, "_append_paper_index", fails_for_over_a_minute)
    first.run(WED, "15:58", "16:10")

    assert failed == [1] * 14  # the same number, every 5 seconds: no write reached the file
    assert len(saved) == 15 and len(set(saved)) == 1  # and nothing was saved from the first failure to the write
    assert [(line["kind"], line["seq"]) for line in _index(first)] == [("close", 1), ("expired", 2)]
    assert _index(first, "expired")[0]["order_id"] == order_id
    assert first.saved()["results_seq"] == 2


def test_a_close_line_in_the_file_after_its_write_failed_is_not_written_twice(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    _limit(first)
    append, failed = first.algorithm._append_paper_index, []

    def written_then_fails(line):
        append(line)
        if line["kind"] == "close" and not failed:
            failed.append(line["seq"])
            raise OSError("the sync failed")
    monkeypatch.setattr(first.algorithm, "_append_paper_index", written_then_fails)
    first.run(WED, "15:58", "16:10")

    assert failed == [1]
    assert [(line["kind"], line["seq"]) for line in _index(first)] == [("close", 1), ("expired", 2)]
    assert first.saved()["results_seq"] == 2 and first.algorithm._account.unwritten == set()


def test_a_close_line_still_unwritten_when_the_next_session_starts_is_given_up(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    order_id = _limit(first)
    append, said = first.algorithm._append_paper_index, []

    def no_close(line):
        if line["kind"] == "close":
            raise OSError("no space left")
        append(line)
    monkeypatch.setattr(first.algorithm, "_append_paper_index", no_close)
    first.run(WED, "15:58", "16:10")
    assert (_index(first), first.algorithm._account.unwritten, first.saved()["results_seq"]) == ([], {1}, 0)

    first.algorithm.Debug = said.append
    first.run(THU, "09:00", "09:02")
    assert said == [("SigmaRail v3: the last session's close was never written to the sessions index; "
                     "that session has no close line")]
    # Wednesday has no close line, its number 1 names no line, and saving goes on
    assert [(line["kind"], line["seq"], line["order_id"]) for line in _index(first)] == [("expired", 2, order_id)]
    assert first.algorithm._account.unwritten == set() and first.saved()["results_seq"] == 2


@pytest.mark.parametrize("error", [OSError, RuntimeError])
def test_nothing_is_saved_after_a_result_line_fails_in_any_way(paper, monkeypatch, error):  # noqa: F811
    first = _decided(paper, cash=100.0)
    order_id = first.place("moo", 5, "BBB")
    first.algorithm._save_state()

    def fails(line):
        raise error("failed")
    monkeypatch.setattr(first.algorithm, "_append_paper_index", fails)
    first.at(WED, "09:31")
    with pytest.raises(error, match="failed"):
        first.broker.fill(order_id, 5, 20.0)
    first.algorithm._account.save()

    saved = first.saved()
    assert (saved["cash"], saved["holdings"], saved["results_seq"]) == (100.0, [], 0)
    assert first.algorithm._account.unwritten == {1}


def test_an_order_line_that_fails_while_it_is_built_stops_the_saves_as_a_failed_write_does(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=100.0)
    first.broker.acks = True
    order_id = _limit(first)

    def no_line(record, **more):
        raise RuntimeError("no line")
    monkeypatch.setattr(first.harness, "order_line", no_line)
    with pytest.raises(RuntimeError, match="no line"):
        first.broker.ack(order_id)
    first.algorithm._account.save()

    assert (first.algorithm._account.unwritten, first.saved()["results_seq"]) == ({1}, 0)
    assert "order_ref" not in first.algorithm._orders[order_id]


def test_a_fill_whose_brokerage_ids_cannot_be_read_takes_a_number_and_stops_the_saves(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=100.0)
    order_id = first.place("moo", 5, "BBB")
    first.algorithm._save_state()

    def no_ids(order_id):
        raise RuntimeError("no order")
    monkeypatch.setattr(first.algorithm, "_broker_ids", no_ids)
    first.at(WED, "09:31")
    with pytest.raises(RuntimeError, match="no order"):
        first.broker.fill(order_id, 5, 20.0)
    first.algorithm._account.save()

    saved = first.saved()  # LEAN has the fill's cash and shares; the account on disk must not
    assert (saved["cash"], saved["holdings"], saved["results_seq"]) == (100.0, [], 0)
    assert (first.algorithm._account.results_seq, first.algorithm._account.unwritten) == (1, {1})
    assert _index(first) == []


def test_an_expired_line_that_fails_while_it_is_built_stops_the_saves(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    _limit(first)

    def no_line(record, **more):
        raise RuntimeError("no line")
    monkeypatch.setattr(first.harness, "expired_line", no_line)
    with pytest.raises(RuntimeError, match="no line"):
        first.run(WED, "15:58", "16:10")
    first.algorithm._account.save()

    assert [(line["kind"], line["seq"]) for line in _index(first)] == [("close", 1)]
    assert (first.algorithm._account.unwritten, first.saved()["results_seq"]) == ({2}, 1)


def test_an_order_line_that_cannot_be_written_raises_and_the_account_is_not_saved_for_it(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=100.0)
    order_id = first.place("moo", 5, "BBB")
    first.algorithm._save_state()
    append = first.algorithm._append_paper_index

    def no_space(line):
        raise OSError("no space left")
    monkeypatch.setattr(first.algorithm, "_append_paper_index", no_space)
    first.at(WED, "09:31")
    with pytest.raises(OSError, match="no space left"):
        first.broker.fill(order_id, 5, 20.0)

    saved = first.saved()
    assert (saved["cash"], saved["holdings"], saved["results_seq"]) == (100.0, [], 0)  # the fill has no line: not saved
    assert "order_ref" not in first.algorithm._orders[order_id]  # no line of this order exists to name
    # LEAN goes on with the batch's other events: a later line is written, and nothing is saved over the gap
    monkeypatch.setattr(first.algorithm, "_append_paper_index", append)
    second = first.place("moo", 2, "AAA")
    first.broker.fill(second, 2, 30.0)
    assert [(line["kind"], line["seq"], line["order_id"]) for line in _index(first)] == [("fill", 2, second)]
    first.algorithm._account.save()
    saved = first.saved()
    assert (saved["cash"], saved["holdings"], saved["results_seq"]) == (100.0, [], 0)


# ----- what a person is told (#1673, #1672) ----------------------------------------------------------


def _said(world, kind):
    return [line for line in _lines(world.monitor / "alerts.jsonl") if line["kind"] == kind]


def _status(world):
    return json.loads((world.monitor / "engine-status.json").read_text(encoding="utf-8"))


SAVING_STOPPED = (
    "BBB: SigmaRail couldn't write an order or fill of BBB to the strategy's record of results, and since 09:31 ET "
    "on 2025-06-04 it saves nothing more of the strategy's account. The strategy is still running: it goes on placing "
    "orders and taking fills, and its protective stops still work, but none of that is recorded. If the engine is "
    "started again, it goes back to the account as it was last saved, without the orders and fills since then. Saving "
    "starts again only when the engine is started again. Check that the server's disk isn't full and that the "
    "deployment's results folder can be written, then start the deployment again. If you don't run the server, tell "
    "whoever does.")


def test_the_first_order_line_that_is_not_written_raises_one_alert_and_marks_the_status(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=100.0)
    order_id = first.place("moo", 5, "BBB")
    first.algorithm._save_state()
    first.algorithm._write_engine_status(force=True)
    assert "saving_stopped_since" not in _status(first)

    def no_space(line):
        raise OSError("no space left")
    monkeypatch.setattr(first.algorithm, "_append_paper_index", no_space)
    first.at(WED, "09:31")
    with pytest.raises(OSError, match="no space left"):
        first.broker.fill(order_id, 5, 20.0)

    assert _said(first, "results_not_saved") == [
        {"at": "2025-06-04T13:31:00Z", "source": "engine", "kind": "results_not_saved", "ticker": "BBB",
         "message": SAVING_STOPPED}]
    # the fill's own status write is skipped by the error: the status is written with the alert
    assert _status(first) == {"at": "2025-06-04T13:31:00Z", "open_positions": 1, "next_session": None,
                              "saving_stopped_since": "2025-06-04T13:31:00Z"}

    # a second line lost, a minute later, says nothing more, and the status keeps the first time
    first.at(WED, "09:32")
    second = first.place("moo", 2, "AAA")
    with pytest.raises(OSError, match="no space left"):
        first.broker.fill(second, 2, 30.0)
    assert len(_said(first, "results_not_saved")) == 1
    first.algorithm._write_engine_status(force=True)
    assert _status(first)["saving_stopped_since"] == "2025-06-04T13:31:00Z"
    assert first.algorithm._account.unwritten == {1, 2}


def test_a_close_line_being_tried_again_raises_no_alert_that_saving_has_stopped(paper, monkeypatch):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    append, failed = first.algorithm._append_paper_index, []

    def fails_twice(line):
        if line["kind"] == "close" and len(failed) < 2:
            failed.append(line["seq"])
            raise OSError("no space left")
        append(line)
    monkeypatch.setattr(first.algorithm, "_append_paper_index", fails_twice)
    first.run(WED, "15:58", "16:10")

    assert failed == [1, 1] and [line["seq"] for line in _index(first, "close")] == [1]
    assert _said(first, "results_not_saved") == [] and "saving_stopped_since" not in _status(first)


def _unpriced(session, reason, act):
    return (f"The strategy's account has no closing value for {session}, so that session is missing from its record "
            f"of equity and cash. {reason} A closing value is recorded only when every stock held has a price from "
            "that session, in the shares held that day, and one that wasn't recorded can't be added later. Orders and "
            f"protective stops go on as before. {act}")


SHARE_COUNT = ("AAA is held and has a split or stock dividend that SigmaRail couldn't apply, so the number of shares "
               "held is in doubt.",
               "Every later session is missing too while AAA is held. The alert about the split or stock dividend "
               "says what to check.")


def test_a_held_ticker_with_an_unapplied_split_is_named_once_for_each_session_without_a_close(paper):  # noqa: F811
    first = _held_into_thursday(paper)
    morning_splits.write_list(first.project, THU, WED - timedelta(days=30),
                              MorningList((), (UnreadableSplit("AAA", THU, "figures"),), ()))
    again = paper(THU, "16:00", first.trades)
    again.trade("AAA", "15:59", 25.0, 25.0, 25.0, 25.0, day=THU)
    _restarted(again, THU, "16:00", 20)
    _seconds(again, THU, "16:30")  # two answered asks and 340 price passes after the session's end

    thursday = {"at": "2025-06-05T20:02:05Z", "source": "engine", "kind": "close_unpriced", "ticker": "AAA",
                "session": "2025-06-05", "message": _unpriced("2025-06-05", *SHARE_COUNT)}
    assert _said(again, "close_unpriced") == [thursday]

    third = paper(THU, "16:40", first.trades)  # a restart the same evening doesn't say it again
    third.run(THU, "16:40", "16:42")
    assert _said(third, "close_unpriced") == [thursday]

    morning_splits.write_list(first.project, FRI, WED - timedelta(days=30),
                              MorningList((), (UnreadableSplit("AAA", THU, "figures"),), ()))
    fourth = paper(FRI, "15:57", first.trades)
    fourth.trade("AAA", "15:59", 25.0, 25.0, 25.0, 25.0, day=FRI)
    fourth.run(FRI, "15:57", "16:30")
    assert [(line["session"], line["ticker"], line["message"]) for line in _said(fourth, "close_unpriced")] == [
        ("2025-06-05", "AAA", _unpriced("2025-06-05", *SHARE_COUNT)),
        ("2025-06-06", "AAA", _unpriced("2025-06-06", *SHARE_COUNT))]
    assert _index(fourth, "close") == []


def test_a_ticker_with_no_bar_of_the_session_is_named_as_the_reason_for_no_close(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.trade("AAA", "15:59", 60.0, 60.5, 59.5, 60.0, day=TUE)
    first.run(WED, "15:58", "16:10")

    assert [(line["ticker"], line["session"], line["message"]) for line in _said(first, "close_unpriced")] == [
        ("AAA", "2025-06-04", _unpriced(
            "2025-06-04",
            "AAA is held, and SigmaRail's live price source had no trade of that session for AAA.",
            "If the next session is missing too, check whether AAA was renamed or stopped trading, and tell whoever "
            "runs the server."))]


def test_a_day_whose_list_of_splits_never_came_is_named_as_the_reason_for_no_close(paper):  # noqa: F811
    first = _held_into_thursday(paper)
    again = paper(THU, "16:00", first.trades)
    path = morning_splits.list_path(again.project, THU)
    if path.exists():
        path.unlink()
    again.trade("AAA", "15:59", 25.0, 25.0, 25.0, 25.0, day=THU)
    _restarted(again, THU, "16:00", 20)
    _seconds(again, THU, "16:10")

    (alert,) = _said(again, "close_unpriced")
    assert "ticker" not in alert and alert["message"] == _unpriced(
        "2025-06-05",
        "The list of that day's splits never came, so SigmaRail can't tell whether a closing price is in shares from "
        "before a split or after it.",
        "If this happens again, tell whoever runs the server.")


def test_a_close_no_ask_was_answered_for_says_that_the_reason_is_not_known(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.run(WED, "15:57", "15:59")
    first.down = {"AAA"}
    first.run(WED, "15:59", "16:10")

    (alert,) = _said(first, "close_unpriced")
    assert "ticker" not in alert and alert["message"] == _unpriced(
        "2025-06-04",
        "SigmaRail had no full set of prices from after the close: its engine wasn't running then, or its live price "
        "source didn't answer for every stock held.",
        "Check that the server was running at the close and that live prices are working. If you don't run the "
        "server, tell whoever does.")


def test_a_session_with_its_close_line_says_nothing_of_an_unpriced_close(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.trade("AAA", "15:58", 60.0, 60.5, 59.5, 60.0)
    first.run(WED, "15:58", "16:10")

    assert [line["session"] for line in _index(first, "close")] == ["2025-06-04"]
    assert _said(first, "close_unpriced") == []


# ----- the order lines -------------------------------------------------------------------------------


def test_an_order_has_a_line_when_placed_and_its_fill_names_that_line(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    first.broker.acks = True
    order_id = _limit(first)
    assert _index(first) == []  # sent, and the broker hasn't answered
    first.at(WED, "09:02")
    first.broker.ack(order_id)
    first.broker.ack(order_id)  # an answer that changes nothing
    first.at(WED, "09:40")
    first.broker.fill(order_id, 3, 19.0)

    assert _index(first) == [
        _order(1, order_id, "pending", "09:02:00"),
        _order(2, order_id, "filled", "09:40:00", ref=1, kind="fill", fill_price=19.0, fill_quantity=3)]
    saved = first.saved()
    assert saved["results_seq"] == 2
    assert [(o["order_id"], o["order_ref"]) for o in saved["orders"]] == [(order_id, 1)]


def test_an_order_the_broker_cancels_or_refuses_has_a_line(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    cancelled, refused = _limit(first), _limit(first)
    first.at(WED, "09:03")
    first.broker.broker_cancel(cancelled)
    first.broker.reject(refused, "no buying power")
    first.broker.refuse = {"limit_day"}
    never_sent = _limit(first)

    assert never_sent <= 0
    assert _index(first) == [
        _order(1, cancelled, "canceled", "09:03:00"),
        _order(2, refused, "rejected", "09:03:00", message="no buying power"),
        _order(3, never_sent, "rejected", "09:03:00", error_code="BrokerageFailedToSubmitOrder",
               message="BrokerageFailedToSubmitOrder: refused")]
    assert first.saved()["results_seq"] == 3


def test_an_order_that_expires_has_its_expired_line_and_no_other(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    order_id = _limit(first)
    first.run(WED, "15:58", "16:10")

    assert _index(first, "order", "expired") == [
        _order(2, order_id, "canceled", "16:02:06", kind="expired")]  # the close line is 1


def test_the_brokerage_ids_are_written_only_for_a_brokerage_that_has_them(paper, harness):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    brokerage, placed = {"live-mode-brokerage": "PaperBrokerage"}, {}
    harness.Config = types.SimpleNamespace(Get=brokerage.get)
    first.algorithm.Transactions.GetOrderById = placed.get  # LEAN still knows an order that is over
    own = _limit(first)
    placed[own] = first.broker.local[own]
    placed[own].BrokerId = [str(own)]  # LEAN's paper brokerage lists LEAN's own id
    first.broker.broker_cancel(own)

    brokerage["live-mode-brokerage"] = "SomeBrokerage"
    first.algorithm._has_broker_ids = None
    real = _limit(first)
    placed[real] = first.broker.local[real]
    placed[real].BrokerId = ["b-71", "b-72"]
    first.broker.broker_cancel(real)

    assert [(line["order_id"], line["BrokerId"]) for line in _index(first)] == [(own, []), (real, ["b-71", "b-72"])]


# ----- a restart -------------------------------------------------------------------------------------


def test_a_fill_line_the_saved_account_does_not_reflect_is_voided_once(paper):  # noqa: F811
    first = _decided(paper, cash=100.0)
    first.place("moo", 5, "BBB")
    first.algorithm._save_state()
    first.trade("BBB", "09:30", 20.0, 20.5, 19.5, 20.0)
    _dies(first)
    first.run(WED, "09:29", "09:32")
    assert [(line["kind"], line["seq"]) for line in _index(first)] == [("fill", 1)]
    assert first.saved()["results_seq"] == 0

    again = paper(WED, "09:40")
    again.algorithm._protection_pass()  # the restart's first pass takes the saved account up
    void = {"kind": "void", "voids": 1, "time": "2025-06-04T09:40:00"}
    # then the saved order, still waiting for an open that has passed, expires as number 2:
    # a number is never used twice
    assert [(line["kind"], line.get("seq"), line.get("order_ref")) for line in _index(again)[2:]] == [
        ("expired", 2, 2)]
    assert _index(again)[1] == void
    assert again.saved()["results_seq"] == 2

    third = paper(WED, "09:45")
    third.algorithm._protection_pass()
    assert _index(third, "void") == [void]
    order_id = _limit(third)
    third.broker.broker_cancel(order_id)
    assert _index(third)[-1] == _order(3, order_id, "canceled", "09:45:00")


def test_a_close_line_written_before_its_save_is_voided_and_written_once_more(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0, AAA=10)
    first.trade("AAA", "15:58", 50.0, 50.5, 49.5, 50.0)
    first.algorithm.Portfolio.TotalPortfolioValue = 1500.0
    first.run(WED, "15:58", "16:02")  # the close is priced and saved; its line is 5 seconds on
    _dies(first)
    first.run(WED, "16:02", "16:03")
    assert [(line["seq"], line["equity"]) for line in _index(first, "close")] == [(1, 1500.0)]

    again = paper(WED, "16:05")
    again.algorithm.Portfolio.TotalPortfolioValue = 1500.0
    again.run(WED, "16:05", "16:07")
    third = paper(WED, "16:10")
    third.run(WED, "16:10", "16:12")

    assert [(line["kind"], line.get("seq"), line.get("voids")) for line in _index(third, "close", "void")] == [
        ("close", 1, None), ("void", None, 1), ("close", 2, None)]
    assert third.saved()["results_seq"] == 2


def _stop_sold_4_of_10(paper):  # noqa: F811
    first = _decided(paper, stops={"AAA": 45.0}, AAA=10)
    _limit_of_4(first)
    first.trade("AAA", "09:30", 44.0, 44.5, 43.5, 44.0)
    first.run(WED, "09:29", "09:33")
    return first


def _of_orders(world):
    return [(line["kind"], line["seq"], line["order_ref"], line["order_type"], line["status"], line["fill_quantity"],
             line["time"], line["message"]) for line in _index(world, "order", "fill", "expired")]


SOLD_4 = ("fill", 1, 1, "protective_stop", "partially_filled", -4, "2025-06-04T09:31:00", "")


def test_an_order_placed_again_after_a_restart_writes_no_second_line_until_it_is_over(paper):  # noqa: F811
    _stop_sold_4_of_10(paper)
    again = paper(WED, "11:00")
    _limit_of_4(again)
    again.run(WED, "11:00", "11:02")
    assert _of_orders(again) == [SOLD_4]  # the same stop works again: nothing new happened to it

    third = paper(THU, "08:59")  # the next session: a new stop guards the 6 left, and the old one is over
    third.algorithm._protection_pass()
    assert _of_orders(third) == [SOLD_4, (
        "order", 2, 1, "protective_stop", "canceled", 0, "2025-06-05T08:59:00",
        "filled in part: a new stop covers the shares still held")]
    assert third.saved()["results_seq"] == 2


def test_an_order_refused_when_placed_again_has_a_line_under_its_first_ones_number(paper, monkeypatch):  # noqa: F811
    _stop_sold_4_of_10(paper)
    refused = types.SimpleNamespace(OrderId=-1, SubmitRequest=types.SimpleNamespace(
        Response=types.SimpleNamespace(ErrorMessage="no")))
    monkeypatch.setattr(paper_account.PaperAccount, "_send", lambda self, record, quantity: refused)
    again = paper(WED, "11:00")
    again.trade("AAA", "11:01", 43.0, 43.5, 42.5, 43.0)
    again.run(WED, "11:00", "11:05")

    assert _of_orders(again) == [
        SOLD_4,
        ("order", 2, 1, "protective_stop", "rejected", 0, "2025-06-04T11:00:00", "no"),
        # the stop that took its place is another order: its first line is its own
        ("fill", 3, 3, "protective_stop", "filled", -6, "2025-06-04T11:02:00", "")]


def test_an_account_saved_before_result_lines_is_read_once_as_reflecting_none(paper):  # noqa: F811
    first = _decided(paper, cash=1000.0)
    path = first.results / account_file.ACCOUNT_FILE
    old = {k: v for k, v in json.loads(path.read_text()).items() if k not in ("results_seq", "close_priced", "checksum")}
    old["version"] = 2
    path.write_text(json.dumps({**old, "checksum": account_file._checksum(old)}))

    read = account_file.read_account(first.results, deployment="d1", run_package=PACKAGE)
    assert (read["results_seq"], read["close_priced"]) == (0, None)
    again = paper(WED, "09:10")
    order_id = _limit(again)
    again.broker.broker_cancel(order_id)
    assert _index(again) == [_order(1, order_id, "canceled", "09:10:00")]
    assert (again.saved()["version"], again.saved()["results_seq"]) == (3, 1)

    old["version"] = 1
    path.write_text(json.dumps({**old, "checksum": account_file._checksum(old)}))
    with pytest.raises(account_file.AccountFileError, match="saved by another version"):
        account_file.read_account(first.results, deployment="d1", run_package=PACKAGE)
