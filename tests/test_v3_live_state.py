"""A v3 runtime restarted mid-position reads the same state (ADR 0012, 0044 rule 1; #224).

The pyramiding recipe of ``test_v3_pyramiding`` runs once without a stop, and again with
the runtime saved to JSON and restored into a new runtime between the entry and the add, as
a live deployment would across a restart. Both must decide and read the same.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from sigmarail_lab.v3.account_file import ACCOUNT_FILE, lean_holdings, read_account, write_account
from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from sigmarail_lab.v3.state_store import ReconciliationError, book_from_json, book_to_json
from tests.test_v3_pyramiding import DAYS, _close, _pyramid_doc

POS_READS = ("quantity", "entry_price", "entry_date", "days_held", "highest_price", "lowest_price",
             "entry_setup", "entry_count", "first_entry_price", "last_entry_price",
             "sessions_since_entry", "last_entry_setup")


def _capture():
    return Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "closeunadj"],
        "members": {d.isoformat(): [{"ticker": "SPY", "closeunadj": _close(i)}] for i, d in enumerate(DAYS)},
    })


def _run(doc, *, restart_after=None, fill_before_restart=True, broker_edit=None, saved=None):
    """Run the sessions like LEAN; optionally save and restore the runtime after a session.

    ``restart_after=k`` restarts after session k's decision: with ``fill_before_restart``
    the session's orders fill first, otherwise they fill while the deployment is down.
    ``broker_edit(qty) -> qty`` changes the broker's position during the restart. ``saved`` is a
    folder: the state and the position go through the paper account's file there (#1580).
    """
    rt = StrategyRuntime(doc, {}, _capture(), initial_cash=100_000.0)
    cash, qty, avg, last, next_id = 100_000.0, 0, 0.0, {}, 1
    fills, reads = [], {}
    for i in range(1, len(DAYS)):
        session, through = DAYS[i], DAYS[i - 1]
        close = _close(i - 1)
        context = DecisionContext(
            session=session, data_through=through, strategy=doc, params={}, cash=cash,
            equity=cash + qty * close, bars={"SPY": Bar(through, close, close, close, close, 1e6)},
            positions={"SPY": Position("SPY", qty, avg)} if qty else {},
            open_orders=(), last_orders=dict(last))
        pending = []
        for intent in rt.decide(context):
            order = OrderState(next_id, intent.symbol, intent.quantity, "moo", "pending", session)
            next_id += 1
            last["SPY"] = order
            pending.append(order)
        reads[i] = {f: rt.book.namespaces("SPY", max_positions=1)[("pos", f)] for f in POS_READS}

        def fill_all():
            nonlocal cash, qty, avg
            for order in pending:
                cash -= order.quantity * close
                if order.quantity > 0:
                    avg = (avg * qty + close * order.quantity) / (qty + order.quantity)
                qty += order.quantity
                last["SPY"] = OrderState(order.order_id, "SPY", order.quantity, "moo", "filled", session)
                fills.append((i, order.quantity, close))

        if restart_after == i:
            if fill_before_restart:
                fill_all()
            stored = json.loads(json.dumps(rt.snapshot()))  # what the store keeps, as JSON
            if saved is not None:
                write_account(saved / ACCOUNT_FILE, {
                    "deployment": "d1", "run_package": "sha256:p", "saved_at": "", "last_session": None, "cash": cash,
                    "unsettled": [], "prices": {}, "orders": [], "fills": {}, "state": stored, "protection": None,
                    "corporate_actions": {}, "results_seq": 0, "close_priced": None,
                    "holdings": [{"ticker": "SPY", "lean_id": "SPY R735QTDVITNP", "quantity": qty,
                                  "average_price": avg, "price": close}]})
                account = read_account(saved, deployment="d1", run_package="sha256:p")
                stored, (held,) = account["state"], lean_holdings(account)
                cash, qty, avg = account["cash"], held["q"], held["a"]
            rt = StrategyRuntime(doc, {}, _capture(), initial_cash=100_000.0)
            rt.restore(stored)
            if not fill_before_restart:
                fill_all()  # the order filled while the deployment was down
            # LEAN forgets its orders across a restart: the new process saw none of them, and
            # numbers its own from 1 again.
            last, next_id = {}, 1
            if broker_edit is not None:
                qty = broker_edit(qty)
        else:
            fill_all()
    return rt, fills, reads


def test_a_restart_between_the_entry_and_the_add_reads_and_decides_the_same():
    doc = _pyramid_doc(max_entries=3, max_exposure=0.95)
    straight, straight_fills, straight_reads = _run(doc)
    # Entry fills at session 1, the add at session 3: restart after session 2.
    restarted, restarted_fills, restarted_reads = _run(doc, restart_after=2)

    assert restarted_fills == straight_fills
    assert [i for i, _, _ in straight_fills] == [1, 3, 5]
    assert restarted_reads == straight_reads
    pos = restarted.book.positions["SPY"]
    assert (pos.entry_count, pos.first_entry_price, pos.last_entry_price) == (
        3, straight_fills[0][2], straight_fills[-1][2])
    assert pos.entry_setup == "entry" and pos.last_entry_setup == "add"
    # The first read after the restart (session 3, which decides the add) still counts the
    # entry before the restart and the session since it.
    assert (restarted_reads[3]["entry_count"], restarted_reads[3]["sessions_since_entry"]) == (1, 1)
    assert restarted_reads[3]["days_held"] == 1 and restarted_reads[3]["entry_setup"] == "entry"


def test_an_order_that_filled_while_the_deployment_was_down_is_its_entry():
    doc = _pyramid_doc(max_entries=3, max_exposure=0.95)
    _, straight_fills, straight_reads = _run(doc)
    # Restart right after the add was ordered (session 3), before it fills.
    restarted, fills, reads = _run(doc, restart_after=3, fill_before_restart=False)

    assert fills == straight_fills and reads == straight_reads
    pos = restarted.book.positions["SPY"]
    assert pos.entry_count == 3 and pos.last_entry_setup == "add"


def test_a_position_changed_outside_the_strategy_halts_after_a_restart():
    doc = _pyramid_doc(max_entries=3, max_exposure=0.95)
    with pytest.raises(ReconciliationError, match="SPY: the broker holds .* and no pending order"):
        _run(doc, restart_after=2, broker_edit=lambda qty: qty + 10)


def test_a_paper_account_from_its_file_goes_on_the_same_and_halts_when_its_shares_disagree(tmp_path):
    doc = _pyramid_doc(max_entries=3, max_exposure=0.95)
    straight, straight_fills, straight_reads = _run(doc)
    restarted, fills, reads = _run(doc, restart_after=2, saved=tmp_path)
    assert fills == straight_fills and reads == straight_reads
    assert restarted.book.positions["SPY"].entry_count == 3
    with pytest.raises(ReconciliationError, match="SPY: the broker holds .* and no pending order"):
        _run(doc, restart_after=2, saved=tmp_path, broker_edit=lambda qty: qty + 10)


def test_stored_state_of_another_strategy_is_refused():
    doc = _pyramid_doc(max_entries=3, max_exposure=0.95)
    rt = StrategyRuntime(doc, {}, _capture(), initial_cash=100_000.0)
    other = StrategyRuntime(_pyramid_doc(max_entries=2, max_exposure=0.95), {}, _capture(), initial_cash=100_000.0)
    with pytest.raises(ReconciliationError, match="another strategy"):
        other.restore(rt.snapshot())


def test_the_book_round_trips_through_json():
    rt, _, _ = _run(_pyramid_doc(max_entries=3, max_exposure=0.95))
    rt.book.set_stop("SPY", 90.0)
    rt.book.cooldown("XYZ", 5)
    again = book_from_json(json.loads(json.dumps(book_to_json(rt.book))))
    assert again == rt.book


# --- the LEAN adapter in live mode --------------------------------------------------------

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from tests.test_v3_lean_harness_unpriced import _algorithm, harness  # noqa: E402,F401


def test_live_mode_passes_the_brokers_open_orders_and_saves_the_state_after_a_decision(harness):  # noqa: F811
    bars = {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars)
    algorithm.LiveMode = True
    # An order still open at the broker that this (restarted) process never placed.
    open_order = SimpleNamespace(Id=41, Symbol=SimpleNamespace(Value="AAA"), Quantity=5,
                                 Time=datetime(2025, 6, 2, 9, 0))
    algorithm.Transactions = SimpleNamespace(GetOpenOrders=lambda: [open_order])
    saved = {}
    algorithm.ObjectStore = SimpleNamespace(Save=lambda key, text: saved.__setitem__(key, text))
    algorithm._state_key = "sigmarail/v3-state/dep-1.json"
    algorithm._runtime = SimpleNamespace(records=[], snapshot=lambda fills=(), splits=None: {"kind": "sigmarail.v3_runtime_state", "book": {}})

    algorithm._decide_session()

    (context,) = algorithm.contexts
    assert [(o.order_id, o.symbol, o.quantity, o.status) for o in context.open_orders] == [(41, "AAA", 5, "pending")]
    assert json.loads(saved["sigmarail/v3-state/dep-1.json"])["kind"] == "sigmarail.v3_runtime_state"


def test_live_mode_never_takes_a_protective_stop_for_the_entry_order(harness):  # noqa: F811
    """#245 review: after an attach_stop entry fills, its live stop must not replace the entry."""
    bars = {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars)
    algorithm.LiveMode = True

    def record(order_id, quantity, order_type, status, tag):
        return {"order_id": order_id, "symbol": "AAA", "quantity": quantity, "order_type": order_type,
                "status": status, "submitted_for": "2025-06-02", "events": [], "tag": tag}

    algorithm._orders = {
        7: record(7, 10, "moo", "filled", "p_entry"),
        8: record(8, -10, harness.PROTECTIVE_STOP, "pending", "v3:attach_stop:7"),
    }
    broker = [
        # The stop this process placed, still resting at the broker.
        SimpleNamespace(Id=8, Symbol=SimpleNamespace(Value="AAA"), Quantity=-10, Tag="v3:attach_stop:7",
                        Time=datetime(2025, 6, 2, 9, 0)),
        # A stop a previous process placed for an earlier entry.
        SimpleNamespace(Id=3, Symbol=SimpleNamespace(Value="AAA"), Quantity=-10, Tag="v3:attach_stop:2",
                        Time=datetime(2025, 6, 1, 9, 0)),
        # A real order this process doesn't know: the only one the runtime should be told of.
        SimpleNamespace(Id=5, Symbol=SimpleNamespace(Value="SATS"), Quantity=4, Tag="p_entry",
                        Time=datetime(2025, 6, 2, 9, 0)),
    ]
    algorithm.Transactions = SimpleNamespace(GetOpenOrders=lambda: broker)

    algorithm._decide_session()

    (context,) = algorithm.contexts
    assert context.last_orders["AAA"].order_id == 7 and context.last_orders["AAA"].status == "filled"
    assert [(o.order_id, o.symbol) for o in context.open_orders] == [(5, "SATS")]
    assert not context.has_pending_order("AAA")


SET_STOP = {"id": "r_stop", "label": "Stop 10% under the entry",
            "when": {"type": "all", "items": [
                {"type": "ref", "ns": "pos", "field": "is_open"},
                {"type": "not", "item": {"type": "is_known", "arg": {"type": "ref", "ns": "pos", "field": "stop"}}}]},
            "then": [{"type": "set_stop", "price": {"type": "mul", "left": {"type": "ref", "ns": "pos", "field": "entry_price"},
                                                     "right": {"type": "lit", "value": 0.9}}}]}


def test_a_stop_that_sold_the_position_while_down_is_not_a_mismatch():
    """#245 review round 3: the resting protective stop fills overnight; the restart closes the position."""
    doc = _pyramid_doc(max_entries=1, max_exposure=0.95, risk=[SET_STOP])
    rt, fills, _ = _run(doc, restart_after=2, broker_edit=lambda qty: 0)
    # The entry filled at session 1; Risk set its stop at session 2; the stop sold it during the restart.
    assert fills[0][0] == 1 and fills[0][1] > 0
    assert rt.book.symbols["SPY"].exit_count == 1


def test_with_a_stop_an_unexplained_increase_still_halts():
    doc = _pyramid_doc(max_entries=1, max_exposure=0.95, risk=[SET_STOP])
    with pytest.raises(ReconciliationError, match="SPY: the broker holds"):
        _run(doc, restart_after=2, broker_edit=lambda qty: qty + 10)


# --- #804: fills between decisions survive a restart (ADR 0012, ADR 0091 rule 3) ------------

from sigmarail_lab.v3.decision import Fill  # noqa: E402
from tests.test_v3_runtime_facts import D, Run  # noqa: E402


def _restarted(run, fills_since_decision=()):
    stored = json.loads(json.dumps(run.rt.snapshot(fills_since_decision)))  # what the store keeps
    again = Run([D[2], D[3], D[4], D[5]])
    again.rt.restore(stored)
    return again


def test_a_restart_between_a_fill_and_the_next_decision_keeps_the_trades_result():
    straight = Run([D[2], D[3], D[4], D[5]])
    straight.decide(D[3], D[2])
    straight.decide(D[4], D[3], closes={"SPY": 99.0}, fills=[("SPY", 20, 100.0, 1.0), ("SPY", -20, 103.0, 1.0)])

    run = Run([D[2], D[3], D[4], D[5]])
    run.decide(D[3], D[2])
    # The buy and the sale fill, then the deployment restarts before its next decision.
    reported = (Fill(1, "SPY", 20, 100.0, 1.0, D[3]), Fill(2, "SPY", -20, 103.0, 1.0, D[3]))
    run = _restarted(run, reported)
    # The new process reports no fills of its own: the stored ones are the trade.
    run.decide(D[4], D[3], closes={"SPY": 99.0})

    assert run.rt.records[-1]["closed_trades"] == straight.rt.records[-1]["closed_trades"] == [
        {"symbol": "SPY", "session": "2024-12-03", "pnl": 58.0, "return": 0.029}]
    assert run.read("acct", "loss_streak") == 0
    assert run.rt.snapshot()["fills"] == []  # counted once, then cleared


def test_the_fills_of_a_skipped_decision_survive_a_restart():
    run = Run([D[2], D[3], D[4], D[5]])
    run.decide(D[3], D[2])
    # A second decision on the same data date is skipped; it holds the fills it was given.
    run.decide(D[3], D[2], fills=[("SPY", 20, 100.0, 1.0)])
    later = Fill(5, "SPY", -20, 97.0, 1.0, D[3])
    stored = run.rt.snapshot((later,))
    assert [f["quantity"] for f in stored["fills"]] == [20, -20]
    run = _restarted(run, (later,))
    run.decide(D[4], D[3], closes={"SPY": 97.0})
    assert run.rt.records[-1]["closed_trades"] == [
        {"symbol": "SPY", "session": "2024-12-03", "pnl": -62.0, "return": -0.031}]
    assert run.read("acct", "loss_streak") == 1


def test_a_state_stored_before_fills_were_persisted_restores_with_none():
    run = Run([D[2], D[3], D[4], D[5]])
    run.decide(D[3], D[2])
    stored = run.rt.snapshot()
    del stored["fills"]
    again = Run([D[2], D[3], D[4], D[5]])
    again.rt.restore(stored)
    assert again.rt.snapshot()["fills"] == []


def test_splits_since_the_decision_survive_a_restart():
    """#896 review of 147a48cd, 7: a split LEAN applied since the last decision is in the state,
    with its place among the fills, until the next decision applies it."""
    run = Run([D[2], D[3], D[4], D[5]])
    run.decide(D[3], D[2])
    point = {"fills_before": 1, "ratio": 2.0, "session": "2024-12-04"}
    stored = json.loads(json.dumps(run.rt.snapshot((), splits={"SPY": [point]})))
    assert stored["splits"] == {"SPY": [point]}
    again = Run([D[2], D[3], D[4], D[5]])
    again.rt.restore(stored)
    assert again.rt._held_splits == {"SPY": [point]}
    assert "splits" not in run.rt.snapshot()  # none since the decision: no key, as before


def test_live_mode_saves_the_state_after_each_fill(harness):  # noqa: F811
    bars = {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars)
    algorithm.LiveMode = True
    saved = []
    algorithm.ObjectStore = SimpleNamespace(Save=lambda key, text: saved.append((key, json.loads(text))))
    algorithm._state_key = "sigmarail/v3-state/dep-1.json"
    algorithm._runtime = SimpleNamespace(
        records=[], snapshot=lambda fills=(), splits=None: {"fills": [(f.symbol, f.quantity, f.price) for f in fills]})
    algorithm._fills_since_decision = []
    algorithm._count_record_bytes = lambda *items: None
    algorithm.Transactions = SimpleNamespace(GetOpenOrders=list)  # live events reconcile the stops (#896)
    algorithm._orders = {7: {"order_id": 7, "symbol": "AAA", "quantity": 10, "order_type": "market",
                             "status": "submitted", "submitted_for": "2025-06-03", "tag": "p_entry",
                             "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": []}}

    def event(status, quantity):
        return SimpleNamespace(OrderId=7, Symbol="sym-AAA", Status=status, FillQuantity=quantity,
                               FillPrice=50.5 if quantity else 0.0, Message="",
                               OrderFee=SimpleNamespace(Value=SimpleNamespace(Amount=1.0 if quantity else 0.0)))

    algorithm.OnOrderEvent(event(harness.OrderStatus.Submitted, 0))
    assert saved == []  # no fill, nothing new to keep
    algorithm.OnOrderEvent(event(harness.OrderStatus.Filled, 10))
    assert saved == [("sigmarail/v3-state/dep-1.json", {"fills": [["AAA", 10, 50.5]]})]
