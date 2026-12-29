"""The morning's list of splits: Alpaca's answer, and the file the engine reads (ADR 0150 rule 3, #1581).

The answers are synthetic, in the shape Alpaca documents; nothing here calls it.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
from datetime import date

import pytest

from sigmarail_lab.live.alpaca import Keys
from sigmarail_lab.live.corporate_actions import SplitsUnreadable, splits_between
from sigmarail_lab.v3.morning_splits import (
    ListedSplit,
    MorningList,
    UnappliedAction,
    UnreadableSplit,
    list_path,
    read_list,
    write_list,
)

KEY, SECRET = "PKSYNTHETICKEY", "synthetic-secret-value"
TUE, WED, THU = date(2025, 6, 3), date(2025, 6, 4), date(2025, 6, 5)


def _raw(symbol, ex_date, new, old, processed=None):
    return {"id": "x", "symbol": symbol, "new_rate": new, "old_rate": old, "ex_date": ex_date,
            "process_date": processed or ex_date}


def _page(forward=(), reverse=(), unit=(), stock=(), token=None):
    lists = {name: list(rows) for name, rows in (("forward_splits", forward), ("reverse_splits", reverse),
                                                 ("unit_splits", unit), ("stock_dividends", stock)) if rows}
    return {"corporate_actions": lists, "next_page_token": token}


class Alpaca:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request, timeout):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def queries(self):
        return [dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.full_url).query)) for r in self.requests]


def _ask(*answers, since=WED, through=THU):
    alpaca = Alpaca(*answers)
    return alpaca, lambda: splits_between(since, through, Keys(KEY, SECRET), fetch=alpaca)


def test_every_page_is_read_and_the_splits_kept_are_those_that_took_effect_in_the_range():
    alpaca, ask = _ask(
        _page(forward=[_raw("AAA", "2025-06-04", 2, 1), _raw("OLD", "2025-06-03", 3, 1, "2025-06-04")], token="p2"),
        # Processed after the range, in effect inside it.
        _page(forward=[_raw("CCC", "2025-06-05", 3, 2, "2025-06-06"), _raw("NEW", "2025-06-06", 2, 1)],
              reverse=[_raw("BBB", "2025-06-05", 1, 10)]))
    assert ask() == MorningList((ListedSplit(WED, "AAA", 2.0, 1.0), ListedSplit(THU, "BBB", 1.0, 10.0),
                                 ListedSplit(THU, "CCC", 3.0, 2.0)))
    first = {"types": "forward_split,reverse_split,unit_split,stock_dividend", "start": "2025-05-28", "end": "2025-06-12", "limit": "1000",
             "sort": "asc"}
    assert alpaca.queries() == [first, {**first, "page_token": "p2"}]
    request = alpaca.requests[0]
    assert request.full_url.startswith("https://data.alpaca.markets/v1/corporate-actions?")
    assert (request.get_header("Apca-api-key-id"), request.get_header("Apca-api-secret-key")) == (KEY, SECRET)


def test_no_splits_is_an_answer():
    assert _ask(_page())[1]() == MorningList()


def test_one_split_listed_twice_is_one_and_two_that_differ_make_only_that_ticker_unreadable():
    twice, other = _raw("AAA", "2025-06-04", 2, 1), _raw("BBB", "2025-06-04", 3, 1)
    assert _ask(_page(forward=[twice, twice]))[1]() == MorningList((ListedSplit(WED, "AAA", 2.0, 1.0),))
    listed = _ask(_page(forward=[twice, other, _raw("AAA", "2025-06-04", 3, 1)]))[1]()
    assert listed.unreadable == (UnreadableSplit("AAA", WED, "two_splits"),)
    assert ListedSplit(WED, "BBB", 3.0, 1.0) in listed.splits


@pytest.mark.parametrize("bad", [
    _raw("OLD", "2025-06-03", 0, 1, "2025-06-04"),
    {"symbol": None, "ex_date": "2025-06-06", "process_date": "2025-06-06"},
], ids=["zero-rate", "no-symbol"])
def test_a_bad_record_that_took_effect_outside_the_range_is_passed_over(bad):
    listed = _ask(_page(forward=[bad, _raw("AAA", "2025-06-04", 2, 1)]))[1]()
    assert listed == MorningList((ListedSplit(WED, "AAA", 2.0, 1.0),))


@pytest.mark.parametrize("bad, ex_date", [
    (_raw("AAA", "2025-06-04", 0, 1), WED),
    (_raw("AAA", "2025-06-04", None, 1), WED),
    ({"symbol": "AAA", "ex_date": "2025-06-04"}, WED),
    ({"symbol": "AAA", "new_rate": 1, "old_rate": 10}, None),
    (_raw("AAA", "soon", 1, 10, "2025-06-04"), None),
], ids=["zero-rate", "null-rate", "no-rates", "no-day", "bad-day"])
def test_a_split_whose_figures_cant_be_read_makes_only_its_ticker_unreadable(bad, ex_date):
    listed = _ask(_page(reverse=[bad, _raw("BBB", "2025-06-05", 1, 10)]))[1]()
    assert listed == MorningList((ListedSplit(THU, "BBB", 1.0, 10.0),), (UnreadableSplit("AAA", ex_date, "figures"),))


def test_stock_dividends_and_unit_splits_are_listed_by_the_ticker_and_day_they_change_a_holding():
    listed = _ask(_page(
        unit=[{"old_symbol": "UNIT", "new_symbol": "NEW", "effective_date": "2025-06-05", "old_rate": 1, "new_rate": 1},
              {"old_symbol": "LATER", "new_symbol": "NEW", "effective_date": "2025-06-06"}],
        stock=[{"symbol": "STK", "ex_date": "2025-06-04", "rate": 0.05}]))[1]()
    assert listed == MorningList(unapplied=(UnappliedAction(WED, "STK", "stock dividend"),
                                            UnappliedAction(THU, "UNIT", "unit split")))


@pytest.mark.parametrize("answers", [
    (urllib.error.HTTPError(f"https://x/?key={SECRET}", 429, SECRET, {}, None),),
    (TimeoutError(SECRET),),
    (json.JSONDecodeError("bad", SECRET, 0),),
    ({"message": "forbidden"},),
    ({"corporate_actions": None, "next_page_token": None},),
    (_page(forward=[_raw("AAA", "2025-06-04", 2, 1)], token="p2"), TimeoutError()),  # the second page
    (_page(forward=[{"ex_date": "2025-06-04", "new_rate": 2, "old_rate": 1}]),),
    ({"corporate_actions": {"forward_splits": "none"}, "next_page_token": None},),
], ids=["http", "network", "not-json", "error-body", "no-lists", "second-page", "no-symbol", "not-a-list"])
def test_an_answer_that_isnt_whole_is_unreadable_and_never_quotes_the_key(answers):
    with pytest.raises(SplitsUnreadable) as error:
        _ask(*answers)[1]()
    assert SECRET not in str(error.value) and error.value.__cause__ is None


def test_the_engine_reads_what_the_runner_wrote_from_the_day_it_needs(tmp_path):
    splits = (ListedSplit(TUE, "AAA", 2.0, 1.0), ListedSplit(THU, "BBB", 1.0, 10.0))
    unreadable = (UnreadableSplit("CCC", TUE, "two_splits"), UnreadableSplit("DDD", None, "figures"))
    unapplied = (UnappliedAction(TUE, "EEE", "unit split"), UnappliedAction(THU, "FFF", "stock dividend"))
    write_list(tmp_path, THU, TUE, MorningList(splits[::-1], unreadable, unapplied[::-1]))
    assert read_list(tmp_path, THU, TUE) == MorningList(splits, unreadable, unapplied)
    assert read_list(tmp_path, THU, WED) == MorningList(splits[1:], unreadable[1:], unapplied[1:])
    assert read_list(tmp_path, THU, date(2025, 6, 2)) is None  # the list starts a day too late
    assert read_list(tmp_path, WED, TUE) is None  # no list for that session
    assert splits[1].ratio == 0.1


@pytest.mark.parametrize("damage", [
    lambda text: text[:-5],
    lambda text: text.replace('"version":1', '"version":2'),
    lambda text: text.replace('"session":"2025-06-05"', '"session":"2025-06-04"'),
    lambda text: text.replace('"new_rate":2.0', '"new_rate":0'),
], ids=["cut-short", "version", "session", "rate"])
def test_a_damaged_list_is_unreadable_never_empty(tmp_path, damage):
    write_list(tmp_path, THU, WED, MorningList((ListedSplit(THU, "AAA", 2.0, 1.0),)))
    path = list_path(tmp_path, THU)
    path.write_text(damage(path.read_text()))
    assert read_list(tmp_path, THU, WED) is None


def test_a_written_list_syncs_its_folder(tmp_path, monkeypatch):
    """#1651: without it a hard crash of the machine can lose the file's name."""
    from tests.test_v3_durable_files import record_syncs

    folder = list_path(tmp_path, THU).parent
    folder.mkdir()
    syncs = record_syncs(monkeypatch, folder)
    write_list(tmp_path, THU, WED, MorningList())
    assert syncs == [133, ["2025-06-05.json"]]
    assert list_path(tmp_path, THU).read_bytes() == (
        b'{"from":"2025-06-04","kind":"sigmarail.morning_splits","session":"2025-06-05",'
        b'"splits":[],"unapplied":[],"unreadable":[],"version":1}')
