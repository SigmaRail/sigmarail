"""A paper decision before the open that starts at or after 09:25 New York isn't made (#1579, ADR 0150 rule 7).

An engine paused through the morning runs the 09:00 decision when it wakes. The session is
skipped with one alert, and what already rests stays. The session is the real New York day: an
event missed on an earlier day does nothing before this day's 09:00. Real money and backtests decide as before.
``AlgorithmImports`` is stubbed; only the broker and the clock are made up.
"""

from __future__ import annotations

import json
import types
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_live_restart import _restarted
from tests.test_v3_lean_paper_sessions import _alerts, _index, _paper_algorithm, _write_file, paper  # noqa: F401

REASON = "the decision started at {} ET, and it must start before 09:25 ET to trade at the open"
ALERT = ("The strategy made no decision for 2025-06-04. The decision started at {} ET, and it must start before 09:25 "
         "ET to trade at the open. No new orders were placed, and protective stops already in place were left as they "
         "were. If the engine wasn't running after the open, a stop price reached in that time may have been missed. "
         "The strategy decides again before the next session. Check whether the server was asleep, paused or "
         "overloaded that morning. If you don't run the server, tell whoever does.")


def _at(algorithm, *clock, lean=None, day=4, month=6):
    """The real clock at ``clock`` that day in New York; LEAN's at ``lean`` on June 4, or the same."""
    algorithm.Time = datetime(2025, 6, 4, *lean) if lean else datetime(2025, month, day, *clock)
    return _really(algorithm, datetime(2025, month, day, *clock))


def _really(algorithm, new_york):
    """Only the computer's clock moves; LEAN's time stands where it was."""
    real = new_york.replace(tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
    algorithm._wall_clock = lambda: real
    return algorithm


def _resting(harness, *clock, lean=None):  # noqa: F811
    """A paper run holding 10 AAA behind a stop at 45, whose decision would sell them all."""
    algorithm = _restarted(harness)
    algorithm._paper = True
    algorithm._package = types.SimpleNamespace(strategy={}, params={}, hashes={})
    algorithm._runtime.capture = types.SimpleNamespace(classification={})
    algorithm._runtime.note_skipped_data_date = lambda day: algorithm.counted.append(day.isoformat())
    algorithm.counted = []
    algorithm._read_capture_file = lambda previous: ("sha256:capture", None)
    algorithm._subscribe_new_tickers = lambda previous: []
    return _at(algorithm, *clock, lean=lean)


def test_a_decision_that_starts_at_09_24_59_is_made(paper):  # noqa: F811
    harness, root = paper  # noqa: F811
    _write_file(root)
    algorithm = _at(_paper_algorithm(harness), 9, 24, 59)

    algorithm._decide_session()

    assert [c.session.isoformat() for c in algorithm.contexts] == ["2025-06-04"]
    assert algorithm._decisions[0]["skipped"] is False and algorithm.alerts == []


@pytest.mark.parametrize("clock, lean, said", [
    ((9, 25, 0), None, "09:25"),
    ((9, 40, 0), None, "09:40"),
    ((9, 40, 0), (9, 0, 0), "09:40"),  # LEAN's time still stands where the engine was paused
])
def test_from_09_25_it_is_skipped_with_one_alert_no_order_and_the_stop_untouched(paper, clock, lean, said):  # noqa: F811
    harness, root = paper  # noqa: F811
    algorithm = _resting(harness, *clock, lean=lean)
    stops = algorithm.broker.stops()

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert (record["session"], record["skipped"], record["reason"]) == ("2025-06-04", True, REASON.format(said))
    (alert,) = _alerts(root)
    assert (alert["kind"], alert["session"], alert["message"]) == ("session_skipped", "2025-06-04", ALERT.format(said))
    (line,) = _index(root)
    assert (line["session"], line["skipped"], line["reason"]) == ("2025-06-04", True, REASON.format(said))
    assert algorithm.contexts == [] and algorithm.broker.sales() == [] and algorithm.broker.cancels == []
    assert stops and algorithm.broker.stops() == stops
    assert algorithm.counted == ["2025-06-03"]  # the data date still counts, as for a missing file


@pytest.mark.parametrize("left", [".json", "decided marker"])
def test_a_session_decided_before_a_restart_is_not_marked_skipped(paper, left):  # noqa: F811
    harness, root = paper  # noqa: F811
    (root / "results" / "sessions").mkdir()
    name = f"2025-06-04{left if left == '.json' else harness.DECIDED_SUFFIX}"
    record = {"session": "2025-06-04", "skipped": False, "order_ids": []}
    (root / "results" / "sessions" / name).write_text(json.dumps(
        {"decision": record, "sha256": "x"} if left == ".json" else record))
    algorithm = _at(_paper_algorithm(harness), 9, 40)

    algorithm._decide_session()

    (line,) = _index(root)
    assert (line["session"], line["skipped"]) == ("2025-06-04", False)
    assert not any("made no decision" in alert for alert in algorithm.alerts)


# ----- a pause into a day the exchange is closed ------------------------------------------------------


def _exchange(algorithm):
    """The exchange's calendar in early July 2025: closed on Friday the 4th and at weekends."""
    opens = [datetime(2025, 7, day, 9, 30) for day in (1, 2, 3, 7, 8)]
    hours = algorithm.Securities["SPY"].Exchange.Hours
    hours.GetNextMarketOpen = lambda at, extended: next(o for o in opens if o > at)
    hours.GetPreviousTradingDay = lambda at: next(o for o in reversed(opens) if o.date() < at.date())
    return algorithm


@pytest.mark.parametrize("day", [4, 5], ids=["a Friday holiday", "a Saturday"])
@pytest.mark.parametrize("clock", [(8, 10), (9, 40)])
def test_an_engine_that_wakes_while_the_exchange_is_closed_neither_decides_nor_skips(paper, day, clock):  # noqa: F811
    harness, root = paper  # noqa: F811
    _write_file(root, as_of="2025-07-03")
    algorithm = _exchange(_paper_algorithm(harness))
    _at(algorithm, *clock, day=day, month=7)
    algorithm.Log = lambda message: None

    algorithm._decide_session()

    assert algorithm.contexts == [] and algorithm._decisions == []
    assert not (root / "monitor" / "alerts.jsonl").exists()
    assert not list((root / "results").glob("sessions/*"))

    _at(algorithm, 9, 0, day=7, month=7)
    algorithm._decide_session()  # Monday

    assert [(c.session.isoformat(), c.data_through.isoformat()) for c in algorithm.contexts] == [
        ("2025-07-07", "2025-07-03")]


# ----- the session is the real day, whatever LEAN's time says ------------------------------------------

SUN_NOON, MON_9, MON_EVENING = datetime(2025, 7, 6, 12), datetime(2025, 7, 7, 9), datetime(2025, 7, 7, 20)
TUE_6, TUE_9, TUE_9_05, TUE_10 = (datetime(2025, 7, 8, *clock) for clock in ((6,), (9,), (9, 5), (10,)))


@pytest.fixture
def july(paper):  # noqa: F811
    """A paper run in early July 2025 with every file through Monday the 7th, LEAN's time on Sunday."""
    harness, root = paper  # noqa: F811
    for day in ("2025-07-03", "2025-07-07"):
        _write_file(root, as_of=day)
    algorithm = _exchange(_paper_algorithm(harness))
    algorithm.Log = lambda message: None
    algorithm.Time = algorithm.UtcTime = SUN_NOON
    return algorithm, root


def _decided(algorithm):
    return [(c.session.isoformat(), c.data_through.isoformat()) for c in algorithm.contexts]


def test_a_stale_sunday_does_not_use_up_mondays_decision(july):
    algorithm, root = july

    _really(algorithm, datetime(2025, 7, 7, 9, 5))._decide_session()

    assert _decided(algorithm) == [("2025-07-07", "2025-07-03")]
    assert [(line["session"], line["skipped"]) for line in _index(root)] == [("2025-07-07", False)]


def test_a_stale_monday_evening_does_not_hide_tuesdays_decision(july):
    algorithm, root = july
    algorithm.Time = MON_9
    _really(algorithm, MON_9)._decide_session()
    algorithm.Time = algorithm.UtcTime = MON_EVENING

    _really(algorithm, TUE_9_05)._decide_session()

    assert _decided(algorithm) == [("2025-07-07", "2025-07-03"), ("2025-07-08", "2025-07-07")]
    assert [line["session"] for line in _index(root)] == ["2025-07-07", "2025-07-08"]


@pytest.mark.parametrize("missed", [1, 3])
def test_a_missed_event_that_runs_before_09_00_leaves_the_day_its_own_decision(july, missed):
    algorithm, root = july
    algorithm.Time = MON_9

    for clock in (TUE_6, datetime(2025, 7, 8, 8, 59, 59, 999999)):
        for _ in range(missed):
            _really(algorithm, clock)._decide_session()

    assert algorithm.contexts == [] and algorithm._decisions == []
    assert algorithm._decided_sessions == set()
    assert not (root / "monitor" / "alerts.jsonl").exists() and not list((root / "results").glob("sessions/*"))

    _really(algorithm, TUE_9)._decide_session()

    assert _decided(algorithm) == [("2025-07-08", "2025-07-07")]


@pytest.mark.parametrize("missed", [1, 3])
def test_resuming_on_tuesday_at_10_00_skips_tuesday_once_and_says_nothing_of_monday(july, missed):
    algorithm, root = july
    algorithm.Time = MON_9

    for _ in range(missed):
        _really(algorithm, TUE_10)._decide_session()

    (alert,), (line,) = _alerts(root), _index(root)
    assert alert["message"] == ALERT.replace("2025-06-04", "2025-07-08").format("10:00")
    assert (alert["session"], alert["at"]) == ("2025-07-08", "2025-07-08T14:00:00Z")  # not LEAN's Sunday
    assert (line["session"], line["skipped"], line["reason"]) == ("2025-07-08", True, REASON.format("10:00"))
    assert algorithm.contexts == [] and [d["data_through"] for d in algorithm._decisions] == ["2025-07-07"]


def test_three_missed_events_in_time_give_one_decision(july):
    algorithm, root = july

    for _ in range(3):
        _really(algorithm, TUE_9_05)._decide_session()

    assert _decided(algorithm) == [("2025-07-08", "2025-07-07")]
    assert len(_index(root)) == 1 and algorithm.alerts == []


@pytest.mark.parametrize("utc, sessions, skipped", [
    ((13, 59, 59), [], []),  # 08:59:59 in winter, when New York is five hours behind UTC
    ((14, 0, 0), ["2025-01-07"], [False]),
    ((14, 24, 59), ["2025-01-07"], [False]),
    ((14, 25, 0), ["2025-01-07"], [True]),
])
def test_a_winter_day_runs_on_new_yorks_winter_time(paper, utc, sessions, skipped):  # noqa: F811
    harness, root = paper  # noqa: F811
    _write_file(root, as_of="2025-01-06")
    algorithm = _paper_algorithm(harness)
    algorithm.Log = lambda message: None
    algorithm.Securities["SPY"].Exchange.Hours.GetPreviousTradingDay = lambda at: datetime(2025, 1, 6)
    algorithm.Time = datetime(2025, 1, 7, 9)
    algorithm._wall_clock = lambda: datetime(2025, 1, 7, *utc, tzinfo=timezone.utc)

    algorithm._decide_session()

    assert [d["session"] for d in algorithm._decisions] == sessions
    assert [d["skipped"] for d in algorithm._decisions] == skipped


def test_an_early_event_expires_nothing_and_the_days_own_expires_what_is_from_before_it(paper):  # noqa: F811
    """LEAN's time stands on June 3 at 20:00 throughout."""
    harness, _ = paper  # noqa: F811
    algorithm = _resting(harness, 6, 0)
    algorithm.Log = lambda message: None
    algorithm.Time = algorithm.UtcTime = datetime(2025, 6, 3, 20)
    settled = []
    algorithm._settle_orders = lambda before: settled.append(before.isoformat()) or (False, True)

    algorithm._decide_session()
    assert settled == []

    _really(algorithm, datetime(2025, 6, 4, 9, 25))._decide_session()
    assert settled == ["2025-06-04"]


def test_orders_and_stops_placed_on_waking_are_dated_the_real_day(paper):  # noqa: F811
    """LEAN's time stands on June 3 at 20:00; the decision runs on June 4 at 09:05."""
    harness, _ = paper  # noqa: F811
    algorithm = _resting(harness, 9, 5)
    algorithm.Time = algorithm.UtcTime = datetime(2025, 6, 3, 20)
    placed = algorithm._live_protection().desk.place_stop("AAA", 10, 44.0, "x-1")
    sale = algorithm._live_protection().desk.market_sale("AAA", 1, "x-2")

    assert [(algorithm._orders[i]["submitted_for"], algorithm._orders[i]["placed_at"]) for i in (placed, sale)] == [
        ("2025-06-04", "2025-06-04T13:05:00+00:00")] * 2


@pytest.mark.parametrize("live", [True, False])
def test_real_money_and_a_backtest_still_decide_at_09_40(harness, live):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: seen.append(context) or [])
    algorithm.LiveMode, seen = live, []
    algorithm.Time = datetime(2025, 6, 4, 9, 40)
    _really(algorithm, datetime(2025, 7, 5, 12))  # the computer's clock isn't read

    algorithm._decide_session()

    assert [(c.session.isoformat(), c.data_through.isoformat()) for c in seen] == [("2025-06-04", "2025-06-03")]
    assert algorithm._decisions[0]["skipped"] is False


def test_a_paper_decision_at_the_close_is_not_late(paper):  # noqa: F811
    harness, root = paper  # noqa: F811
    _write_file(root, as_of="2025-06-04")
    algorithm = _at(_paper_algorithm(harness), 15, 45)
    algorithm._decide_mode = "at_close"

    algorithm._decide_session()

    assert not any("made no decision" in alert for alert in algorithm.alerts)
    assert algorithm._decisions[0]["skipped"] is False


def test_the_real_clock_is_the_computers(harness):  # noqa: F811
    before = datetime.now(timezone.utc)
    assert before <= harness.SigmaRailV3Algorithm()._wall_clock() <= datetime.now(timezone.utc)
