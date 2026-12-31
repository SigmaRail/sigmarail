"""The once-a-minute price source and its measuring script (#1577, ADR 0150 rule 3, ADR 0156).

Alpaca's answers are synthetic, in the shape its latest-bars call returns; nothing here calls it.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import socket
import urllib.error
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from sigmarail import alpaca_bars
from sigmarail_lab.live.alpaca import Keys
from sigmarail_lab.live.minute_prices import MinuteBar, MinutePrices, MinutePriceSource

KEY, SECRET = "PKSYNTHETICKEY", "synthetic-secret-value"
#: Friday 2026-11-27: opens 09:30 and closes early, at 13:00 New York time.
OPEN = datetime(2026, 11, 27, 14, 30, tzinfo=timezone.utc)
CLOSE = datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc)


def _at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 11, 27, hour, minute, second, tzinfo=timezone.utc)


def _raw(start: datetime, close: float = 101.5) -> dict[str, object]:
    return {"t": start.isoformat().replace("+00:00", "Z"), "o": 100.0, "h": 102.0, "l": 99.5, "c": close,
            "v": 1200, "n": 12, "vw": 100.75}


class Alpaca:
    """Answers each request with the next of ``answers``; an exception is raised."""

    def __init__(self, *answers: object) -> None:
        self.answers = list(answers)
        self.requests: list = []

    def __call__(self, request, timeout=15.0):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _source(alpaca: Alpaca, clock: Clock) -> MinutePriceSource:
    """A source created at 14:00 UTC, before the open; the clock then moves to its given time."""
    asked_at, clock.now = clock.now, _at(14, 0)
    source = MinutePriceSource("alpaca_iex", Keys(KEY, SECRET), fetch=alpaca, now=clock)
    clock.now = asked_at
    return source


def _ask(source: MinutePriceSource, *tickers: str) -> MinutePrices:
    return source.ask(tickers, session_open=OPEN, session_close=CLOSE)


def test_several_tickers_bars_come_from_one_call():
    alpaca = Alpaca({"bars": {"AAPL": _raw(_at(15, 0)), "BRK.B": _raw(_at(14, 58), close=100.25)}})
    source = _source(alpaca, Clock(_at(15, 1, 5)))

    prices = _ask(source, "AAPL", "BRK.B", "AAPL")

    assert prices == MinutePrices(bars={
        "AAPL": (MinuteBar("AAPL", _at(15, 0), 100.0, 102.0, 99.5, 101.5, 1200.0),),
        "BRK.B": (MinuteBar("BRK.B", _at(14, 58), 100.0, 102.0, 99.5, 100.25, 1200.0),),
    }, latest={
        "AAPL": MinuteBar("AAPL", _at(15, 0), 100.0, 102.0, 99.5, 101.5, 1200.0),
        "BRK.B": MinuteBar("BRK.B", _at(14, 58), 100.0, 102.0, 99.5, 100.25, 1200.0),
    })
    [request] = alpaca.requests
    url = urllib.parse.urlsplit(request.full_url)
    assert (request.get_method(), url.scheme, url.netloc, url.path) == (
        "GET", "https", "data.alpaca.markets", "/v2/stocks/bars/latest")
    assert urllib.parse.parse_qs(url.query) == {"symbols": ["AAPL,BRK.B"], "feed": ["iex"]}
    assert dict(request.header_items()) == {"Apca-api-key-id": KEY, "Apca-api-secret-key": SECRET}


def test_nothing_held_or_waiting_makes_no_call():
    alpaca = Alpaca()
    assert _ask(_source(alpaca, Clock(_at(15, 1)))) == MinutePrices()
    assert alpaca.requests == []


def test_a_bar_already_seen_gives_no_new_price_even_when_alpaca_revises_it():
    clock = Clock(_at(15, 1, 5))
    source = _source(Alpaca({"bars": {"AAPL": _raw(_at(15, 0))}}, {"bars": {"AAPL": _raw(_at(15, 0), close=101.0)}},
                            {"bars": {"AAPL": _raw(_at(14, 59))}}, {"bars": {"AAPL": _raw(_at(15, 3))}}), clock)
    starts = []
    for minute in (1, 2, 3, 4):
        clock.now = _at(15, minute, 5)
        starts.append({ticker: [bar.start for bar in bars] for ticker, bars in _ask(source, "AAPL").bars.items()})
    assert starts == [{"AAPL": [_at(15, 0)]}, {}, {}, {"AAPL": [_at(15, 3)]}]


@pytest.mark.parametrize(("start", "new"), [
    (_at(14, 29), False),  # the minute before the open
    (_at(14, 30), True),  # the first minute
    (_at(17, 59), True),  # the last minute of a session that closes early
    (_at(18, 0), False),  # the minute after the close
    (OPEN - timedelta(days=2), False),  # the session before
])
def test_only_a_bar_of_the_regular_session_is_a_price(start, new):
    source = _source(Alpaca({"bars": {"AAPL": _raw(start)}}), Clock(_at(18, 5)))
    prices = _ask(source, "AAPL")
    assert (list(prices.bars), prices.error) == (["AAPL"] if new else [], None)


def test_a_minute_still_running_is_no_price_until_it_ends():
    clock = Clock(_at(15, 0, 59))
    source = _source(Alpaca({"bars": {"AAPL": _raw(_at(15, 0))}}, {"bars": {"AAPL": _raw(_at(15, 0))}}), clock)
    assert _ask(source, "AAPL").bars == {}
    clock.now = _at(15, 1, 0)
    assert _ask(source, "AAPL").bars["AAPL"][0].start == _at(15, 0)


def test_a_bar_that_ended_before_the_source_started_is_no_new_price():
    """After a restart no fill is made up from an earlier price (ADR 0150 rule 4)."""
    clock = Clock(_at(15, 30, 0))
    alpaca = Alpaca({"bars": {"AAPL": _raw(_at(15, 29)), "MSFT": _raw(_at(15, 30))}})
    source = MinutePriceSource("alpaca_iex", Keys(KEY, SECRET), fetch=alpaca, now=clock)
    clock.now = _at(15, 31, 5)
    assert list(_ask(source, "AAPL", "MSFT").bars) == ["MSFT"]


def test_a_ticker_missing_from_the_answer_has_no_price_and_an_unasked_one_is_ignored():
    source = _source(Alpaca({"bars": {"AAPL": _raw(_at(15, 0)), "TSLA": _raw(_at(15, 0))}}, {"bars": None}),
                     Clock(_at(15, 1, 5)))
    first = _ask(source, "AAPL", "QUIET")
    assert (list(first.bars), first.unreadable, first.error) == (["AAPL"], (), None)
    assert _ask(source, "AAPL", "QUIET") == MinutePrices()


@pytest.mark.parametrize("broken", [
    {**_raw(_at(15, 0)), "c": None}, {**_raw(_at(15, 0)), "o": 0}, {**_raw(_at(15, 0)), "h": "NaN"},
    {**_raw(_at(15, 0)), "t": "2026-11-27T15:00:00"}, {"t": "2026-11-27T15:00:00Z"}, None,
])
def test_an_unreadable_bar_is_named_and_the_other_tickers_keep_theirs(broken):
    source = _source(Alpaca({"bars": {"AAPL": broken, "MSFT": _raw(_at(15, 0))}}), Clock(_at(15, 1, 5)))
    prices = _ask(source, "AAPL", "MSFT")
    assert (list(prices.bars), prices.unreadable, prices.error) == (["MSFT"], ("AAPL",), None)


def _http(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://data.alpaca.markets", code, f"refused {SECRET}", None, None)


@pytest.mark.parametrize(("failure", "error"), [
    (TimeoutError("timed out"), "Alpaca didn't answer the request for minute prices in time"),
    (urllib.error.URLError(TimeoutError("timed out")), "Alpaca didn't answer the request for minute prices in time"),
    (_http(401), "Alpaca refused the request for minute prices (HTTP 401)"),
    (_http(403), "Alpaca refused the request for minute prices (HTTP 403)"),
    (_http(429), "Alpaca's limit on requests was reached (HTTP 429)"),
    (_http(500), "Alpaca answered the request for minute prices with HTTP 500"),
    (urllib.error.URLError("no route"), "The request to Alpaca for minute prices failed (URLError)"),
    (json.JSONDecodeError("bad", "<html>", 0), "Alpaca's answer to the request for minute prices couldn't be read"),
    ({"bars": []}, "Alpaca's answer to the request for minute prices has no list of bars"),
    ({"bars": False}, "Alpaca's answer to the request for minute prices has no list of bars"),
    ({"message": "sorry"}, "Alpaca's answer to the request for minute prices has no list of bars"),
    (None, "Alpaca's answer to the request for minute prices has no list of bars"),
])
def test_a_failed_ask_gives_no_price_and_one_error_and_the_next_minute_is_tried(failure, error):
    clock = Clock(_at(15, 1, 5))
    alpaca = Alpaca({"bars": {"AAPL": _raw(_at(15, 0))}}, failure, {"bars": {"AAPL": _raw(_at(15, 2))}})
    source = _source(alpaca, clock)
    _ask(source, "AAPL")

    clock.now = _at(15, 2, 5)
    assert _ask(source, "AAPL") == MinutePrices(unanswered=("AAPL",), error=error)
    assert len(alpaca.requests) == 2  # no retry inside the ask

    clock.now = _at(15, 3, 5)
    after = _ask(source, "AAPL")
    assert (after.bars["AAPL"][0].start, after.error) == (_at(15, 2), None)


class RefusingAlpaca:
    """Refuses any request that names a ticker in ``refuses``, in words that name none."""

    def __init__(self, *refuses: str, code: int = 400) -> None:
        self.refuses = set(refuses)
        self.code = code
        self.asked: list[list[str]] = []
        self.latest = _at(15, 0)

    def __call__(self, request, timeout=15.0):
        [symbols] = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)["symbols"]
        self.asked.append(symbols.split(","))
        if self.refuses & set(self.asked[-1]):
            raise _http(self.code)
        return {"bars": {ticker: _raw(self.latest) for ticker in self.asked[-1]}}


def test_a_malformed_ticker_is_named_and_never_asked_for():
    alpaca = RefusingAlpaca()
    source = _source(alpaca, Clock(_at(15, 1, 5)))
    prices = _ask(source, "AAPL", "BAD/X", "MSFT\n", "MSFT")
    assert alpaca.asked == [["AAPL", "MSFT"]]
    assert (list(prices.bars), prices.refused, prices.unanswered, prices.error) == (
        ["AAPL", "MSFT"], ("BAD/X", "MSFT\n"), (),
        "These aren't tickers Alpaca can be asked for: 'BAD/X', 'MSFT\\n'")


@pytest.mark.parametrize("code", [400, 422])
def test_a_ticker_alpaca_refuses_is_named_and_the_others_keep_that_minutes_price(code):
    alpaca = RefusingAlpaca("BAD", code=code)
    clock = Clock(_at(15, 1, 5))
    source = _source(alpaca, clock)

    first = _ask(source, "AAPL", "BAD", "MSFT", "NVDA")

    assert alpaca.asked == [["AAPL", "BAD", "MSFT", "NVDA"], ["AAPL", "BAD"], ["MSFT", "NVDA"], ["AAPL"], ["BAD"]]
    assert (sorted(first.bars), first.refused, first.unanswered, first.error) == (
        ["AAPL", "MSFT", "NVDA"], ("BAD",), (), f"Alpaca refused the request for BAD (HTTP {code})")

    # From then on it is asked for by itself, and comes back when Alpaca accepts it.
    alpaca.asked.clear()
    assert _ask(source, "AAPL", "BAD", "MSFT", "NVDA").refused == ("BAD",)
    assert alpaca.asked == [["AAPL", "MSFT", "NVDA"], ["BAD"]]
    alpaca.refuses.clear()
    back = _ask(source, "AAPL", "BAD", "MSFT", "NVDA")
    assert (list(back.bars), back.refused, back.error) == (["BAD"], (), None)


def test_a_request_refused_whatever_the_tickers_stops_after_forty_requests():
    tickers = [f"T{n}" for n in range(64)]
    alpaca = RefusingAlpaca(*tickers)
    prices = _ask(_source(alpaca, Clock(_at(15, 1, 5))), *tickers)
    assert len(alpaca.asked) == 40
    assert (dict(prices.bars), prices.refused, prices.unanswered) == ({}, (), tuple(tickers))
    assert prices.error == ("Alpaca kept refusing the request for minute prices, "
                            "and asking stopped after 40 requests")


def _minute(source: MinutePriceSource, clock: Clock, minute: int, *tickers: str) -> MinutePrices:
    clock.now = _at(15, minute, 5)
    return _ask(source, *tickers)


def test_a_refusal_that_is_not_about_a_ticker_names_none_and_halves_once_in_ten_minutes():
    """Eight tickers take 1 + 2 + 4 + 8 = 15 requests to halve down to single ones. In the
    minutes between, an ask makes four: all eight, then three alone, in turn."""
    tickers = tuple(f"T{n}" for n in range(8))
    alpaca = RefusingAlpaca(*tickers)
    clock = Clock(_at(15, 1, 5))
    source = _source(alpaca, clock)
    failure = MinutePrices(unanswered=tickers, error="Alpaca answered the request for minute prices with HTTP 400")

    requests_made, probed = [], []
    for minute in range(1, 13):
        alpaca.asked.clear()
        assert _minute(source, clock, minute, *tickers) == failure
        assert alpaca.asked[0] == list(tickers)
        requests_made.append(len(alpaca.asked))
        if minute in (2, 3, 4):
            probed += alpaca.asked[1:]
    assert requests_made == [15, 4, 4, 4, 4, 4, 4, 4, 4, 4, 15, 4]
    assert probed == [["T0"], ["T1"], ["T2"], ["T3"], ["T4"], ["T5"], ["T6"], ["T7"], ["T0"]]

    # An accepted request ends the wait: the next refused ticker is looked for at once.
    alpaca.refuses.clear()
    alpaca.asked.clear()
    assert _minute(source, clock, 13, *tickers).error is None
    assert alpaca.asked == [list(tickers)]
    alpaca.refuses.add("T3")
    named = _minute(source, clock, 14, *tickers)
    assert (named.refused, named.unanswered) == (("T3",), ())


def test_a_lone_ticker_refused_is_a_failed_request_not_a_refused_ticker():
    alpaca = RefusingAlpaca("AAPL")
    prices = _ask(_source(alpaca, Clock(_at(15, 1, 5))), "AAPL")
    assert alpaca.asked == [["AAPL"]]
    assert prices == MinutePrices(unanswered=("AAPL",),
                                  error="Alpaca answered the request for minute prices with HTTP 400")


def test_a_ticker_known_to_be_refused_does_not_hold_up_the_others_after_a_general_refusal():
    alpaca = RefusingAlpaca("BAD")
    clock = Clock(_at(15, 1, 5))
    source = _source(alpaca, clock)
    _minute(source, clock, 1, "AAPL", "BAD", "MSFT")
    alpaca.refuses.update(["AAPL", "MSFT"])
    _minute(source, clock, 2, "AAPL", "BAD", "MSFT")
    alpaca.asked.clear()
    _minute(source, clock, 3, "AAPL", "BAD", "MSFT")
    assert alpaca.asked == [["AAPL", "MSFT"], ["AAPL"], ["MSFT"]]

    alpaca.refuses = {"BAD"}
    alpaca.asked.clear()
    after = _minute(source, clock, 4, "AAPL", "BAD", "MSFT")
    assert alpaca.asked == [["AAPL", "MSFT"], ["BAD"]]
    assert (after.refused, after.unanswered) == (("BAD",), ())


class SlowAlpaca(RefusingAlpaca):
    """Takes ``seconds`` to answer, or fails at the request's timeout when that comes first."""

    def __init__(self, clock: Clock, seconds: float, *refuses: str) -> None:
        super().__init__(*refuses)
        self.clock, self.seconds = clock, seconds
        self.timeouts: list[float] = []

    def __call__(self, request, timeout=15.0):
        self.timeouts.append(timeout)
        self.clock.now += timedelta(seconds=min(self.seconds, timeout))
        if timeout < self.seconds:
            raise TimeoutError
        return super().__call__(request, timeout)


THIRTY_THREE = tuple(f"T{n}" for n in range(33))


def test_five_refused_of_33_cost_the_other_28_nothing_at_a_normal_answer_time():
    """The five placed where they take the most requests: 37, or 11.1 s at 0.3 s each."""
    clock = Clock(_at(15, 1, 5))
    refused = ("T7", "T15", "T23", "T27", "T32")
    alpaca = SlowAlpaca(clock, 0.3, *refused)
    prices = _ask(_source(alpaca, clock), *THIRTY_THREE)
    assert (len(alpaca.asked), clock.now) == (37, _at(15, 1, 16) + timedelta(milliseconds=100))
    assert (set(prices.bars), prices.refused, prices.unanswered) == (set(THIRTY_THREE) - set(refused), refused, ())


@pytest.mark.parametrize("bad", ["T0", "T20", "T32"])
def test_a_refused_ticker_found_after_a_general_refusal_costs_the_other_32_nothing(bad):
    """Every request is refused in minute 1. Alpaca recovers, but refuses one of the 33."""
    alpaca = RefusingAlpaca(*THIRTY_THREE)
    clock = Clock(_at(15, 1, 5))
    source = _source(alpaca, clock)
    _minute(source, clock, 1, *THIRTY_THREE)

    alpaca.refuses = {bad}
    prices = _minute(source, clock, 2, *THIRTY_THREE)
    assert (set(prices.bars), prices.refused, prices.unanswered) == (set(THIRTY_THREE) - {bad}, (bad,), ())


def test_a_good_ticker_added_to_two_refused_ones_is_priced_in_that_ask():
    alpaca = RefusingAlpaca("BAD", "WORSE")
    clock = Clock(_at(15, 1, 5))
    source = _source(alpaca, clock)
    assert _minute(source, clock, 1, "BAD", "WORSE").refused == ()
    prices = _minute(source, clock, 2, "BAD", "WORSE", "AAPL")
    assert (list(prices.bars), prices.refused, prices.unanswered) == (["AAPL"], ("BAD", "WORSE"), ())


def test_a_general_refusal_ends_when_a_refused_ticker_is_accepted_alone():
    """BAD is refused by itself, then everything is, then only NEW: BAD is what shows it's over."""
    alpaca = RefusingAlpaca("BAD")
    clock = Clock(_at(15, 1, 5))
    source = _source(alpaca, clock)
    assert _minute(source, clock, 1, "AAPL", "BAD").refused == ("BAD",)
    alpaca.refuses = {"AAPL", "BAD"}
    assert _minute(source, clock, 2, "AAPL", "BAD").refused == ()
    alpaca.refuses = {"NEW"}
    prices = _minute(source, clock, 3, "NEW", "BAD")
    assert (list(prices.bars), prices.refused, prices.unanswered) == (["BAD"], ("NEW",), ())


def test_asks_a_second_apart_try_tickers_alone_only_every_thirty_seconds():
    """The measuring script asks each second: four requests each time would pass Alpaca's limit."""
    alpaca = RefusingAlpaca("AAPL", "MSFT", "NVDA")
    clock = Clock(_at(15, 1, 0))
    source = _source(alpaca, clock)
    _ask(source, "AAPL", "MSFT", "NVDA")
    alpaca.asked.clear()
    for second in range(1, 60):
        clock.now = _at(15, 1, second)
        _ask(source, "AAPL", "MSFT", "NVDA")
    assert len(alpaca.asked) == 59 + 3 + 3  # tried alone at 1 s and 31 s


def test_an_ask_that_was_cut_off_is_carried_on_by_the_next():
    """Five refused of 33 take 37 requests, and 20 fit in an ask at 1 s an answer. NEW, first
    wanted in the second ask, is a request of its own after the groups left over."""
    clock = Clock(_at(15, 1, 5))
    refused = ("T7", "T15", "T23", "T27", "T32")
    alpaca = SlowAlpaca(clock, 1.0, *refused)
    source = _source(alpaca, clock)

    first = _ask(source, *THIRTY_THREE)
    left = ("T6", "T7", "T14", "T15", *(f"T{n}" for n in range(22, 33)))
    assert (len(alpaca.asked), first.unanswered, first.refused) == (20, left, ())

    alpaca.asked.clear()
    wanted = (*THIRTY_THREE[1:], "NEW")  # T0 is no longer wanted
    alpaca.latest = _at(15, 1)
    second = _minute(source, clock, 2, *wanted)
    assert alpaca.asked[:5] == [["T22", "T23"], ["T24", "T25"], ["T26", "T27"], ["T28", "T29"], ["T30", "T31", "T32"]]
    assert alpaca.asked[5:9] == [["T6"], ["T7"], ["T14"], ["T15"]]
    assert (alpaca.asked[10], len(alpaca.asked)) == (["NEW"], 19)
    assert (set(second.bars), second.refused, second.unanswered) == (set(wanted) - set(refused), refused, ())

    alpaca.asked.clear()
    alpaca.latest = _at(15, 2)
    third = _minute(source, clock, 3, *wanted)
    assert (len(alpaca.asked), set(third.bars)) == (6, set(wanted) - set(refused))


def test_an_ask_stops_after_twenty_seconds_and_keeps_what_was_answered():
    """At 8 s an answer: all 33 refused at 8 s, the first 16 answered at 16 s, and the request
    for the other 17, among them the refused one, is cut off after the 4 s left."""
    clock = Clock(_at(15, 1, 5))
    alpaca = SlowAlpaca(clock, 8.0, "T32")
    prices = _ask(_source(alpaca, clock), *THIRTY_THREE)
    assert (alpaca.timeouts, clock.now) == ([15.0, 12.0, 4.0], _at(15, 1, 25))
    assert (tuple(prices.bars), prices.refused, prices.unanswered, prices.error) == (
        THIRTY_THREE[:16], (), THIRTY_THREE[16:], "Time ran out 20 seconds into asking Alpaca for minute prices")


def test_no_request_starts_after_the_twenty_seconds():
    """Every request refused at 2 s an answer: ten requests, and none at 20 s."""
    clock = Clock(_at(15, 1, 5))
    alpaca = SlowAlpaca(clock, 2.0, *THIRTY_THREE)
    prices = _ask(_source(alpaca, clock), *THIRTY_THREE)
    assert (len(alpaca.asked), clock.now) == (10, _at(15, 1, 25))
    assert prices == MinutePrices(unanswered=THIRTY_THREE,
                                  error="Time ran out 20 seconds into asking Alpaca for minute prices")


def test_a_failure_while_looking_for_a_refused_ticker_stops_the_asking():
    """The bars already answered are kept; the rate limit sets off no further request."""
    alpaca = Alpaca(_http(400), {"bars": {"AAPL": _raw(_at(15, 0))}}, _http(429))
    prices = _ask(_source(alpaca, Clock(_at(15, 1, 5))), "AAPL", "MSFT")
    assert len(alpaca.requests) == 3
    assert (list(prices.bars), prices.refused, prices.unanswered, prices.error) == (
        ["AAPL"], (), ("MSFT",), "Alpaca's limit on requests was reached (HTTP 429)")


def test_a_minute_that_ends_while_the_answer_is_on_its_way_is_not_finished():
    """Asked at 15:00:59.8 and answered at 15:01:00.2, so the 15:00 bar may still be partial."""
    clock = Clock(_at(15, 0, 59) + timedelta(milliseconds=800))
    closes = iter([101.0, 101.5])

    def slow(_request, timeout=15.0):
        clock.now += timedelta(milliseconds=400)
        return {"bars": {"AAPL": _raw(_at(15, 0), close=next(closes))}}

    source = _source(slow, clock)
    assert _ask(source, "AAPL").bars == {}
    clock.now = _at(15, 1, 5)
    assert _ask(source, "AAPL").bars["AAPL"][0].close == 101.5


def test_an_unknown_source_is_refused_at_the_start():
    alpaca = Alpaca()
    with pytest.raises(ValueError, match="^unknown minute price source 'alpaca_sip'; the sources are: alpaca_iex$"):
        MinutePriceSource("alpaca_sip", Keys(KEY, SECRET), fetch=alpaca)
    assert alpaca.requests == []


def test_keys_reach_no_log_error_or_file(tmp_path, monkeypatch, caplog, capfd):
    """The library quotes a malformed key in its own error, so a real request is built with one."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("a test reached for the network"))
    caplog.set_level(logging.DEBUG)
    source = MinutePriceSource("alpaca_iex", Keys(KEY, f"{SECRET}\n"))

    malformed = _ask(source, "AAPL")
    refused = _ask(_source(Alpaca(_http(403)), Clock(_at(15, 1))), "AAPL")

    assert malformed == MinutePrices(unanswered=("AAPL",), error="The request to Alpaca for minute prices failed (ValueError)")
    shown = "".join([repr(malformed), repr(refused), repr(source), repr(vars(source)), caplog.text, *capfd.readouterr()])
    assert KEY not in shown and SECRET not in shown
    assert list(tmp_path.iterdir()) == []


# --- scripts/measure-minute-bars.py -------------------------------------------------------------


@pytest.fixture(scope="module")
def script():
    path = Path(__file__).resolve().parents[1] / "scripts" / "measure-minute-bars.py"
    spec = importlib.util.spec_from_file_location("measure_minute_bars", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_percentiles_are_values_that_were_measured(script):
    values = [float(n) for n in range(200, 0, -1)]
    assert [script.percentile(values, p) for p in (50, 95, 99)] == [100.0, 190.0, 198.0]
    assert [script.percentile([4.0, 2.0, 3.0], p) for p in (50, 95, 99)] == [3.0, 4.0, 4.0]


def test_the_measurement_times_each_bar_from_its_minutes_end(script):
    """A two-minute session. The first minute's bar appears 3 seconds after it ends, and the
    ask at 15:01:03.63 is the first to see it. Asks then fail for 10 seconds around the second
    minute's end, so its bar can't be timed."""
    opens, closes = _at(15, 0), _at(15, 2)
    clock = Clock(_at(14, 58, 30))

    class Session:
        def __call__(self, request, timeout=15.0):
            if _at(15, 1, 55) <= clock.now < _at(15, 2, 5):
                raise TimeoutError
            if clock.now >= _at(15, 2, 1):
                return {"bars": {"SPY": _raw(_at(15, 1))}}
            if clock.now >= _at(15, 1, 3):
                return {"bars": {"SPY": _raw(_at(15, 0))}}
            return {"bars": {"SPY": _raw(_at(14, 59))}}

    slept, said = [], []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock.now += timedelta(seconds=seconds)

    measurement = script.Measurement()
    source = MinutePriceSource("alpaca_iex", Keys(KEY, SECRET), fetch=Session(), now=clock)
    script.measure(source, ["SPY"], opens, closes, measurement=measurement, now=clock, sleep=sleep, say=said.append)

    assert slept[:3] == [60.0, 30.0, 1.01]  # waits for the open, then asks each second
    assert clock.now == _at(15, 4) + timedelta(milliseconds=380)
    assert measurement.report() == (
        "seconds from a minute's end until its bar appeared: median 3.6, 95th percentile 3.6, "
        "99th percentile 3.6, longest 3.6\n"
        "this Mac's clock against Alpaca's: unknown, so the seconds may be wrong by any difference\n"
        "bars timed: 1; not timed, after a gap in the answers: 1; unreadable: 0; asks with an error: 10\n"
        "  10 x Alpaca didn't answer the request for minute prices in time")
    assert said == ["10:01 ET: Alpaca didn't answer the request for minute prices in time"]


def test_the_measurement_asks_for_a_refused_ticker_once_a_minute_and_times_the_others(script):
    clock = Clock(_at(15, 0))
    alpaca = RefusingAlpaca("BAD")
    measurement = script.Measurement()

    def sleep(seconds: float) -> None:
        clock.now += timedelta(seconds=seconds)

    script.measure(MinutePriceSource("alpaca_iex", Keys(KEY, SECRET), fetch=alpaca, now=clock), ["SPY", "BAD"],
                   _at(15, 0), _at(15, 1), measurement=measurement, now=clock, sleep=sleep, say=lambda _: None)

    assert alpaca.asked[:5] == [["SPY", "BAD"], ["SPY"], ["BAD"], ["SPY"], ["SPY"]]
    assert [round(s, 2) for s in measurement.seconds] == [0.6]  # the ask at 15:01:00.60
    assert measurement.errors == {"Alpaca refused the request for BAD (HTTP 400)": 3}  # at 0, 60.6 and 121.2 s


@pytest.mark.parametrize(("refused", "until", "lines"), [
    # Five seconds of refusing everything: no ticker is to blame, and the run goes on.
    (None, _at(15, 0, 5), ["refused: BAD/X for 7.0 minutes, still refused"]),
    # Asked for at 0, 60.6, 121.2 and 181.8 s, T9 is first accepted at 181.8 s, 3.0 minutes on.
    ("T9", _at(15, 2, 30), ["refused: BAD/X for 7.0 minutes, still refused",
                            "refused: T9 for 3.0 minutes, accepted again"]),
])
def test_a_refusal_never_ends_the_measurement_and_the_report_says_how_long_it_lasted(script, refused, until, lines):
    """A five-minute session, asked about until two minutes after its close: the last ask is at
    419.15 s. BAD/X is malformed, so it is refused throughout."""
    clock = Clock(_at(15, 0))
    asked_at = []

    def alpaca(request, timeout=15.0):
        [symbols] = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)["symbols"]
        asked_at.append(clock.now)
        if clock.now < until and (refused is None or refused in symbols.split(",")):
            raise _http(400)
        return {"bars": {}}

    def sleep(seconds: float) -> None:
        clock.now += timedelta(seconds=seconds)

    measurement = script.Measurement()
    script.measure(MinutePriceSource("alpaca_iex", Keys(KEY, SECRET), fetch=alpaca, now=clock),
                   [*(f"T{n}" for n in range(10)), "BAD/X"], _at(15, 0), _at(15, 5),
                   measurement=measurement, now=clock, sleep=sleep, say=lambda _: None)

    assert asked_at[-1] == _at(15, 6, 59) + timedelta(milliseconds=150)
    assert [line for line in measurement.report().splitlines() if line.startswith("refused: ")] == lines


class _Response:
    def __init__(self, date_header: str | None) -> None:
        self.headers = {"Date": date_header} if date_header else {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def read(self) -> bytes:
        return b'{"bars": {}}'


@pytest.mark.parametrize(("ahead", "reported"), [(0.3, "+0.25"), (-0.5, "-0.55")])
def test_the_report_gives_the_clocks_offset_from_the_servers_and_its_precision(script, monkeypatch, ahead, reported):
    """120 asks 1.01 s apart, each answered 0.09 s later, by a server that stamps whole seconds
    as it answers. The asks fall at every hundredth of a second, so the bounds are
    (0.99 - 0.09) - 1 = 0.10 s below ``ahead``, and ``ahead`` itself."""
    server = Clock(_at(15, 0))
    offset = script.ClockOffset()

    def urlopen(_request, timeout):
        server.now += timedelta(milliseconds=90)
        return _Response(server.now.strftime("%a, %d %b %Y %H:%M:%S GMT"))

    monkeypatch.setattr(script.urllib.request, "urlopen", urlopen)
    fetch = script.dated_fetch(offset, now=lambda: server.now + timedelta(seconds=ahead))
    for _ in range(120):
        assert fetch(None, 15.0) == {"bars": {}}
        server.now += timedelta(milliseconds=920)
    assert offset.report() == (
        f"this Mac's clock against Alpaca's: {reported} seconds, give or take 0.05 "
        "(+ is ahead, which makes the seconds too long by that much; they are not corrected)")


def test_an_answer_without_a_date_leaves_the_offset_unknown(script, monkeypatch):
    offset = script.ClockOffset()
    monkeypatch.setattr(script.urllib.request, "urlopen", lambda *_a, **_k: _Response(None))
    script.dated_fetch(offset, now=Clock(_at(15, 0)))(None, 15.0)
    offset.add(_at(15, 0), _at(15, 0), "not a date")
    assert offset.report() == (
        "this Mac's clock against Alpaca's: unknown, so the seconds may be wrong by any difference")


def test_a_clock_that_moved_widens_the_offsets_precision(script):
    """One block is 0.0 to 0.2 seconds ahead, the next 1.0 to 1.2: 0.6, give or take 0.6."""
    offset = script.ClockOffset()
    for ahead in (0.0, 1.0):
        for _ in range(60):
            offset.add(_at(15, 0) + timedelta(seconds=ahead + 1.0), _at(15, 0) + timedelta(seconds=ahead + 1.2),
                       "Fri, 27 Nov 2026 15:00:00 GMT")
            offset.add(_at(15, 0) + timedelta(seconds=ahead), _at(15, 0) + timedelta(seconds=ahead + 0.2),
                       "Fri, 27 Nov 2026 15:00:00 GMT")
    assert offset.report().startswith("this Mac's clock against Alpaca's: +0.60 seconds, give or take 0.60 (")


def test_the_script_shows_no_key_and_writes_no_file(script, tmp_path, monkeypatch, caplog, capsys):
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("SIGMARAIL_ALPACA_PROFILE_ID", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setattr(script, "get_studio_alpaca_credentials", lambda _: {"api_key": KEY, "api_secret": SECRET})
    monkeypatch.setattr(script, "_utc_now", Clock(_at(18, 30)))

    def refuse(*_args, **_kwargs):
        raise requests.exceptions.InvalidHeader(f"Invalid header value {SECRET!r}")

    monkeypatch.setattr(alpaca_bars.requests, "get", refuse)
    with pytest.raises(SystemExit) as failed:
        script.main([])
    monkeypatch.setattr(script, "fetch_market_calendar", lambda **_: [(date(2026, 11, 27), "09:30", "13:00")])
    with pytest.raises(SystemExit) as closed:
        script.main([])

    out, err = capsys.readouterr()
    assert (failed.value.code, closed.value.code, out) == (2, 2, "")
    assert err == ("error: Alpaca market-calendar request failed\n"
                   "error: the 2026-11-27 session has closed\n")
    assert KEY not in caplog.text and SECRET not in caplog.text
    assert list(tmp_path.iterdir()) == []


def test_an_interrupted_run_prints_what_it_measured(script, monkeypatch, capsys):
    monkeypatch.setenv("SIGMARAIL_ALPACA_PROFILE_ID", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setattr(script, "get_studio_alpaca_credentials", lambda _: {"api_key": KEY, "api_secret": SECRET})
    monkeypatch.setattr(script, "fetch_market_calendar", lambda **_: [(date(2026, 11, 27), "09:30", "13:00")])
    monkeypatch.setattr(script, "_utc_now", Clock(_at(14, 0)))

    def interrupted(*_args, measurement, **_kwargs):
        measurement.seconds.append(2.5)
        raise KeyboardInterrupt

    monkeypatch.setattr(script, "measure", interrupted)
    assert script.main(["--tickers", "SPY", "QQQ"]) == 0
    out = capsys.readouterr().out
    assert out == (
        "alpaca_iex, 2026-11-27, 09:30 to 13:00 ET, 2 tickers: SPY QQQ\n"
        "stopped before the close\n"
        "seconds from a minute's end until its bar appeared: median 2.5, 95th percentile 2.5, "
        "99th percentile 2.5, longest 2.5\n"
        "this Mac's clock against Alpaca's: unknown, so the seconds may be wrong by any difference\n"
        "bars timed: 1; not timed, after a gap in the answers: 0; unreadable: 0; asks with an error: 0\n")
