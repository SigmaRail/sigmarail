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

    def __call__(self, request):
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
        starts.append({ticker: bar.start for ticker, bar in _ask(source, "AAPL").bars.items()})
    assert starts == [{"AAPL": _at(15, 0)}, {}, {}, {"AAPL": _at(15, 3)}]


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
    assert _ask(source, "AAPL").bars["AAPL"].start == _at(15, 0)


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
    ({"message": "sorry"}, "Alpaca's answer to the request for minute prices has no list of bars"),
    (None, "Alpaca's answer to the request for minute prices has no list of bars"),
])
def test_a_failed_ask_gives_no_price_and_one_error_and_the_next_minute_is_tried(failure, error):
    clock = Clock(_at(15, 1, 5))
    alpaca = Alpaca({"bars": {"AAPL": _raw(_at(15, 0))}}, failure, {"bars": {"AAPL": _raw(_at(15, 2))}})
    source = _source(alpaca, clock)
    _ask(source, "AAPL")

    clock.now = _at(15, 2, 5)
    assert _ask(source, "AAPL") == MinutePrices(error=error)
    assert len(alpaca.requests) == 2  # no retry inside the ask

    clock.now = _at(15, 3, 5)
    after = _ask(source, "AAPL")
    assert (after.bars["AAPL"].start, after.error) == (_at(15, 2), None)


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

    assert malformed == MinutePrices(error="The request to Alpaca for minute prices failed (ValueError)")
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
    """A two-minute session. The first minute's bar appears 3 seconds after it ends. Asks then
    fail for 10 seconds around the second minute's end, so its bar can't be timed."""
    opens, closes = _at(15, 0), _at(15, 2)
    clock = Clock(_at(14, 58, 30))

    class Session:
        def __call__(self, request):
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

    assert slept[:3] == [60.0, 30.0, 1.0]  # waits for the open, then asks each second
    assert clock.now == _at(15, 4)
    assert measurement.report() == (
        "seconds from a minute's end until its bar appeared: median 3.0, 95th percentile 3.0, "
        "99th percentile 3.0, longest 3.0\n"
        "bars timed: 1; not timed, after a gap in the answers: 1; unreadable: 0; failed asks: 10\n"
        "  10 x Alpaca didn't answer the request for minute prices in time")
    assert said == ["10:01 ET: Alpaca didn't answer the request for minute prices in time"]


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
        "bars timed: 1; not timed, after a gap in the answers: 0; unreadable: 0; failed asks: 0\n")
