"""A paper decision before the open that starts at or after 09:25 New York isn't made (#1579, ADR 0150 rule 7).

An engine paused through the morning runs the 09:00 decision when it wakes. The session is
skipped with one alert, and what already rests stays. Real money and backtests decide as before.
``AlgorithmImports`` is stubbed; only the broker and the clock are made up.
"""

from __future__ import annotations

import json
import types
from datetime import datetime, timedelta, timezone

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
    """The real clock at ``clock`` that day, New York (UTC-4); LEAN's at ``lean`` on June 4, or the same."""
    real = datetime(2025, month, day, *clock)
    algorithm.Time = datetime(2025, 6, 4, *lean) if lean else real
    algorithm._wall_clock = lambda: (real + timedelta(hours=4)).replace(tzinfo=timezone.utc)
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


def test_an_engine_that_wakes_on_a_later_day_says_which(paper):  # noqa: F811
    harness, root = paper  # noqa: F811
    algorithm = _at(_paper_algorithm(harness), 8, 10, lean=(9, 0), day=5)

    algorithm._decide_session()

    assert _alerts(root)[0]["message"] == ALERT.format("2025-06-05 08:10")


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


@pytest.mark.parametrize("live", [True, False])
def test_real_money_and_a_backtest_still_decide_at_09_40(harness, live):  # noqa: F811
    algorithm = _at(_restarted(harness, decide=lambda context: seen.append(context) or []), 9, 40)
    algorithm.LiveMode, seen = live, []

    algorithm._decide_session()

    assert [c.session.isoformat() for c in seen] == ["2025-06-04"]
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
