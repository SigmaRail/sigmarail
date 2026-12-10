"""Live stop protection, one state per ticker (#896 redesign; ADR 0028 rule 6 as amended).

The holistic review's violations each get a test here, then the threading of LEAN live, then a
property test: random sequences of decisions, fills, rejections, the broker's own cancels, lost
and late confirmations, the 09:25 deadline and restarts, with both invariants checked against
the fake broker after every step (``tests.v3_fake_broker``). ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import random
import threading
from datetime import datetime, timedelta

import pytest

from sigmarail_lab.v3.decision import OrderIntent
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_live_restart import _restarted, _stop_id, _Store

BUY = OrderIntent("AAA", 5, "moo", "v3:add", attach_stop=44.0)


# --- the holistic review's violations ----------------------------------------------------------


def test_v1_a_stop_the_broker_refuses_is_placed_again_at_the_next_minute(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.refuse.add("stop")
    broker.broker_cancel(31)  # the broker drops the stop; its replacement is refused
    assert broker.stops() == [] and any("refused" in alert for alert in algorithm.alerts)

    algorithm._protection_pass()  # within the minute: not tried in a loop
    assert broker.stops() == []

    broker.refuse.clear()
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_v1_a_stop_rejected_after_it_was_accepted_is_placed_again(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker

    broker.reject(31)
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_v2_a_trim_is_not_sent_while_the_full_stop_rests_and_a_refused_shrink_is_asked_again(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: [OrderIntent("AAA", -4, "moo", "v3:trim")])
    broker = algorithm.broker
    algorithm._decide_session()
    assert broker.updates[-1] == (31, -6, 45.0) and broker.sales() == []

    broker.fail_update(31)  # LEAN's copy already shows 6; the broker still has 10
    algorithm._protection_pass()
    assert broker.sales() == []  # still not sent: the stop is counted at 10
    broker.check()

    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()  # asked again
    assert broker.updates[-1] == (31, -6, 45.0)
    broker.confirm_update(31)

    assert broker.sales() == [(broker.next_id, 4, "moo")] and broker.stops() == [(31, 6, 45.0)]
    broker.check()


def test_v3_a_sale_that_partly_fills_and_then_ends_leaves_the_rest_protected(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    algorithm._decide_session()
    broker.confirm_cancel(31)
    ((sale, _, _),) = broker.sales()

    broker.fill(sale, 4)
    assert broker.stops() == []  # the rest is still selling
    broker.broker_cancel(sale)  # and then ends unsold

    assert [(s, p) for _, s, p in broker.stops()] == [(6, 45.0)]
    broker.check()


def test_v4_a_restart_after_the_deadline_keeps_the_resting_stop_and_replaces_it_if_cancelled(harness):  # noqa: F811
    store = _Store()
    first = _restarted(harness, store=store)
    first._decide_session()
    broker = first.broker
    broker.down()

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 30))
    restarted._protection_pass()
    stop = _stop_id(broker)
    assert broker.sales() == [] and broker.stops() == [(stop, 10, 45.0)]

    broker.confirm_cancel(stop)  # the old process's cancel confirms after all
    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)] and broker.sales() == []
    broker.check()


def test_v7_shares_the_book_doesnt_know_keep_their_resting_stop(harness):  # noqa: F811
    algorithm = _restarted(harness)
    algorithm._runtime.book.positions.clear()  # no runtime position, the broker holds 10

    algorithm._protection_pass()

    assert algorithm.broker.cancels == [] and algorithm.broker.stops() == [(31, 10, 45.0)]


def test_a_buy_that_fills_gets_its_attached_stop(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: [BUY], held=0)
    broker = algorithm.broker
    broker.orders.clear()
    broker.local.clear()
    algorithm._decide_session()
    ((buy, held),) = [(o.order_id, o.quantity) for o in broker.orders.values() if o.quantity > 0]

    broker.fill(buy)

    assert [(s, p) for _, s, p in broker.stops()] == [(5, 44.0)]
    broker.check()


def test_more_bought_while_a_stop_rests_resizes_it(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: [BUY])
    broker = algorithm.broker
    algorithm._decide_session()
    (buy,) = [o.order_id for o in broker.orders.values() if o.quantity > 0]

    broker.fill(buy)
    assert broker.updates[-1] == (31, -15, 44.0)
    broker.check()
    broker.confirm_update(31)

    assert broker.stops() == [(31, 15, 44.0)]
    broker.check()


# --- threading (LEAN live: the broker's thread and the real-time thread) ------------------------


def test_an_event_while_a_pass_holds_the_lock_is_queued_and_drained_by_the_holder(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    protection = algorithm._live_protection()
    entered, release, done = threading.Event(), threading.Event(), threading.Event()

    def slow_pass():
        entered.set()
        release.wait(5)

    holder = threading.Thread(target=lambda: protection.run(slow_pass))
    holder.start()
    entered.wait(5)

    def broker_thread():
        broker.broker_cancel(31)  # OnOrderEvent on another thread: must not wait for the lock
        done.set()

    threading.Thread(target=broker_thread).start()
    assert done.wait(5), "the order event waited for the lock"
    assert broker.stops() == []  # queued, not handled yet

    release.set()
    holder.join(5)

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]  # the holder drained it
    broker.check()


def test_an_event_raised_inside_a_pass_on_the_same_thread_is_handled_after_it(harness):  # noqa: F811
    """A refusal at submission raises OnOrderEvent on the submitting thread, inside the pass."""
    algorithm = _restarted(harness)
    broker = algorithm.broker
    protection = algorithm._live_protection()

    def pass_with_an_event():
        broker.broker_cancel(31)
        assert broker.stops() == []  # not reconciled re-entrantly

    protection.run(pass_with_an_event)

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]


# --- the property test -------------------------------------------------------------------------


class World:
    """One account, processes that come and go, and a clock."""

    def __init__(self, harness, rng):  # noqa: F811
        self.harness, self.rng, self.store = harness, rng, _Store()
        self.day, self.time = 4, (9, 0)
        self.intents = []
        self.algorithm = _restarted(harness, store=self.store, decide=self._decide,
                                    held=rng.choice([0, 10]))
        self.broker = self.algorithm.broker
        if self.broker.positions["AAA"] == 0:
            self.broker.orders.clear()
            self.broker.local.clear()
        self.refusing = False
        self.fresh = False  # a process started since the last pass: its first minute settles it
        self.log = []

    def _decide(self, context):
        return list(self.intents)

    def _now(self):
        return datetime(2025, 6, self.day, *self.time)

    def step(self):
        rng, broker, algorithm = self.rng, self.broker, self.algorithm
        actions = ["minute", "minute", "decide", "confirm", "confirm", "fill", "fill", "reject", "drop",
                   "lose", "fail_update", "restart", "next_day", "refuse"]
        action = rng.choice(actions)
        self.log.append(action)
        if algorithm is None and action not in ("restart", "confirm", "fill", "drop", "lose", "next_day"):
            action = "restart"
        if action == "minute":
            hour, minute = self.time
            minute += rng.choice([1, 3, 10, 25])
            self.time = (hour + minute // 60, minute % 60)
            algorithm.Time = self._now()
            algorithm._protection_pass()
            self.fresh = False
            if not broker.refuse:
                self.refusing = False
        elif action == "decide":
            held = broker.positions.get("AAA", 0)
            choices = [[], [BUY]]
            if held:
                choices += [[OrderIntent("AAA", -held, "moo", "v3:exit")],
                            [OrderIntent("AAA", -rng.randint(1, held), "moo", "v3:trim")],
                            [OrderIntent("AAA", -held, "moo", "v3:a"), OrderIntent("AAA", -held, "moo", "v3:b")]]
            self.intents = rng.choice(choices)
            algorithm.Time = self._now()
            algorithm._decide_session()
            self.fresh = False
        elif action == "confirm":
            pending = sorted(broker.pending_cancel) + sorted(broker.pending_update)
            if pending:
                order_id = rng.choice(pending)
                if order_id in broker.pending_cancel:
                    broker.confirm_cancel(order_id)
                else:
                    broker.confirm_update(order_id)
        elif action == "fill":
            orders = sorted(broker.orders)
            if orders:
                order_id = rng.choice(orders)
                size = abs(broker.orders[order_id].quantity)
                if size:
                    broker.fill(order_id, rng.randint(1, size))
        elif action == "reject":
            orders = sorted(broker.orders)
            if orders:
                broker.reject(rng.choice(orders))
        elif action == "drop":
            orders = sorted(broker.orders)
            if orders:
                broker.broker_cancel(rng.choice(orders))
        elif action == "lose":
            if broker.pending_cancel:
                broker.pending_cancel.discard(rng.choice(sorted(broker.pending_cancel)))
        elif action == "fail_update":
            if broker.pending_update:
                broker.fail_update(rng.choice(sorted(broker.pending_update)))
        elif action == "restart":
            if algorithm is not None:
                broker.down()
            self.algorithm = _restarted(self.harness, broker=broker, store=self.store, decide=self._decide,
                                        day=self.day, at=self.time)
            self.fresh = True
        elif action == "next_day":
            self.day, self.time = self.day + 1, (9, 0)
            if algorithm is not None:
                broker.down()
                self.algorithm = None
        elif action == "refuse":
            if broker.refuse:
                broker.refuse.clear()
            else:
                broker.refuse.add("stop")
                self.refusing = True

    def check(self):
        """No oversell always; protection whenever nothing is in flight (no cancel or resize
        the broker hasn't answered, no refused stop not yet retried, a process running)."""
        broker = self.broker
        in_flight = bool(broker.pending_cancel or broker.pending_update)
        # A stop the broker refused is placed again at the next minute's pass (not in a loop).
        # So is a resize the broker refused: asked again, from the confirmed size, a minute on.
        protection = self.algorithm._live_protection() if self.algorithm is not None else None
        refused = protection is not None and bool(protection.refused or protection.requested)
        broker.check(priced=not (in_flight or refused or self.refusing or self.fresh or self.algorithm is None))

    def settle(self):
        """Run a process to the end of the day's deadline, answering every request: protection
        holds exactly, with nothing in flight."""
        self.broker.refuse.clear()
        self.refusing = False
        if self.algorithm is None:
            self.algorithm = _restarted(self.harness, broker=self.broker, store=self.store, decide=self._decide,
                                        day=self.day, at=self.time)
        for minute in range(30):
            self.time = (self.time[0] + (self.time[1] + 1) // 60, (self.time[1] + 1) % 60)
            self.algorithm.Time = self._now()
            self.algorithm._protection_pass()
            if not (self.broker.pending_cancel or self.broker.pending_update):
                break  # nothing more asked for
            for order_id in sorted(self.broker.pending_cancel):
                if order_id in self.broker.pending_cancel:
                    self.broker.confirm_cancel(order_id)
            for order_id in sorted(self.broker.pending_update):
                if order_id in self.broker.pending_update:
                    self.broker.confirm_update(order_id)
        assert not self.broker.pending_cancel and not self.broker.pending_update, "never settled"
        self.broker.check()
        held = self.broker.positions.get("AAA", 0)
        selling = sum(s for _, s, _ in self.broker.sales())
        assert sum(s for _, s, _ in self.broker.stops()) == held - selling


@pytest.mark.parametrize("seed", range(300))
def test_random_events_and_restarts_never_oversell_and_never_leave_shares_unguarded(harness, seed):  # noqa: F811
    world = World(harness, random.Random(seed))
    for _ in range(40):
        world.step()
        try:
            world.check()
        except AssertionError as error:
            raise AssertionError(f"seed {seed} after {world.log}: {error}") from None
    try:
        world.settle()
    except AssertionError as error:
        raise AssertionError(f"seed {seed} settling after {world.log}: {error}") from None
