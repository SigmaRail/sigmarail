"""Live restarts and held closing sales (#896 review of ADR 0028 rule 6 and ADR 0099).

A restart must never send a closing sale while its stop still rests (finding 1), never lose a
held sale's outcome (2), never leave a position without its stop when a sale is refused (3),
never send a session's orders twice (4), and never leave a position unsold and unprotected
because the process stopped while a sale waited (5). ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import json
import types
from datetime import datetime, timedelta

import pytest

from sigmarail_lab.v3.decision import Bar, OrderIntent
from tests.test_v3_lean_harness_unpriced import PREVIOUS, _algorithm, harness  # noqa: F401
from tests.test_v3_lean_live_closing_sale import EXIT, _book, live  # noqa: F401
from tests.v3_fake_broker import FakeBroker, LeanDefaultBrokerageModel


class _Store(dict):
    def ContainsKey(self, key):
        return key in self

    def Read(self, key):
        return self[key]

    def Save(self, key, value):
        self[key] = value


HELD_KEY = "sigmarail/v3-held/d1.json"


def _restarted(harness, *, decide=None, broker=None, store=None, at=(9, 0), day=4, stop=45.0, held=10):
    """A new process on ``broker``'s account (by default 10 AAA held, guarded by a stop at 45):
    no orders of its own, the state's position with its stop."""
    bars = {"AAA": Bar(PREVIOUS, 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars, decide=decide or (lambda context: [EXIT]), tickets=[])
    algorithm.LiveMode = True
    algorithm.Time = datetime(2025, 6, day, *at)
    algorithm._runtime = _book(stop)
    algorithm._count_record_bytes = lambda *items: None
    algorithm.Log = algorithm.alerts.append
    algorithm.ObjectStore = store if store is not None else _Store()
    algorithm._held_key = HELD_KEY
    if broker is None:
        broker = FakeBroker(algorithm, harness, held={"AAA": held}, first_id=20)
        broker.rest(31, "AAA", -held, 45.0, "v3:attach_stop:3")
        broker.next_id = 31
    else:
        broker.restart(algorithm)
    algorithm.broker = broker
    # As a live deployment's Initialize sets it: LEAN's model, with no order change at a split.
    algorithm.BrokerageModel = harness._live_brokerage_model(LeanDefaultBrokerageModel)
    algorithm._split_history = broker.split_history
    algorithm._started_at = algorithm.Time
    return algorithm


def _stop_id(broker, ticker="AAA"):
    ((order_id, _, _),) = broker.stops(ticker)
    return order_id


def _saved(store):
    return json.loads(store[HELD_KEY])["held"]


def _paper(algorithm, tmp_path):
    algorithm._paper = True
    algorithm._paper_sessions_dir = lambda: tmp_path / "sessions"
    algorithm._read_capture_file = lambda previous: ("sha256:capture", None)
    algorithm._subscribe_new_tickers = lambda previous: []
    algorithm._write_paper_session = lambda record, **kwargs: (tmp_path / "sessions").mkdir(
        exist_ok=True) or (tmp_path / "sessions" / f"{record['session']}.json").write_text(json.dumps(record))
    return algorithm


def _index(tmp_path):
    path = tmp_path / "sessions" / "index.json"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# --- blocking findings -----------------------------------------------------------------------


def test_1_after_a_restart_a_closing_sale_waits_for_the_resting_stops_cancel(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker

    algorithm._decide_session()

    assert algorithm._decisions[0]["order_ids"] == [] and broker.sales() == []  # not sent while the stop rests
    assert broker.cancels == [31]
    assert algorithm._decisions[0]["held_for_cancel"][0]["stop_order_id"] == 31
    broker.check()


def test_2_a_held_sales_outcome_and_its_order_are_written(live, tmp_path):  # noqa: F811
    harness, algorithm = live
    _paper(algorithm, tmp_path)
    algorithm._decide_session()

    algorithm.broker.confirm_cancel(7)

    (line,) = [line for line in _index(tmp_path) if line["kind"] == "held_sale"]
    assert (line["session"], line["outcome"], line["order_id"], line["stop_order_id"]) == ("2025-06-04", "sent", 21, 7)
    assert line["order"]["quantity"] == -10 and line["order"]["order_type"] == "moo"


def test_3_a_sale_refused_at_submission_gives_the_stop_back_at_once(live):  # noqa: F811
    harness, algorithm = live
    broker = algorithm.broker
    broker.refuse.add("moo")
    algorithm._decide_session()

    broker.confirm_cancel(7)

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "sale_refused"
    broker.check()


def test_4_a_restart_after_the_first_order_never_sends_the_sessions_orders_again(harness, tmp_path):  # noqa: F811
    buy = OrderIntent("AAA", 5, "moo", "v3:add")
    first = _paper(_restarted(harness, decide=lambda context: [buy]), tmp_path)

    def crash(intent, session):
        raise RuntimeError("the process stopped")

    first._submit = crash
    with pytest.raises(RuntimeError):
        first._decide_session()

    second = _paper(_restarted(harness, decide=lambda context: [buy], broker=first.broker), tmp_path)
    sent = []
    second._submit = lambda intent, session: sent.append(intent) or 21
    second._write_paper_session = type(second)._write_paper_session.__get__(second)
    second._package = types.SimpleNamespace(strategy={}, params={}, hashes={"package": "sha256:pkg"})
    second._runtime.capture = types.SimpleNamespace(classification={})

    second._decide_session()

    assert sent == []
    written = json.loads((tmp_path / "sessions" / "2025-06-04.json").read_text())
    assert written["decision"]["interrupted"] is True and written["slot_record"] is None
    assert [line["kind"] for line in _index(tmp_path)] == ["decision"]


def _held_then_down(harness, *, at=(9, 0), day=4, sent=False):
    """A sale held at ``at`` on 2025-06-``day``, saved (and with ``sent``, sent on its stop's
    confirmed cancel); then the process stops."""
    store = _Store()
    algorithm = _restarted(harness, store=store, at=at, day=day)
    algorithm._decide_session()
    assert list(_saved(store)) == ["AAA"]
    if sent:
        algorithm.broker.confirm_cancel(31)
    algorithm.broker.down()
    return algorithm.broker, store


def test_5_a_sale_waiting_when_the_process_stopped_is_sent_after_the_restart(harness):  # noqa: F811
    broker, store = _held_then_down(harness)
    broker.confirm_cancel(31)  # the cancel confirmed while no process ran: no stop rests

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10))
    restarted._protection_pass()

    assert [(s, k) for _, s, k in broker.sales()] == [(10, "moo")] and broker.stops() == []
    assert _saved(store) == {}
    broker.check()
    ((sale, _, _),) = broker.sales()
    broker.reject(sale)  # if it ends unsold, the position gets its stop back
    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_5_after_the_deadline_the_restart_gives_the_position_its_stop_back(harness):  # noqa: F811
    broker, store = _held_then_down(harness)
    broker.confirm_cancel(31)

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 40))
    restarted._protection_pass()

    assert broker.sales() == []  # too late to sell
    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_5_a_stop_whose_cancel_is_pending_across_a_restart_is_not_asked_again_and_the_sale_waits(harness):  # noqa: F811
    broker, store = _held_then_down(harness)

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 5))
    restarted._protection_pass()
    stop = _stop_id(broker)
    # ADR 0028 rule 6, #896 review A: one change in flight, never asked again while unanswered.
    assert broker.cancels == [31] and broker.updates == [] and broker.sales() == []

    broker.confirm_cancel(stop)  # the first process's cancel, answered to this one
    assert [(s, k) for _, s, k in broker.sales()] == [(10, "moo")]
    broker.check()


def test_5_a_cancel_whose_answer_never_comes_is_alerted_every_minute_and_never_asked_again(harness):  # noqa: F811
    broker, store = _held_then_down(harness)
    broker.pending_cancel.clear()  # the broker lost the request: no answer will come

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 5))
    for minute in range(5, 30):
        restarted.Time = datetime(2025, 6, 4, 9, minute)
        restarted._protection_pass()
        assert broker.cancels == [31] and broker.updates == []  # never asked again
        assert broker.sales() == [] and [s for _, s, _ in broker.stops()] == [10]  # the stop keeps it
        # ADR 0028 rule 6: five minutes from the restart, then an alert at every minute.
        assert ("AAA: no answer since" in (restarted.alerts or [""])[-1]) == (minute >= 10)
    broker.check()
    broker.check()


# --- non-blocking findings -------------------------------------------------------------------


def test_6_a_decision_after_the_deadline_keeps_the_stop_and_sends_nothing(live):  # noqa: F811
    harness, algorithm = live
    algorithm.Time = datetime(2025, 6, 4, 9, 30)

    algorithm._decide_session()

    assert algorithm.broker.cancels == [] and algorithm.broker.stops() == [(7, 10, 45.0)]
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "after_deadline"


def test_7_two_closing_sales_of_one_ticker_sell_no_more_than_is_held(live):  # noqa: F811
    harness, algorithm = live
    algorithm._decide = lambda context: [OrderIntent("AAA", -6, "moo", "v3:a"), OrderIntent("AAA", -6, "moo", "v3:b")]
    algorithm._decide_session()

    algorithm.broker.confirm_cancel(7)

    assert [algorithm._orders[i]["quantity"] for i in algorithm._decisions[0]["order_ids"]] == [-6, -4]
    algorithm.broker.check()


def test_8_a_skipped_paper_session_says_it_is_not_tried_again_today(harness, tmp_path):  # noqa: F811
    algorithm = _paper(_restarted(harness), tmp_path)
    algorithm._read_capture_file = lambda previous: (None, "no capture file")
    algorithm._runtime.note_skipped_data_date = lambda previous: None

    algorithm._decide_session()

    assert "not tried again today" in algorithm.alerts[-1]


# --- the session index (Architect, #896) -----------------------------------------------------


def test_an_index_line_cut_short_is_skipped_and_the_next_line_starts_clean(live, tmp_path):  # noqa: F811
    harness, algorithm = live
    algorithm._paper_sessions_dir = lambda: tmp_path / "sessions"
    algorithm._append_paper_index({"kind": "fill", "n": 1})
    with (tmp_path / "sessions" / "index.json").open("a") as handle:
        handle.write('{"kind":"fi')  # a crash mid-write

    assert algorithm._read_paper_index() == [{"kind": "fill", "n": 1}]
    algorithm._append_paper_index({"kind": "fill", "n": 2})
    assert algorithm._read_paper_index() == [{"kind": "fill", "n": 1}, {"kind": "fill", "n": 2}]


def test_a_session_file_without_its_line_gets_it_on_restart(harness, tmp_path):  # noqa: F811
    algorithm = _paper(_restarted(harness), tmp_path)
    (tmp_path / "sessions").mkdir()
    raw = json.dumps({"decision": {"session": "2025-06-04", "skipped": False}}).encode()
    (tmp_path / "sessions" / "2025-06-04.json").write_bytes(raw)

    algorithm._decide_session()
    algorithm._decided_sessions.clear()
    algorithm._decide_session()  # a second restart adds nothing

    import hashlib

    assert _index(tmp_path) == [{"kind": "decision", "session": "2025-06-04", "file": "2025-06-04.json",
                                 "skipped": False, "sha256": "sha256:" + hashlib.sha256(raw).hexdigest()}]


# --- second round (#896) -----------------------------------------------------------------------


def test_r2_1_a_held_sale_from_an_earlier_session_is_never_sent_after_a_restart(harness):  # noqa: F811
    broker, store = _held_then_down(harness)
    broker.confirm_cancel(31)

    # Restarted the next day before 09:25; the stop is gone, the shares are still held.
    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10), day=5)
    restarted._protection_pass()

    assert broker.sales() == []  # yesterday's sale expired
    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    assert _saved(store) == {}
    broker.check()


def test_r2_1_a_resting_stop_of_an_earlier_sessions_held_sale_stays(harness):  # noqa: F811
    broker, store = _held_then_down(harness)
    broker.pending_cancel.clear()  # its cancel never confirmed

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10), day=5)
    stop = _stop_id(broker)
    cancels = len(broker.cancels)
    restarted._protection_pass()

    assert len(broker.cancels) == cancels and broker.stops() == [(stop, 10, 45.0)]  # it guards the position


def test_r2_2_a_stop_whose_cancel_went_unconfirmed_is_a_resting_stop_after_a_restart(harness):  # noqa: F811
    """There is no late-cancel state: a stop the last process asked to cancel, still resting,
    is the position's stop. If the broker cancels it after all, the position gets one back."""
    broker, store = _held_then_down(harness)

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 40))
    restarted._protection_pass()
    stop = _stop_id(broker)
    assert broker.sales() == []

    broker.confirm_cancel(stop)  # the old process's cancel confirms now

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)] and broker.sales() == []
    broker.check()


def test_r2_3_a_stale_sales_stop_is_not_placed_on_a_position_bought_again(harness):  # noqa: F811
    broker, store = _held_then_down(harness, sent=True)
    (sale,) = broker.sales()
    broker.fill(sale[0])  # sold

    # Two days later the position was bought again, with no stop of its own.
    broker.positions["AAA"] = 10
    restarted = _restarted(harness, broker=broker, store=store, day=6, stop=None)
    restarted._protection_pass()

    assert broker.stops() == []  # its rules give it no stop


def test_r2_4_the_held_sale_is_saved_before_the_stops_cancel_is_requested(harness):  # noqa: F811
    store = _Store()
    algorithm = _restarted(harness, store=store)
    saved_at_cancel = []
    algorithm.Transactions.CancelOrder = lambda order_id, tag="": saved_at_cancel.append(
        json.loads(store.get(HELD_KEY, '{"held": {}}'))["held"])

    algorithm._decide_session()

    assert list(saved_at_cancel[0]) == ["AAA"]


# --- third round (#896) ------------------------------------------------------------------------


def test_r3_1_an_order_event_before_the_first_pass_never_wipes_what_was_saved(harness):  # noqa: F811
    broker, store = _held_then_down(harness)

    _restarted(harness, broker=broker, store=store, at=(9, 10))
    broker.next_id += 1
    broker.rest(broker.next_id, "BBB", 5, None, "v3:entry")
    broker.positions["BBB"] = 0
    broker.reject(broker.next_id)  # an event before the minute's pass has run

    assert list(_saved(store)) == ["AAA"]  # what the last process left waiting is still there
    broker.confirm_cancel(_stop_id(broker))  # and it is acted on
    assert [(s, k) for _, s, k in broker.sales()] == [(10, "moo")] and broker.cancels == [31]


def test_r3_2_a_stop_replaced_since_the_last_save_is_found_by_its_ticker(harness):  # noqa: F811
    broker, store = _held_then_down(harness)
    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10))
    restarted._protection_pass()

    broker.confirm_cancel(_stop_id(broker))  # whatever its id now, its cancel lets the sale go

    assert [(s, k) for _, s, k in broker.sales()] == [(10, "moo")] and broker.stops() == []
    broker.check()


def test_r3_3_only_the_held_sales_and_the_changes_in_flight_are_saved(harness):  # noqa: F811
    broker, store = _held_then_down(harness)

    (entry,) = _saved(store)["AAA"]
    saved = json.loads(store[HELD_KEY])
    assert set(saved) == {"held", "changes", "placing"} and saved["placing"] == {}
    assert (saved["changes"]["AAA"]["tag"], saved["changes"]["AAA"]["target"]) == ("v3:attach_stop:3", 0)
    assert (entry["session"], entry["intent"]["quantity"], entry["trace"]["stop_order_id"]) == ("2025-06-04", -10, 31)


def test_r3_4_an_earlier_days_sale_that_expired_unsold_gives_the_position_its_stop_back(harness):  # noqa: F811
    broker, store = _held_then_down(harness, sent=True)
    (sale,) = broker.sales()

    # It expired unsold while no process ran: the next day the same position is held, no stop rests.
    broker.broker_cancel(sale[0])
    restarted = _restarted(harness, broker=broker, store=store, day=5)
    restarted._protection_pass()

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_r3_5_the_next_days_sale_on_an_unconfirmed_stop_is_sent_when_its_cancel_confirms(live):  # noqa: F811
    harness, algorithm = live
    broker = algorithm.broker
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm._decide_session()
    algorithm.Time = datetime(2025, 6, 4, 9, 25)
    algorithm._protection_pass()  # stop 7's cancel never confirmed; the stop keeps the position
    for minute in range(26, 120):  # the rest of the morning: one change in flight, never asked again
        algorithm.Time = datetime(2025, 6, 4, 9, 0) + timedelta(minutes=minute)
        algorithm._protection_pass()
        assert broker.cancels == [7] and broker.updates == [] and broker.second_changes == 0
    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._protection_pass()  # nothing waits on it: one change in flight, the stop keeps the position
    algorithm._decide_session()  # the next day's exit waits on the same stop
    # One change in flight (ADR 0028 rule 6): the pending cancel isn't asked again, and no
    # replace is asked of the stop meanwhile (#896 review C).
    assert broker.cancels == [7] and [u for u in broker.updates if u[0] == 7] == [] and broker.second_changes == 0
    assert broker.sales() == []

    broker.confirm_cancel(7)  # the stop is gone at last

    assert [(s, k) for _, s, k in broker.sales()] == [(10, "moo")] and broker.stops() == []
    broker.check()


# --- fourth round (#896) -----------------------------------------------------------------------


@pytest.mark.parametrize("stop_rests", [False, True])
def test_r4_1_a_restart_never_places_a_stop_beside_todays_sale(harness, stop_rests):  # noqa: F811
    broker, store = _held_then_down(harness, day=5)
    if not stop_rests:
        broker.confirm_cancel(31)
    else:
        broker.pending_cancel.clear()

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10), day=5)
    restarted._protection_pass()

    if stop_rests:
        # Parked on the stop's cancel, which is in flight and not asked again (#896 review A).
        assert broker.cancels == [31] and broker.sales() == [] and len(broker.stops()) == 1
    else:
        assert [(s, k) for _, s, k in broker.sales()] == [(10, "moo")]  # the stop is gone: today's sale is sent
        assert broker.stops() == []  # no stop beside the sale
    broker.check()


def test_r4_1_a_stop_is_never_placed_while_a_sale_of_the_ticker_is_working(live):  # noqa: F811
    harness, algorithm = live
    broker = algorithm.broker
    broker.next_id += 1
    broker.rest(broker.next_id, "AAA", -10, None, "v3:exit")  # an earlier sale is working...
    broker.orders[7].quantity = 0  # (its stop shrunk to nothing)
    broker.broker_cancel(7)  # ...and its stop is gone

    algorithm._protection_pass()

    assert broker.stops() == []
    broker.check()


def test_r4_2_a_restart_sends_nothing_and_saves_nothing_before_it_has_read_the_saved_sales(harness):  # noqa: F811
    broker, store = _held_then_down(harness, day=5)
    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10), day=5)
    writes = []
    store.Save = lambda key, value: (writes.append(json.loads(value)), dict.__setitem__(store, key, value))

    restarted._protection_pass()

    assert writes and all(list(w["held"]) == ["AAA"] for w in writes)  # each save keeps the last process's sale
    assert broker.cancels == [31] and list(_saved(store)) == ["AAA"]  # and nothing is asked again


def test_r4_3_a_later_sessions_closing_sale_waits_on_the_stop_given_back(live):  # noqa: F811
    harness, algorithm = live
    broker = algorithm.broker
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm._decide_session()
    broker.confirm_cancel(7)  # the 4th's sale goes out
    broker.reject(21)  # and doesn't sell: the stop comes back
    stop = _stop_id(broker)

    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._decide_session()  # the 5th's decision sells it again

    assert broker.cancels[-1] == stop and broker.sales() == []
    broker.confirm_cancel(stop)
    assert [(s, k) for _, s, k in broker.sales()] == [(10, "moo")]
    broker.check()


def test_r4_4_a_stop_given_back_never_sits_beside_a_working_sale(live):  # noqa: F811
    harness, algorithm = live
    broker = algorithm.broker
    algorithm._decide_session()
    broker.confirm_cancel(7)
    algorithm._protection_pass()
    assert broker.stops() == [] and broker.sales() == [(21, 10, "moo")]

    broker.fill(21, 4)  # part sold; the rest still working
    algorithm._protection_pass()

    assert broker.stops() == [] and broker.sales() == [(21, 6, "moo")]
    broker.check()
