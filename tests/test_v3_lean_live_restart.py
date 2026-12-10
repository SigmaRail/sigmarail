"""Live restarts and held closing sales (#896 review of ADR 0028 rule 6 and ADR 0099).

A restart must never send a closing sale while its stop still rests (finding 1), never lose a
held sale's outcome (2), never leave a position without its stop when a sale is refused (3),
never send a session's orders twice (4), and never leave a position unsold and unprotected
because the process stopped while a sale waited (5). ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import json
import types
from datetime import date, datetime

import pytest

from sigmarail_lab.v3.decision import Bar, OrderIntent
from tests.test_v3_lean_harness_unpriced import PREVIOUS, _algorithm, harness  # noqa: F401
from tests.test_v3_lean_live_closing_sale import EXIT, _event, _ticket, live  # noqa: F401

RESTING = types.SimpleNamespace(Id=31, Symbol=types.SimpleNamespace(Value="AAA"), Quantity=-10, StopPrice=45.0,
                                Tag="v3:attach_stop:3")


class _Store(dict):
    def ContainsKey(self, key):
        return key in self

    def Read(self, key):
        return self[key]

    def Save(self, key, value):
        self[key] = value


def _restarted(harness, *, decide=None, tickets=None, broker_open=(), store=None, at=(9, 0), day=4, stop=45.0):
    """A new process: no orders, no protective stops, the state's position with its stop."""
    bars = {"AAA": Bar(PREVIOUS, 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars, decide=decide or (lambda context: [EXIT]),
                           tickets=tickets if tickets is not None else [_ticket(21), _ticket(22)])
    algorithm.LiveMode = True
    algorithm.Time = datetime(2025, 6, day, *at)
    algorithm._runtime = types.SimpleNamespace(
        book=types.SimpleNamespace(positions={"AAA": types.SimpleNamespace(stop=stop)}, orders={}), records=[])
    algorithm.canceled = []
    algorithm.Transactions = types.SimpleNamespace(
        CancelOrder=lambda order_id, tag: algorithm.canceled.append(order_id),
        GetOpenOrders=lambda: list(broker_open), GetOrderById=lambda order_id: None)
    algorithm.stops = []
    algorithm.StopMarketOrder = lambda symbol, quantity, stop, asynchronous, tag: (
        algorithm.stops.append((symbol, quantity, stop)) or _ticket(30))
    algorithm._count_record_bytes = lambda *items: None
    algorithm.ObjectStore = store if store is not None else _Store()
    algorithm._held_key = "sigmarail/v3-held/d1.json"
    return algorithm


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
    algorithm = _restarted(harness, broker_open=[RESTING])

    algorithm._decide_session()

    assert algorithm._decisions[0]["order_ids"] == []  # not sent while the stop rests
    assert algorithm.canceled == [31]
    assert algorithm._decisions[0]["held_for_cancel"][0]["stop_order_id"] == 31


def test_2_a_held_sales_outcome_and_its_order_are_written(live, tmp_path):  # noqa: F811
    harness, algorithm = live
    _paper(algorithm, tmp_path)
    algorithm._decide_session()

    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))

    (line,) = [line for line in _index(tmp_path) if line["kind"] == "held_sale"]
    assert (line["session"], line["outcome"], line["order_id"], line["stop_order_id"]) == ("2025-06-04", "sent", 21, 7)
    assert line["order"]["quantity"] == -10 and line["order"]["order_type"] == "moo"


def test_3_a_sale_refused_at_submission_gives_the_stop_back_at_once(live):  # noqa: F811
    harness, algorithm = live
    algorithm.MarketOnOpenOrder = lambda symbol, quantity, asynchronous, tag: types.SimpleNamespace(
        OrderId=21, Status=harness.OrderStatus.Invalid)
    algorithm._decide_session()

    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))

    assert algorithm.stops == [("sym-AAA", -10, 45.0)] and algorithm._protective == {"AAA": 30}
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "sale_refused"


def test_4_a_restart_after_the_first_order_never_sends_the_sessions_orders_again(harness, tmp_path):  # noqa: F811
    buy = OrderIntent("AAA", 5, "moo", "v3:add")
    first = _paper(_restarted(harness, decide=lambda context: [buy]), tmp_path)
    first._protection_restored = True

    def crash(intent, session):
        raise RuntimeError("the process stopped")

    first._submit = crash
    with pytest.raises(RuntimeError):
        first._decide_session()

    second = _paper(_restarted(harness, decide=lambda context: [buy]), tmp_path)
    second._protection_restored = True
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


def test_5_a_sale_waiting_when_the_process_stopped_is_sent_after_the_restart(live):  # noqa: F811
    harness, algorithm = live
    store = _Store()
    algorithm.ObjectStore, algorithm._held_key = store, "sigmarail/v3-held/d1.json"
    algorithm._decide_session()  # the sale waits on stop 7's cancel; then the process stops
    assert json.loads(store["sigmarail/v3-held/d1.json"])["held"][0]["symbol"] == "AAA"

    # The cancel confirmed while no process ran: no stop rests, the shares are still held.
    restarted = _restarted(harness, store=store, at=(9, 10))
    restarted._recover_live()

    assert [(o["symbol"], o["quantity"]) for o in restarted._orders.values() if o["order_type"] == "moo"] == [
        ("AAA", -10)]
    assert restarted.stops == []
    assert restarted._closed_by_sale["AAA"]["stop"] == 45.0  # given back if the sale ends unsold


def test_5_after_the_deadline_the_restart_gives_the_position_its_stop_back(live):  # noqa: F811
    harness, algorithm = live
    store = _Store()
    algorithm.ObjectStore, algorithm._held_key = store, "sigmarail/v3-held/d1.json"
    algorithm._decide_session()

    restarted = _restarted(harness, store=store, at=(9, 40))
    restarted._recover_live()

    assert not [o for o in restarted._orders.values() if o["order_type"] == "moo"]  # too late to sell
    assert restarted.stops == [("sym-AAA", -10, 45.0)] and restarted._protective == {"AAA": 30}


def test_5_a_stop_whose_cancel_never_confirmed_is_cancelled_again_and_the_sale_waits(live):  # noqa: F811
    harness, algorithm = live
    store = _Store()
    algorithm.ObjectStore, algorithm._held_key = store, "sigmarail/v3-held/d1.json"
    algorithm._decide_session()

    restarted = _restarted(harness, store=store, broker_open=[RESTING], at=(9, 5))
    restarted._recover_live()
    assert restarted.canceled == [31] and restarted._orders.get(21) is None

    restarted.OnOrderEvent(_event(harness, 31, harness.OrderStatus.Canceled))
    assert restarted._orders[21]["quantity"] == -10


# --- non-blocking findings -------------------------------------------------------------------


def test_6_a_decision_after_the_deadline_keeps_the_stop_and_sends_nothing(live):  # noqa: F811
    harness, algorithm = live
    algorithm.Time = datetime(2025, 6, 4, 9, 30)

    algorithm._decide_session()

    assert algorithm.canceled == [] and algorithm._protective == {"AAA": 7}
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "after_deadline"


def test_7_two_closing_sales_of_one_ticker_sell_no_more_than_is_held(live):  # noqa: F811
    harness, algorithm = live
    algorithm._decide = lambda context: [OrderIntent("AAA", -6, "moo", "v3:a"), OrderIntent("AAA", -6, "moo", "v3:b")]
    algorithm._decide_session()

    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))

    assert [algorithm._orders[i]["quantity"] for i in algorithm._decisions[0]["order_ids"]] == [-6, -4]


def test_8_a_skipped_paper_session_says_it_is_not_tried_again_today(harness, tmp_path):  # noqa: F811
    algorithm = _paper(_restarted(harness), tmp_path)
    algorithm._protection_restored = True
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
    algorithm._protection_restored = True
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


def _held_then_down(live):
    """A sale held on 2025-06-04 at 09:00, saved; then the process stops."""
    harness, algorithm = live
    store = _Store()
    algorithm.ObjectStore, algorithm._held_key = store, "sigmarail/v3-held/d1.json"
    algorithm.Transactions.GetOrderById = lambda order_id: types.SimpleNamespace(BrokerId=[f"b-{order_id}"])
    algorithm._decide_session()
    return harness, algorithm, store


def test_r2_1_a_held_sale_from_an_earlier_session_is_never_sent_after_a_restart(live):  # noqa: F811
    harness, _, store = _held_then_down(live)

    # Restarted the next day before 09:25; the stop is gone, the shares are still held.
    restarted = _restarted(harness, store=store, at=(9, 10), day=5)
    restarted._recover_live()

    assert not [o for o in restarted._orders.values() if o["order_type"] == "moo"]  # yesterday's sale expired
    assert restarted.stops == [("sym-AAA", -10, 45.0)] and restarted._protective == {"AAA": 30}
    assert json.loads(store["sigmarail/v3-held/d1.json"])["held"] == []


def test_r2_1_a_resting_stop_of_an_earlier_sessions_held_sale_stays(live):  # noqa: F811
    harness, _, store = _held_then_down(live)

    restarted = _restarted(harness, store=store, broker_open=[RESTING], at=(9, 10), day=5)
    restarted._recover_live()

    assert restarted.canceled == [] and restarted._protective == {"AAA": 31}  # it guards the position


def test_r2_2_a_late_cancel_is_matched_by_broker_id(live):  # noqa: F811
    harness, algorithm, store = _held_then_down(live)
    algorithm._expire_held_sales()  # 09:25: stop 7's cancel never confirmed; it's a late cancel

    same = types.SimpleNamespace(**{**vars(RESTING), "BrokerId": ["b-7"]})  # stop 7, re-numbered by LEAN
    again = _restarted(harness, store=_Store(store), broker_open=[same], at=(9, 40))
    again._recover_live()
    assert again._late_cancels == {31}


def test_r2_3_a_stale_sales_stop_is_not_placed_on_a_position_bought_again(live):  # noqa: F811
    harness, algorithm, store = _held_then_down(live)
    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))  # the sale goes out
    assert "AAA" in json.loads(store["sigmarail/v3-held/d1.json"])["closed_by_sale"]

    # Two days later the position was bought again, with no stop of its own.
    restarted = _restarted(harness, store=store, day=6, stop=None)
    restarted._runtime.book.positions["AAA"].entry_date = date(2025, 6, 5)
    restarted._recover_live()

    assert restarted.stops == []


def test_r2_4_the_held_sale_is_saved_before_the_stops_cancel_is_requested(live):  # noqa: F811
    harness, algorithm = live
    store = _Store()
    algorithm.ObjectStore, algorithm._held_key = store, "sigmarail/v3-held/d1.json"
    saved_at_cancel = []
    algorithm.Transactions.CancelOrder = lambda order_id, tag: saved_at_cancel.append(
        json.loads(store.get("sigmarail/v3-held/d1.json", '{"held": []}'))["held"])

    algorithm._decide_session()

    assert [h["symbol"] for h in saved_at_cancel[0]] == ["AAA"]


# --- third round (#896) ------------------------------------------------------------------------

HELD_KEY = "sigmarail/v3-held/d1.json"


def test_r3_1_an_order_event_before_the_recovery_never_wipes_what_was_saved(live):  # noqa: F811
    harness, algorithm, store = _held_then_down(live)
    algorithm._expire_held_sales()  # stop 7's cancel is late

    same = types.SimpleNamespace(**{**vars(RESTING), "BrokerId": ["b-7"]})
    restarted = _restarted(harness, store=store, broker_open=[same], at=(9, 40))
    # An event before the minute's recovery has run.
    restarted.OnOrderEvent(_event(harness, 99, harness.OrderStatus.Submitted, symbol=types.SimpleNamespace(Value="BBB")))

    assert restarted._protection_restored  # the event ran the recovery (round 4, finding 5)
    assert restarted._late_cancels == {31}
    assert [info["symbol"] for info in json.loads(store[HELD_KEY])["late"]] == ["AAA"]


def test_r3_2_a_late_cancel_replaced_since_the_last_save_is_matched_by_its_ticker(live):  # noqa: F811
    harness, algorithm, store = _held_then_down(live)
    algorithm._expire_held_sales()

    replaced = types.SimpleNamespace(**{**vars(RESTING), "BrokerId": ["b-7-replaced"]})  # a new broker id
    restarted = _restarted(harness, store=store, broker_open=[replaced], at=(9, 40))
    restarted._recover_live()
    restarted.OnOrderEvent(_event(harness, 31, harness.OrderStatus.Canceled))  # the late cancel confirms

    assert restarted.stops == [("sym-AAA", -10, 45.0)] and restarted._protective == {"AAA": 30}


def test_r3_3_a_late_cancel_keeps_the_day_it_went_late(live):  # noqa: F811
    _, algorithm, store = _held_then_down(live)
    algorithm._expire_held_sales()
    algorithm.Time = datetime(2025, 6, 5, 9, 0)

    algorithm._save_held()

    assert [info["session"] for info in json.loads(store[HELD_KEY])["late"]] == ["2025-06-04"]


def test_r3_4_an_earlier_days_sale_that_expired_unsold_gives_the_position_its_stop_back(live):  # noqa: F811
    harness, algorithm, store = _held_then_down(live)
    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))  # the sale goes out on the 4th

    # It expired unsold while no process ran: the next day the same position is held, no stop rests.
    restarted = _restarted(harness, store=store, day=5, stop=None)
    restarted._runtime.book.positions["AAA"].entry_date = date(2025, 6, 2)
    restarted._recover_live()

    assert restarted.stops == [("sym-AAA", -10, 45.0)]


def test_r3_5_the_next_days_sale_on_a_late_stop_is_sent_when_its_cancel_confirms(live):  # noqa: F811
    harness, algorithm = live
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm._decide_session()
    algorithm._expire_held_sales()  # stop 7's cancel is late; the stop keeps the position
    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._decide_session()  # the next day's exit waits on the same stop
    assert algorithm.canceled == [7, 7]  # asked for again

    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))

    assert [(o["quantity"], o["order_type"]) for o in algorithm._orders.values() if o["order_type"] == "moo"] == [
        (-10, "moo")]
    assert algorithm.stops == []


# --- fourth round (#896) -----------------------------------------------------------------------


def _todays_sale_and_an_earlier_closed_stop(live):
    """Saved on 2025-06-05 at 09:00: today's sale of AAA waits on its stop's cancel, and an
    earlier day's closing sale of AAA (the 4th) left its stop to give back."""
    harness, algorithm = live
    store = _Store()
    algorithm.ObjectStore, algorithm._held_key = store, HELD_KEY
    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._decide_session()
    saved = json.loads(store[HELD_KEY])
    saved["closed_by_sale"] = {"AAA": {"symbol": "AAA", "stop": 45.0, "setup": None, "entry_order_id": None,
                                       "session": "2025-06-04"}}
    saved["late"] = [{"symbol": "BBB", "stop": 9.0, "setup": None, "entry_order_id": None,
                      "session": "2025-06-05", "broker_ids": ["b-bbb"]}]
    store[HELD_KEY] = json.dumps(saved)
    return harness, store


@pytest.mark.parametrize("stop_rests", [False, True])
def test_r4_1_a_restart_never_places_an_earlier_days_stop_beside_todays_sale(live, stop_rests):  # noqa: F811
    harness, store = _todays_sale_and_an_earlier_closed_stop(live)

    restarted = _restarted(harness, store=store, broker_open=[RESTING] if stop_rests else [], at=(9, 10), day=5)
    restarted._runtime.book.positions["AAA"].entry_date = date(2025, 6, 2)
    restarted._recover_live()

    sales = [o["quantity"] for o in restarted._orders.values() if o["order_type"] == "moo"]
    if stop_rests:
        assert restarted.canceled == [31] and sales == []  # parked on the stop's cancel
    else:
        assert sales == [-10]  # the stop is gone: today's sale is sent
    assert restarted.stops == []  # no stop beside the sale


def test_r4_1_a_stop_is_never_placed_while_a_sale_of_the_ticker_is_working(live):  # noqa: F811
    _, algorithm = live
    selling = types.SimpleNamespace(Id=40, Symbol=types.SimpleNamespace(Value="AAA"), Quantity=-10, Tag="v3:exit")
    algorithm.Transactions.GetOpenOrders = lambda: [selling]
    del algorithm._protective["AAA"]

    algorithm._replace_stop({"symbol": "AAA", "stop": 45.0})

    assert algorithm.stops == [] and algorithm._closed_by_sale["AAA"]["stop"] == 45.0  # given back if unsold


def test_r4_2_nothing_is_saved_until_the_recovery_has_settled_everything(live):  # noqa: F811
    harness, store = _todays_sale_and_an_earlier_closed_stop(live)
    restarted = _restarted(harness, store=store, broker_open=[RESTING], at=(9, 10), day=5)
    at_cancel = []
    restarted.Transactions.CancelOrder = lambda order_id, tag: at_cancel.append(json.loads(store[HELD_KEY]))

    restarted._recover_live()

    (saved,) = at_cancel  # the last process's file, whole, while the recovery is under way
    assert [info["symbol"] for info in saved["late"]] == ["BBB"] and "AAA" in saved["closed_by_sale"]
    assert [h["symbol"] for h in json.loads(store[HELD_KEY])["held"]] == ["AAA"]  # the final save


def test_r4_3_a_later_sessions_closing_sale_restamps_the_stop_it_waits_on(live):  # noqa: F811
    harness, algorithm = live
    store = _Store()
    algorithm.ObjectStore, algorithm._held_key = store, HELD_KEY
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm._decide_session()
    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))  # the 4th's sale goes out
    assert json.loads(store[HELD_KEY])["closed_by_sale"]["AAA"]["session"] == "2025-06-04"

    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._decide_session()  # it didn't sell; the 5th's decision sells it again

    assert json.loads(store[HELD_KEY])["closed_by_sale"]["AAA"]["session"] == "2025-06-05"


def test_r4_4_the_ticker_fallback_never_takes_the_stop_todays_sale_waits_on(live):  # noqa: F811
    harness, store = _todays_sale_and_an_earlier_closed_stop(live)
    saved = json.loads(store[HELD_KEY])
    saved["late"] = [{"symbol": "AAA", "stop": 45.0, "setup": None, "entry_order_id": None,
                      "session": "2025-06-04", "broker_ids": ["b-old"]}]
    store[HELD_KEY] = json.dumps(saved)

    restarted = _restarted(harness, store=store, broker_open=[RESTING], at=(9, 10), day=5)
    restarted._recover_live()

    assert getattr(restarted, "_late_cancels", set()) == set() and 31 in restarted._held_sales


def test_r4_4_a_late_cancel_matched_to_a_rebought_positions_stop_only_protects_it(live):  # noqa: F811
    """Sold, then bought again with a stop of its own: the fallback marks that stop late, which
    is benign. If the broker ever cancels it, the position gets a stop back."""
    harness, algorithm, store = _held_then_down(live)
    algorithm._expire_held_sales()

    rebought = types.SimpleNamespace(**{**vars(RESTING), "BrokerId": ["b-rebought"], "Tag": "v3:attach_stop:9"})
    restarted = _restarted(harness, store=store, broker_open=[rebought], at=(9, 40), day=6)
    restarted._recover_live()
    assert restarted._late_cancels == {31} and restarted.stops == []

    restarted.Transactions.GetOpenOrders = list
    restarted.OnOrderEvent(_event(harness, 31, harness.OrderStatus.Canceled))
    assert restarted.stops == [("sym-AAA", -10, 45.0)]
